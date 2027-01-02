"""Pruebas de la 0.116: previsualizaciones en movimiento y deslizar la pregunta hacia abajo para no contestarla."""

from __future__ import annotations

import asyncio
import base64
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import lazo  # noqa: E402
import milkilla  # noqa: E402
import pcapc  # noqa: E402
import test_milkilla as tm  # noqa: E402
from test_v115 import JPG, MINIS  # noqa: E402

ROOT = Path(__file__).resolve().parent
A, B = "a" * 32, "b" * 32
FORMA = {"n": 16, "col": 4, "ms": 160}
M1 = {"titulo": "El efecto solo", "ref": A, "falla": False, "antes": 4}
M2 = {"titulo": "Así se vio", "ref": None, "falla": False, "antes": 0}
CRUDAS = [{**M1, **FORMA}, {**M2, **FORMA}]
DROP = {"id": "p-40", "tipo": "drop", "texto": "¿Qué tal ese drop?", "sobre": "distorsión Flor", "hace": 6, "caduca": 60,
        "etiquetas": ["Llegó tarde", "Muy suave", "Demasiado"], "cambialo": False, "minis": MINIS, "muestras": CRUDAS}


class Servidor(unittest.TestCase):
    def setUp(self):
        milkilla._vistas.clear()
        milkilla._pendientes.clear()

    def test_limpias(self):
        self.assertEqual(milkilla._pregunta(DROP)["muestras"], [M1, M2])
        self.assertEqual(len(milkilla._pregunta({**DROP, "muestras": CRUDAS * 3})["muestras"]), 3)
        raro = {**CRUDAS[0], "ref": "../../x", "falla": 1, "antes": 9}
        self.assertEqual(milkilla._pregunta({**DROP, "muestras": [raro]})["muestras"], [{**M1, "ref": None, "antes": 0}])
        for malo in (None, "x", [], [7], [{}], [{**CRUDAS[0], "n": 9}], [{**CRUDAS[0], "titulo": ""}], [{**CRUDAS[0], "ms": None}]):
            self.assertNotIn("muestras", milkilla._pregunta({**DROP, "muestras": malo}))

    def test_imagen(self):
        grande = base64.b64encode(b"\xff\xd8\xff" + b"x" * 179000).decode()
        with mock.patch.object(milkilla, "_pedir", return_value={"jpg": grande}) as p:
            self.assertEqual(milkilla.hacer({"muestra": A})["jpg"], grande)
            self.assertEqual(p.call_args.args, ("/muestra/" + A,))
            self.assertGreater(p.call_args.kwargs["leer"], len(grande) + 30)
            self.assertIsNone(milkilla.mini("a" * 40 + "-1")["jpg"])   # la miniatura conserva su tope
            for malo in (None, 7, "", "../estado", A + "/..", A + "\n", A.upper(), A + "a"):
                with self.assertRaises(ValueError):
                    milkilla.muestra(malo)


