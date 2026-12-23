"""Pruebas de la 0.106: efectos desde la pastilla de Milkilla (Milkilla t143 o posterior).

Un toque dura unos compases; con «Fijar» se quedan hasta quitarlos. Aquí: la validación de `milkilla.efecto`,
lo que pasa de /estado al móvil, una Milkilla anterior, la página, la versión y que nada nuevo sale del PC.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import avisar  # noqa: E402
import lazo  # noqa: E402
import milkilla  # noqa: E402
import pcapc  # noqa: E402
import reportar  # noqa: E402

ROOT = Path(__file__).resolve().parent
MESA = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")
AGENTS = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
MILKILLA = (ROOT / "milkilla.py").read_text(encoding="utf-8")

T143 = {"version": "t143", "grabando": True, "fijo": True, "fijoVisuales": False, "eco": False, "cancion": "Psyk - Arcade",
        "deck1": "Bio - Mitosis", "deck2": "Xeno - Iris Droste", "crossfade": 64, "fusion": "Recorte luma", "bpm": 138,
        "efectos": list(milkilla.EFECTOS), "efectosFijos": ["caleido"]}


class Falsa(BaseHTTPRequestHandler):
    """Una Milkilla de mentira. `nueva` = t143 (entiende los efectos); si no, contesta como la t141."""
    visto: list = []
    estado: dict = T143
    nueva = True
    fijos: list = []

    def _di(self, code: int, obj: dict) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        self._di(200, type(self).estado)

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        yo = type(self)
        yo.visto.append((self.path, self.headers.get("X-Milkilla"), body))
        if self.path != "/reporte":
            return self._di(404, {"error": "no está"})
        que = body.get("que")
        if not yo.nueva or que not in ("efecto", "efecto_quita", "efectos_fuera"):
            return self._di(200, {"ok": True, "dicho": "no conozco ese reporte"})
        if que == "efectos_fuera":
            yo.fijos = []
            return self._di(200, {"ok": True, "dicho": "efectos fijos quitados", "fijos": []})
        fx = body["fx"]
        if que == "efecto_quita":
            yo.fijos = [f for f in yo.fijos if f != fx]
            return self._di(200, {"ok": True, "dicho": f"{fx}: quitado", "fijos": yo.fijos})
        if body.get("fijar"):
            yo.fijos = yo.fijos + [fx]
            return self._di(200, {"ok": True, "dicho": f"{fx}: fijado", "fijos": yo.fijos + ["<b>raro</b>", 7]})
        return self._di(200, {"ok": True, "dicho": f"{fx}, 4 compases", "fijos": yo.fijos})

    def log_message(self, *a) -> None:
        pass


class ConMilkilla(unittest.TestCase):
    def setUp(self) -> None:
        Falsa.visto, Falsa.estado, Falsa.nueva, Falsa.fijos = [], T143, True, []
        self.srv = HTTPServer(("127.0.0.1", 0), Falsa)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.p = patch.object(milkilla, "PUERTO", self.srv.server_port)
        self.p.start()

    def tearDown(self) -> None:
        self.p.stop()
        self.srv.shutdown()
        self.srv.server_close()

    def test_un_toque(self):
        out = milkilla.hacer({"efecto": {"fx": "onda"}})
        self.assertEqual(out, {"ok": True, "detail": "onda, 4 compases", "efectosFijos": []})
        self.assertEqual(Falsa.visto, [("/reporte", "1", {"que": "efecto", "fx": "onda", "fijar": False})])

    def test_fijar_quitar_y_fuera(self):
        out = milkilla.hacer({"efecto": {"fx": "rasgado", "fijar": True}})
        self.assertEqual(out["efectosFijos"], ["rasgado"])  # lo raro que mande Milkilla no pasa
        milkilla.hacer({"efecto": {"fx": "onda", "fijar": True}})
        out = milkilla.hacer({"efecto": {"fx": "rasgado", "quita": True}})
        self.assertEqual(out["efectosFijos"], ["onda"])
        self.assertEqual(Falsa.visto[-1][2], {"que": "efecto_quita", "fx": "rasgado", "fijar": False})
        out = milkilla.hacer({"efecto": {"fuera": True}})
        self.assertEqual(out["efectosFijos"], [])
        self.assertEqual(Falsa.visto[-1][2], {"que": "efectos_fuera"})

    def test_lo_invalido_no_llega(self):
        for malo in (None, "onda", [], {"fx": "laser"}, {"fx": 3}, {"fx": "onda", "fijar": 1}, {"fx": "onda", "quita": "si"},
                     {"fx": "onda", "fijar": True, "quita": True}, {"fuera": "true"}, {}):
            with self.assertRaises(ValueError, msg=repr(malo)):
                milkilla.hacer({"efecto": malo})
        self.assertEqual(Falsa.visto, [])

    def test_milkilla_anterior(self):
        Falsa.nueva = False
        with self.assertRaises(ValueError) as cm:
            milkilla.hacer({"efecto": {"fx": "onda"}})
        self.assertIn("t143", str(cm.exception))

    def test_estado(self):
        st = milkilla.hacer({})
        self.assertEqual(st["efectos"], list(milkilla.EFECTOS))
        self.assertEqual(st["efectosFijos"], ["caleido"])
        self.assertIs(st["fijoVisuales"], False)
        self.assertIs(st["eco"], False)
        self.assertEqual(st["version"], "t143")

    def test_estado_raro(self):
        Falsa.estado = {**T143, "efectos": ["onda", "laser", 5, "<i>x</i>", "flor"], "efectosFijos": ["flor", "caleido", None],
                        "fijoVisuales": "no", "eco": 1}
        st = milkilla.hacer({})
        self.assertEqual(st["efectos"], ["onda", "flor"])
        self.assertEqual(st["efectosFijos"], ["flor"])  # caleido no está entre los que ofrece
        self.assertNotIn("fijoVisuales", st)
        self.assertNotIn("eco", st)
        Falsa.estado = {**T143, "efectos": "todos", "efectosFijos": "onda"}
        st = milkilla.hacer({})
        self.assertEqual((st["efectos"], st["efectosFijos"]), ([], []))

    def test_sin_efectos_no_hay_fijos(self):
        viejo = {k: v for k, v in T143.items() if k != "efectos"}
        Falsa.estado = viejo
        st = milkilla.hacer({})
        self.assertNotIn("efectos", st)
        self.assertNotIn("efectosFijos", st)

    def test_cerrada(self):
        self.p.stop()
        with patch.object(milkilla, "PUERTO", 1):
            with self.assertRaises(ValueError):
                milkilla.hacer({"efecto": {"fx": "onda"}})
        self.p.start()


import asyncio  # noqa: E402
import time  # noqa: E402

import test_milkilla as tm  # noqa: E402


class FalsaFx(tm.Falsa):
    """La Milkilla falsa de test_milkilla, con los efectos de la t143."""
    fijos: list = []

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        tm.Falsa.visto.append((self.path, self.headers.get("X-Milkilla"), body))
        yo = FalsaFx
        que, fx = body.get("que"), body.get("fx")
        if que == "efectos_fuera":
            yo.fijos = []
        elif que == "efecto_quita":
            yo.fijos = [f for f in yo.fijos if f != fx]
        elif que == "efecto" and body.get("fijar"):
            yo.fijos = yo.fijos + [fx]
        tm.Falsa.estado = {**tm.Falsa.estado, "efectosFijos": yo.fijos}
        self._di(200, {"ok": True, "dicho": f"{fx}: hecho", "fijos": yo.fijos})


@unittest.skipUnless(tm._con_chrome(), "sin Chrome/Playwright")
class EnChrome(tm.EnChrome):
    """La página de verdad: la sección de efectos con una Milkilla t143 falsa."""

    ESTADO = {**tm.V2, "version": "t143", "fijoVisuales": False, "efectos": list(milkilla.EFECTOS), "efectosFijos": []}

    def setUp(self) -> None:
        FalsaFx.fijos = []
        parche = patch.object(tm, "Falsa", FalsaFx)
        parche.start()
        self.addCleanup(parche.stop)
        super().setUp()

    def _fx(self) -> list:
        return [b for ruta, _m, b in tm.Falsa.visto if ruta == "/reporte"]

    # Las pruebas de test_milkilla.EnChrome ya corren allí con su Milkilla falsa: aquí solo la de los efectos.
    for _nombre in [n for n in dir(tm.EnChrome) if n.startswith("test_")]:
        locals()[_nombre] = None
    del _nombre

    def test_efectos(self):
        asyncio.run(self._efectos())

    async def _efectos(self):
        from playwright.async_api import async_playwright

        fijos = "[...document.querySelectorAll('#mk-fx-lista [aria-pressed=\"true\"]')].map((b) => b.dataset.fx).join(',')"
        async with async_playwright() as p:
            b, pg, errores = await self._abrir(p)
            await self._hasta(pg, "!document.querySelector('#mk-efectos').hidden && document.querySelectorAll('#mk-fx-lista button').length === 11")
            self.assertEqual(await pg.evaluate("document.querySelector('#mk-fijo').textContent"), "FIJADO · la mezcla sigue")
            self.assertTrue(await pg.evaluate("document.querySelector('#mk-fx-fuera').hidden"))
            self.assertTrue(await pg.evaluate("[...document.querySelectorAll('#mk-fx-lista button')].every((b) => b.offsetHeight >= 40)"))
            await pg.click("[data-fx='onda']")                      # un toque
            await pg.click("#mk-fx-fijar")
            await pg.click("[data-fx='rasgado']")                   # fijado
            await self._hasta(pg, fijos + " === 'rasgado'", secs=4)
            self.assertFalse(await pg.evaluate("document.querySelector('#mk-fx-fuera').hidden"))
            await pg.click("[data-fx='caleido']")
            await self._hasta(pg, fijos + " === 'caleido,rasgado'", secs=4)
            await pg.click("[data-fx='rasgado']")                   # tocar uno fijo lo quita
            await self._hasta(pg, fijos + " === 'caleido'", secs=4)
            await pg.click("#mk-fx-fuera")
            await self._hasta(pg, fijos + " === '' && document.querySelector('#mk-fx-fuera').hidden", secs=4)
            self.assertEqual(self._fx(), [
                {"que": "efecto", "fx": "onda", "fijar": False}, {"que": "efecto", "fx": "rasgado", "fijar": True},
                {"que": "efecto", "fx": "caleido", "fijar": True}, {"que": "efecto_quita", "fx": "rasgado", "fijar": False},
                {"que": "efectos_fuera"}])
            # Una Milkilla anterior a la t143: la sección no sale.
            tm.Falsa.estado = tm.V2
            await self._hasta(pg, "document.querySelector('#mk-efectos').hidden && document.querySelector('#mk-fijo').textContent === 'FIJADO'", secs=20)
            self.assertEqual(errores, [])
            if os.environ.get("LAZO_FOTO"):
                tm.Falsa.estado = {**self.ESTADO, "efectosFijos": ["caleido", "rasgado"]}
                await self._hasta(pg, fijos + " === 'caleido,rasgado'", secs=20)
                await pg.locator("#mk-efectos").scroll_into_view_if_needed()
                await pg.screenshot(path=os.environ["LAZO_FOTO"])
            await b.close()


class Pagina(unittest.TestCase):
    def test_seccion(self):
        for trozo in ('id="mk-efectos"', 'id="mk-fx-fijar"', 'id="mk-fx-lista"', 'id="mk-fx-fuera"', 'id="mk-fx-ayuda"'):
            self.assertIn(trozo, HTML)
        caja = HTML[HTML.index('id="mk-efectos"'):HTML.index('id="mk-eventos"')]
        self.assertIn("hidden", caja.split(">")[0])  # oculta hasta que /estado traiga "efectos"
        self.assertLess(HTML.index('data-mk="no_pega"'), HTML.index('id="mk-efectos"'))

    def test_js(self):
        nombres = re.search(r"const MK_FX = \{(.*?)\};", JS, re.S).group(1)
        self.assertEqual(set(re.findall(r"(\w+):", nombres)), set(milkilla.EFECTOS))
        self.assertIn("mkEfectos(mkAhora);", JS)
        self.assertIn('{ efecto: cuerpo }', JS)
        self.assertIn("quita: true", JS)
        self.assertIn("fuera: true", JS)
        self.assertIn("FIJADO · la mezcla sigue", JS)
        trozo = JS[JS.index("Efectos (0.106"):JS.index("«Acaba de pasar»")]
        self.assertNotIn("innerHTML", trozo)  # los nombres van con textContent

    def test_css(self):
        self.assertIn(".mk-efectos", CSS)
        self.assertIn('#mk-fx-fijar[aria-pressed="true"]', CSS)


class Version(unittest.TestCase):
    def test_version(self):
        self.assertEqual(lazo.VERSION, "0.112")
        self.assertEqual(pcapc.VERSION, "0.112")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.112")
        self.assertEqual(reportar.AGENTE, "LaZoo/0.112")
        self.assertEqual(avisar.AGENTE, "LaZoo/0.112")
        self.assertTrue(README.startswith("# LaZoo 0.112"))
        self.assertIn('const PAGE_VERSION = "0.112"', JS)
        self.assertIn('<p class="ver">0.112', MESA)
        self.assertIn("<title>LaZoo 0.112</title>", HTML)

    def test_notas(self):
        self.assertIn("Novedad 0.106", README)
        self.assertIn("Quitar los fijos", README)
        self.assertTrue(("- 0." + "106 (rama `claude/milkilla-efectos`") in AGENTS)

    def test_la_app_no_cambia(self):
        man = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', man)
        self.assertIn('android:versionCode="67"', man)


class NadaSaleDelPC(unittest.TestCase):
    def test_milkilla_solo_habla_con_este_pc(self):
        urls = re.findall(r"https?://[^\s\"\']+", MILKILLA)
        self.assertEqual(urls, ["http://127.0.0.1:{PUERTO}{ruta}"])

    def test_sobre_internet_no_cambia(self):
        caja = HTML[HTML.index('id="about-internet"'):]
        caja = caja[:caja.index("</section>")]
        self.assertNotIn("ilkilla", caja)
        self.assertEqual(len(re.findall(r"<li", caja)), 6)


if __name__ == "__main__":
    unittest.main()
