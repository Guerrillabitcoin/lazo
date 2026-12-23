"""Pruebas de la 0.108: pastilla de Milkilla compacta, a pantalla completa y sin que nada se mueva bajo el dedo."""

from __future__ import annotations

import asyncio
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import lazo  # noqa: E402
import pcapc  # noqa: E402
import test_milkilla as tm  # noqa: E402

ROOT = Path(__file__).resolve().parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
AGENTS = (ROOT / "AGENTS.md").read_text(encoding="utf-8")


class EnChrome(tm.EnChrome):
    # Las pruebas de test_milkilla.EnChrome ya corren allí: aquí solo la de la 0.108.
    for _nombre in [n for n in dir(tm.EnChrome) if n.startswith("test_")]:
        locals()[_nombre] = None
    del _nombre

    def test_nada_se_mueve(self):
        asyncio.run(self._quieta())

    async def _quieta(self):
        from playwright.async_api import async_playwright

        oculta = "document.querySelector('#mk-pregunta').hidden"
        y = "['.mk-botones', '#mk-eventos'].map((s) => document.querySelector(s).getBoundingClientRect().top)"
        tm.Falsa.rutas141 = tm.Falsa.rutas_v2 = True
        tm.Falsa.estado = {**tm.V2, "pregunta": None}
        async with async_playwright() as p:
            b, pg, errores = await self._abrir(p)
            await self._hasta(pg, "document.querySelectorAll('#mk-ev-lista .mk-ev').length === 3")
            antes = await pg.evaluate(y)
            # Con el dedo puesto, la pregunta espera; al soltar, sale.
            await pg.mouse.move(200, 400)
            await pg.evaluate("document.querySelector('#view-milkilla').dispatchEvent(new PointerEvent('pointerdown', {bubbles: true}))")
            tm.Falsa.estado = {**tm.V2, "pregunta": tm.EFECTO}
            await asyncio.sleep(1.6)
            self.assertTrue(await pg.evaluate(oculta))
            await pg.evaluate("window.dispatchEvent(new PointerEvent('pointerup'))")
            await self._hasta(pg, "!" + oculta)
            self.assertEqual(await pg.evaluate(y), antes)  # los botones, donde estaban
            # Recién aparecida no puntúa; un momento después, sí.
            await pg.evaluate("mkGuarda.pregunta = performance.now() + 700")
            await pg.click("[data-estrella='3']")
            self.assertIsNone(await pg.evaluate("mkP.estrellas"))
            await asyncio.sleep(0.8)
            await pg.click("[data-estrella='3']")
            self.assertEqual(await pg.evaluate("mkP.estrellas"), 3)
            await pg.click("#mk-p-enviar")
            await self._espera(lambda: len(self._resp()) == 1)
            self.assertEqual(await pg.evaluate(y), antes)
            # Llega un evento: la lista baja, y el toque que ya iba en camino no juzga a otro.
            nuevo = {**tm.V2["eventos"][0], "id": "e-99"}
            tm.Falsa.estado = {**tm.V2, "pregunta": None, "eventos": [nuevo, *tm.V2["eventos"]]}
            await self._hasta(pg, "document.querySelector('.mk-ev').dataset.id === 'e-99'")
            await pg.evaluate("mkGuarda.eventos = performance.now() + 700")
            await pg.click(".mk-ev:nth-child(1) [data-ev-estrella='4']")
            await asyncio.sleep(0.8)
            self.assertEqual(self._ev(), [])
            await pg.click(".mk-ev:nth-child(1) [data-ev-estrella='4']")
            await self._espera(lambda: len(self._ev()) == 1)
            # Pantalla completa: fuera cabecera y barra; en otra pastilla vuelven; se recuerda.
            visto = "['#status', '#dock'].map((s) => document.querySelector(s).offsetHeight > 0)"
            await pg.click("#mk-llena")
            self.assertEqual(await pg.evaluate(visto), [False, False])
            await pg.evaluate("openCube('mouse')")
            self.assertEqual(await pg.evaluate(visto), [True, True])
            await pg.evaluate("openCube('milkilla')")
            self.assertEqual(await pg.evaluate(visto), [False, False])
            await pg.evaluate("document.querySelector('#status').dataset.link = 'off'")
            self.assertTrue((await pg.evaluate(visto))[0])  # sin conexión se ve la cabecera, con su QR
            await pg.evaluate("document.querySelector('#status').dataset.link = 'on'")
            await pg.click("#mk-llena")
            self.assertEqual(await pg.evaluate(visto), [True, True])
            # El detalle, al tocar la canción.
            self.assertTrue(await pg.evaluate("document.querySelector('#mk-mas').hidden"))
            await pg.click("#mk-mas-boton")
            self.assertTrue(await pg.evaluate("document.querySelector('#mk-min').offsetHeight > 0"))
            self.assertEqual(errores, [])
            await b.close()


class Version(unittest.TestCase):
    def test_version(self):
        self.assertEqual(lazo.VERSION, "0.112")
        self.assertEqual(pcapc.VERSION, "0.112")
        self.assertIn("Novedad 0.108", README)
        self.assertIn("- 0.108 (rama `claude/milkilla-compacta`", AGENTS)


if __name__ == "__main__":
    unittest.main()