class EnChrome(tm.EnChrome):
    for _nombre in [n for n in dir(tm.EnChrome) if n.startswith("test_")]:
        locals()[_nombre] = None
    del _nombre

    def test_pagina(self):
        asyncio.run(self._pagina())

    async def _pagina(self):
        """La página real con un LaZoo real; Milkilla, de mentira; el dedo, por el protocolo de Chrome."""
        from playwright.async_api import async_playwright

        original, pedidas = tm.Falsa.do_GET, []

        def do_get(yo):
            if yo.path == "/pendientes":
                return yo._di(200, {"pendientes": [{"id": "q7", "tipo": "efecto", "texto": "¿Qué tal?", "sobre": "", "cuando": "2-1 03:12",
                                                    "cancion": "", "etiquetas": [], "muestras": [{**CRUDAS[1], "ref": B}]}]})
            if not yo.path.startswith("/muestra/"):
                return original(yo)
            pedidas.append(yo.path[9:])
            return yo._di(200, {"ok": True, "jpg": JPG})

        cajas = "[...document.querySelectorAll('#mk-p-estrellas button')].map((b) => Math.round(b.getBoundingClientRect().top))"
        tiras = "document.querySelectorAll('#mk-p-muestras .mk-tira').length"
        fuera = "document.querySelector('#mk-pregunta').hidden"

        def estado(**p):
            tm.Falsa.estado = {**tm.V2, "pregunta": {**DROP, **p}, "pendientes": 1}

        with mock.patch.object(tm.Falsa, "do_GET", do_get):
            tm.Falsa.rutas141 = tm.Falsa.rutas_v2 = True
            estado()
            async with async_playwright() as p:
                b, pg, errores = await self._abrir(p)
                cdp = await pg.context.new_cdp_session(pg)
                await cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True})

                async def dedo(x, y, dx, dy, pasos=12, espera=0.02):
                    t0 = time.time()   # la hora de cada paso va dicha: un ordenador cargado no cambia la velocidad del dedo
                    await cdp.send("Input.dispatchTouchEvent", {"timestamp": t0, "type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
                    for i in range(1, pasos + 1):
                        await cdp.send("Input.dispatchTouchEvent", {"timestamp": t0 + i * (espera or 0.02), "type": "touchMove", "touchPoints": [{"x": x + dx * i / pasos, "y": y + dy * i / pasos}]})
                        await asyncio.sleep(espera)
                    await cdp.send("Input.dispatchTouchEvent", {"timestamp": t0 + (pasos + 1) * (espera or 0.02), "type": "touchEnd", "touchPoints": []})
                    await asyncio.sleep(0.3)

                async def donde(sel):
                    return await pg.evaluate("(s) => { const r = document.querySelector(s).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }", sel)

                # Las previsualizaciones, en el sitio de las miniaturas; la que llega tarde no mueve nada.
                await self._hasta(pg, tiras + " === 1")
                self.assertEqual(await pg.evaluate("document.querySelectorAll('#mk-p-minis .mk-mini').length"), 0)
                self.assertEqual(await pg.evaluate("[...document.querySelectorAll('#mk-p-muestras .mk-rotulo')].map((r) => r.textContent)"),
                                 ["El efecto solo", "Así se vio"])
                self.assertEqual(await pg.evaluate("document.querySelectorAll('#mk-p-muestras .mk-sin').length"), 1)
                antes = await pg.evaluate(cajas)
                estado(muestras=[CRUDAS[0], {**CRUDAS[1], "ref": B}])
                await self._hasta(pg, tiras + " === 2")
                self.assertEqual(await pg.evaluate(cajas), antes)
                self.assertEqual(pedidas, [A, B])
                # Se mueve de verdad: recorre las 16.
                vistas = set()
                for _ in range(60):
                    vistas.add(await pg.evaluate("(() => { const c = getComputedStyle(document.querySelector('#mk-p-muestras .mk-tira')); return c.backgroundPositionX + ' ' + c.backgroundPositionY; })()"))
                    await asyncio.sleep(0.05)
                self.assertEqual(len(vistas), 16, vistas)
                # Tocarla la agranda y no contesta.
                await asyncio.sleep(0.8)
                await pg.click("#mk-p-muestras .mk-muestra")
                await self._hasta(pg, "!document.querySelector('#mk-grande').hidden")
                await pg.click("#mk-grande")
                await self._hasta(pg, "document.querySelector('#mk-grande').hidden")
                # Un poco hacia abajo, hacia arriba o de lado: vuelve a su sitio y no contesta.
                x, y = await donde("#mk-p-texto")
                for dx, dy in ((0, 35), (0, -120), (150, 30)):
                    await dedo(x, y, dx, dy, espera=0.03)
                    self.assertFalse(await pg.evaluate(fuera), (dx, dy))
                    self.assertEqual(await pg.evaluate("document.querySelector('#mk-pregunta').style.transform"), "")
                # Empezando encima de una estrella tampoco vota; lo que ya estaba marcado, al deslizar del todo, no se manda.
                ex, ey = await donde("[data-estrella='4']")
                await dedo(ex, ey, 0, 30, espera=0.03)
                self.assertEqual(await pg.evaluate("document.querySelectorAll('[data-estrella].on').length"), 0)
                await pg.click("[data-estrella='5']")
                n = len(tm.Falsa.visto)
                await dedo(ex, ey, 0, 140)
                await self._hasta(pg, fuera)
                await asyncio.sleep(0.5)
                r = [c for ruta, _marca, c in tm.Falsa.visto[n:] if ruta == "/respuesta"]
                self.assertEqual([(c["id"], c["saltada"], c["estrellas"]) for c in r], [("p-40", True, None)])
                # Un golpe corto y rápido también vale. La siguiente pregunta sale entera en su sitio.
                estado(id="p-41", muestras=None)
                await self._hasta(pg, "!" + fuera)
                self.assertEqual(await pg.evaluate("document.querySelectorAll('#mk-p-minis .mk-mini').length"), 2)
                n = len(tm.Falsa.visto)
                x, y = await donde("#mk-p-texto")
                await dedo(x, y, 0, 70, pasos=3, espera=0)     # recién aparecida: no cuenta
                self.assertFalse(await pg.evaluate(fuera))
                await asyncio.sleep(0.8)
                await dedo(x, y, 0, 70, pasos=3, espera=0)
                await self._hasta(pg, fuera)
                await asyncio.sleep(0.5)
                self.assertEqual([c["id"] for ruta, _marca, c in tm.Falsa.visto[n:] if ruta == "/respuesta"], ["p-41"])
                await pg.click("#mk-pend-boton")
                await self._hasta(pg, "document.querySelectorAll('#mk-pend-lista .mk-tira').length === 1")
                self.assertEqual(pedidas, [A, B])  # ya la tenía
                self.assertEqual(errores, [])
                await b.close()


class Version(unittest.TestCase):
    def test_version(self):
        self.assertEqual((lazo.VERSION, pcapc.VERSION, (ROOT / "VERSION.txt").read_text().strip()), ("0.116",) * 3)
        self.assertIn("Novedad 0.116", (ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertIn("- 0.116 (rama `claude/milkilla-previsualizar`", (ROOT / "AGENTS.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
