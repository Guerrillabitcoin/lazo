"""Pruebas de la 0.114: mando de reporte de Milkilla (ejes, faders, «Estoy probando»), preguntas con deslizador y
preguntas pendientes."""

from __future__ import annotations

import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import lazo  # noqa: E402
import milkilla  # noqa: E402
import pcapc  # noqa: E402
import test_milkilla as tm  # noqa: E402

ROOT = Path(__file__).resolve().parent
EJE = {"id": "luz", "nombre": "Luz", "menos": "Más oscuro", "mas": "Más claro"}
FADER = {"id": "luz1", "grupo": "Deck 1", "nombre": "Brillo", "v": 80, "neutro": 64, "vivo": True}
MANDOS = {"v": 1, "probando": "no", "ejes": [EJE], "faders": [FADER]}
DESLIZA = {"id": "p12", "tipo": "deslizador", "texto": "Déjale la luz a tu gusto", "sobre": "Coalburn", "caduca": 40.0,
           "hace": 3.0, "etiquetas": [], "fader": {"id": "luz1", "menos": "Más oscuro", "mas": "Más claro", "v": 64, "neutro": 64}}
LUEGO = {"id": "q1", "tipo": "opcion", "texto": "¿Era un drop?", "sobre": "ondas", "cuando": "24-12 03:12",
         "cancion": "Coalburn", "etiquetas": [], "opciones": ["Sí", "No"]}


class Servidor(unittest.TestCase):
    """milkilla.py con `_pedir` simulado: qué sale hacia Milkilla y qué llega al móvil."""

    def setUp(self):
        self.mandado: list = []
        self.contesta: dict = {}

        def pedir(ruta, cuerpo=None):
            self.mandado.append((ruta, cuerpo))
            r = self.contesta.get(ruta, {"ok": True})
            if isinstance(r, Exception):
                raise r
            return r

        p = mock.patch.object(milkilla, "_pedir", pedir)
        p.start()
        self.addCleanup(p.stop)
        milkilla._vistas.clear()
        milkilla._pendientes.clear()

    def _estado(self, **x):
        self.contesta["/estado"] = {"version": "t155", **x}
        return milkilla.estado()

    def test_mandos_limpios(self):
        self.assertEqual(self._estado(mandos=MANDOS)["mandos"], {k: v for k, v in MANDOS.items() if k != "v"})
        self.assertNotIn("mandos", self._estado())
        for malo in (None, [], {}, {"ejes": "x"}, {"ejes": [{"id": "a"}], "faders": [{"id": "b", "nombre": "B", "v": True}]}):
            self.assertNotIn("mandos", self._estado(mandos=malo))
        raro = self._estado(mandos={"probando": 7, "ejes": [EJE, EJE], "faders": [{**FADER, "v": 900, "neutro": "x"}]})["mandos"]
        self.assertEqual((raro["probando"], len(raro["ejes"]), raro["faders"][0]["v"], raro["faders"][0]["neutro"]), ("no", 1, 127, None))
        muchos = {"ejes": [{**EJE, "id": f"e{i}"} for i in range(50)], "faders": [{**FADER, "id": f"f{i}"} for i in range(50)]}
        m = self._estado(mandos=muchos)["mandos"]
        self.assertEqual((len(m["ejes"]), len(m["faders"])), (8, 24))

    def test_ordenes(self):
        self.contesta["/eje"] = {"ok": True, "dicho": "más claro"}
        self.assertEqual(milkilla.hacer({"eje": {"id": "luz", "v": 40, "hace": 20}})["detail"], "más claro")
        self.assertEqual(self.mandado[-1], ("/eje", {"id": "luz", "v": 40, "hace": 20}))
        milkilla.hacer({"fader": {"id": "luz1", "v": 0, "fin": True}})
        self.assertEqual(self.mandado[-1], ("/fader", {"id": "luz1", "v": 0, "fin": True}))
        self.contesta["/probando"] = {"ok": True, "probando": "tu"}
        self.assertEqual(milkilla.hacer({"probando": True})["probando"], "tu")
        n = len(self.mandado)
        for malo in ({"eje": {"id": "luz", "v": 3}}, {"eje": {"id": "luz", "v": 101}}, {"eje": {"id": "", "v": 50}}, {"eje": None},
                     {"fader": {"id": "x", "v": 128}}, {"fader": {"id": "x", "v": True}}, {"fader": {"id": "x", "v": 1, "fin": 1}},
                     {"probando": "si"}):
            with self.assertRaises(ValueError, msg=str(malo)):
                milkilla.hacer(malo)
        self.assertEqual(len(self.mandado), n)  # lo inválido no llega a Milkilla

    def test_rechazos(self):
        self.contesta["/fader"] = milkilla.Rechazo("x", 409, "", "La deck no tiene vídeo")
        self.assertEqual(milkilla.fader({"id": "v", "v": 1})["motivo"], "La deck no tiene vídeo")
        self.contesta["/eje"] = milkilla.Rechazo("x", 404, "no está")
        with self.assertRaisesRegex(ValueError, "t155"):
            milkilla.eje({"id": "luz", "v": 50})

    def test_pregunta_deslizador(self):
        self.assertEqual(self._estado(pregunta=DESLIZA)["pregunta"]["fader"], DESLIZA["fader"])
        self.assertIsNone(self._estado(pregunta={**DESLIZA, "fader": {"id": "luz1"}})["pregunta"])
        self._estado(pregunta=DESLIZA)
        for malo in ({}, {"valor": 200}, {"valor": 60, "estrellas": 3}, {"valor": "6"}):
            with self.assertRaises(ValueError):
                milkilla.responder({"id": "p12", **malo})
        self.assertEqual(milkilla.responder({"id": "p12", "valor": 0, "tarda": 900})["pregunta"], "ok")
        self.assertEqual(self.mandado[-1][1]["valor"], 0)
        milkilla.responder({"id": "p12", "saltada": True, "valor": 60})
        self.assertNotIn("valor", self.mandado[-1][1])

    def test_pendientes(self):
        self.assertEqual(self._estado(pendientes=3)["pendientes"], 3)
        self.assertNotIn("pendientes", self._estado(pendientes="3"))
        self.contesta["/pendientes"] = {"pendientes": [LUEGO, {"id": "malo"}, {**DESLIZA, "id": "q2", "cambialo": True}]}
        lista = milkilla.hacer({"pide": "pendientes"})["pendientes"]
        self.assertEqual([p["id"] for p in lista], ["q1", "q2"])
        self.assertEqual((lista[0]["cuando"], lista[0]["cancion"], lista[1]["cambialo"]), ("24-12 03:12", "Coalburn", False))
        self.assertEqual(milkilla.responder({"id": "q1", "opcion": "No"})["pregunta"], "ok")
        # LaZoo recién abierto: no la recuerda, pero la busca en /pendientes.
        milkilla._pendientes.clear()
        self.assertEqual(milkilla.responder({"id": "q1", "opcion": "No", "luego": True})["pregunta"], "ok")
        self.assertNotIn("luego", self.mandado[-1][1])
        self.contesta["/respuesta"] = milkilla.Rechazo("x", 404)
        self.assertEqual(milkilla.responder({"id": "q1", "opcion": "No"})["pregunta"], "caducada")
        self.contesta["/pendientes"] = milkilla.Rechazo("x", 404, "no está")
        self.assertTrue(milkilla.pedir("pendientes")["sin_ruta"])


