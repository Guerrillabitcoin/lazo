"""Pruebas de la 0.115: miniaturas de los visuales en las preguntas de Milkilla."""

from __future__ import annotations

import asyncio
import base64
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
A, B = "a" * 40 + "-8dc1", "b" * 40 + "-8dc2"
# El JPEG más pequeño que Chrome abre (1×1).
JPG = ("/9j/4AAQSkZJRgABAQEASABIAAD/2wBDAP//////////////////////////////////////////////////////////////////////////////////////"
       "wgALCAABAAEBAREA/8QAFBABAAAAAAAAAAAAAAAAAAAAAP/aAAgBAQABPxA=")
MINIS = [{"deck": 1, "nombre": "Bio - Mitosis", "mini": A}, {"deck": 2, "nombre": "Geo - Túnel", "mini": None}]
PAREJA = {"id": "p-30", "tipo": "opcion", "texto": "¿Cuál cambiarías?", "sobre": "El que elijas se cambia", "hace": 20, "caduca": 60,
          "etiquetas": [], "opciones": ["Bio - Mitosis", "Geo - Túnel", "Ninguno", "Los dos"], "minis": MINIS}
LUEGO = {"id": "q9", "tipo": "visuales", "texto": "Nota a esta pareja", "sobre": "", "cuando": "31-12 03:12", "cancion": "Coalburn",
         "etiquetas": [], "minis": [{**MINIS[1], "mini": B}]}


class Servidor(unittest.TestCase):
    def setUp(self):
        milkilla._vistas.clear()
        milkilla._pendientes.clear()

    def test_minis_limpias(self):
        self.assertEqual(milkilla._pregunta(PAREJA)["minis"], MINIS)
        self.assertEqual(milkilla._pregunta(LUEGO, luego=True)["minis"][0]["mini"], B)
        for malo in (None, "x", [], [7], [{"deck": 3}], [{"deck": True}]):
            self.assertNotIn("minis", milkilla._pregunta({**PAREJA, "minis": malo}))
        raro = milkilla._pregunta({**PAREJA, "minis": [{"deck": 1, "nombre": 4, "mini": "../../x"}, MINIS[0], MINIS[1]]})["minis"]
        self.assertEqual(raro, [{"deck": 1, "nombre": "", "mini": None}, MINIS[1]])

    def test_imagen(self):
        def con(r):
            return mock.patch.object(milkilla, "_pedir", side_effect=r if isinstance(r, Exception) else None, return_value=r)

        with con({"ok": True, "jpg": JPG}) as p:
            self.assertEqual(milkilla.hacer({"mini": A}), {"ok": True, "jpg": JPG})
            p.assert_called_once_with("/mini/" + A)
            for malo in (None, 7, "", "../estado", A + "/..", A + "\n", A.upper()):
                with self.assertRaises(ValueError):
                    milkilla.mini(malo)
            p.assert_called_once()
        gordo = base64.b64encode(b"\xff\xd8\xff" + b"x" * 50000).decode()
        for r in ({}, {"jpg": 5}, {"jpg": "%%"}, {"jpg": base64.b64encode(b"<svg>").decode()}, {"jpg": gordo},
                  milkilla.Rechazo("x", 404), milkilla.Cerrada("x")):
            with con(r):
                self.assertEqual(milkilla.mini(A), {"ok": True, "jpg": None})


class EnChrome(tm.EnChrome):
    for _nombre in [n for n in dir(tm.EnChrome) if n.startswith("test_")]:
        locals()[_nombre] = None
    del _nombre

    def test_minis(self):
        asyncio.run(self._minis())

    async def _minis(self):
        """La página real con un LaZoo real; Milkilla, de mentira."""
        from playwright.async_api import async_playwright

        original, pedidas = tm.Falsa.do_GET, []

        def do_get(yo):
            if yo.path == "/pendientes":
                return yo._di(200, {"pendientes": [LUEGO]})
            if not yo.path.startswith("/mini/"):
                return original(yo)
            pedidas.append((yo.path[6:], yo.headers.get("X-Pastilla")))
            return yo._di(200, {"ok": True, "jpg": JPG})

        cajas = "[...document.querySelectorAll('#mk-p-opciones button')].map((b) => Math.round(b.getBoundingClientRect().top))"
        fotos = "document.querySelectorAll('#mk-p-minis img').length"
        with mock.patch.object(tm.Falsa, "do_GET", do_get):
            tm.Falsa.rutas141 = tm.Falsa.rutas_v2 = True
            tm.Falsa.estado = {**tm.V2, "pregunta": PAREJA, "pendientes": 1}
            async with async_playwright() as p:
                b, pg, errores = await self._abrir(p)
                await self._hasta(pg, fotos + " === 1")
                self.assertEqual(await pg.evaluate("[...document.querySelectorAll('#mk-p-minis figcaption')].map((f) => f.textContent)"),
                                 ["1 · Bio - Mitosis", "2 · Geo - Túnel"])
                antes = await pg.evaluate(cajas)
                # La segunda llega más tarde: sale sola y no mueve los botones. La primera no se vuelve a pedir.
                tm.Falsa.estado = {**tm.V2, "pregunta": {**PAREJA, "minis": [MINIS[0], {**MINIS[1], "mini": B}]}, "pendientes": 1}
                await self._hasta(pg, fotos + " === 2")
                self.assertEqual(await pg.evaluate(cajas), antes)
                await asyncio.sleep(1.5)
                self.assertEqual(pedidas, [(A, "4"), (B, "4")])
                # Una pregunta sin miniaturas no deja las de antes.
                tm.Falsa.estado = {**tm.V2, "pregunta": tm.CANCION, "pendientes": 1}
                await self._hasta(pg, "document.querySelector('#mk-p-minis').offsetHeight === 0 && !document.querySelector('#mk-p-mood').hidden")
                await pg.click("#mk-pend-boton")
                await self._hasta(pg, "document.querySelectorAll('#mk-pend-lista .mk-mini img').length === 1")
                self.assertEqual(len(pedidas), 2)  # ya la tenía
                self.assertEqual(errores, [])
                await b.close()


class Version(unittest.TestCase):
    def test_version(self):
        self.assertEqual((lazo.VERSION, pcapc.VERSION, (ROOT / "VERSION.txt").read_text().strip()), ("0.115",) * 3)
        self.assertIn("Novedad 0.115", (ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertIn("- 0.115 (rama `claude/milkilla-miniaturas`", (ROOT / "AGENTS.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