class EnChrome(tm.EnChrome):
    for _nombre in [n for n in dir(tm.EnChrome) if n.startswith("test_")]:
        locals()[_nombre] = None
    del _nombre

    def test_mando(self):
        asyncio.run(self._mando())

    async def _mando(self):
        """La página real con un LaZoo real; Milkilla, de mentira."""
        from playwright.async_api import async_playwright

        original = tm.Falsa.do_POST

        def do_post(yo):
            if yo.path not in ("/eje", "/fader", "/probando"):
                return original(yo)
            body = tm.json.loads(yo.rfile.read(int(yo.headers["Content-Length"])))
            yo.visto.append((yo.path, yo.headers.get("X-Pastilla"), body))
            return yo._di(200, {"ok": True, "dicho": "vale", "probando": "tu"})

        def oculto(que):
            return f"document.querySelector('{que}').hidden"

        with mock.patch.object(tm.Falsa, "do_POST", do_post):
            tm.Falsa.rutas141 = tm.Falsa.rutas_v2 = True
            tm.Falsa.estado = {**tm.V2, "pregunta": None}
            async with async_playwright() as p:
                b, pg, errores = await self._abrir(p)
                await self._hasta(pg, "document.querySelectorAll('#mk-ev-lista .mk-ev').length === 3")
                for que in ("#mk-pie", "#mk-ejes", "#mk-pend-boton"):  # una Milkilla anterior: como antes
                    self.assertTrue(await pg.evaluate(oculto(que)))
                self.assertFalse(await pg.evaluate(oculto("[data-mk=mas_mov]")))
                tm.Falsa.estado = {**tm.V2, "pregunta": None, "mandos": MANDOS, "pendientes": 2}
                await self._hasta(pg, "!" + oculto("#mk-pie"))
                self.assertTrue(await pg.evaluate(oculto("[data-mk=mas_mov]")))
                await asyncio.sleep(0.8)
                await pg.click("[data-eje=luz] .mk-mas-lado")
                await self._espera(lambda: any(v[0] == "/eje" for v in tm.Falsa.visto))
                await pg.click("[data-mk-vista=mandos]")
                caja = await pg.locator("[data-fader=luz1]").bounding_box()
                x, y = caja["x"] + caja["width"] / 2, caja["y"] + caja["height"] / 2
                await pg.mouse.move(x, y)
                await pg.mouse.down()
                for i in range(1, 9):
                    await pg.mouse.move(x - i * 8, y)
                    await asyncio.sleep(0.03)
                await pg.mouse.up()
                await self._espera(lambda: any(v[0] == "/fader" and v[2]["fin"] for v in tm.Falsa.visto))
                faders = [v[2] for v in tm.Falsa.visto if v[0] == "/fader"]
                self.assertLess(faders[-1]["v"], 80)
                self.assertTrue(faders[-1]["fin"])
                await pg.click("#mk-probando")
                await self._espera(lambda: any(v[0] == "/probando" for v in tm.Falsa.visto))
                self.assertEqual({v[1] for v in tm.Falsa.visto if v[0] in ("/eje", "/fader")}, {"3"})
                self.assertEqual(errores, [])
                await b.close()


class Version(unittest.TestCase):
    def test_version(self):
        self.assertEqual((lazo.VERSION, pcapc.VERSION, (ROOT / "VERSION.txt").read_text().strip()), ("0.114",) * 3)
        self.assertIn("Novedad 0.114", (ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertIn("- 0.114 (rama `claude/milkilla-mandos`", (ROOT / "AGENTS.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
