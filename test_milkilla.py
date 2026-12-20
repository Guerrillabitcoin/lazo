"""Pruebas de la pastilla de Milkilla VJ: votar y reportar desde el móvil.

0.103: mood, distorsión y «partir» de /estado (Milkilla t139 y t140), «Mood al revés» y «Auto».
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import re
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import milkilla  # noqa: E402

ROOT = Path(__file__).resolve().parent
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
PY = (ROOT / "lazo.py").read_text(encoding="utf-8")

T132 = {"version": "t132", "grabando": True, "cancion": "Hallucinogen - Solstice", "deck1": "Bio - Mitosis", "crossfade": 64}
T140 = {"version": "t140", "cancion": "Hallucinogen - Solstice", "deck1": "Bio - Mitosis", "deck2": "Geo - Túnel",
        "crossfade": 64, "fusion": "Suma", "bpm": 145.0, "mirando": 0.8, "mood": "oscura / enérgica",
        "moodFuente": "audio", "distorsion": "Rasgado + Lente", "partir": 2, "rutas": ["/estado", "/reporte"]}
V1 = ["gusta", "no", "mas_mov", "menos_mov", "mas_distorsion", "menos_parpadeo", "no_pega", "otro"]


class Falsa(BaseHTTPRequestHandler):
    """Una Milkilla de mentira: contesta /estado con `estado` y apunta en `visto` lo que le mandan."""
    visto: list = []
    estado: dict = T132

    def _di(self, code: int, obj: dict) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        if self.headers.get("X-Milkilla") != "1":
            return self._di(403, {})
        return self._di(200, type(self).estado)

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.visto.append((self.path, self.headers.get("X-Milkilla"), body))
        if body.get("que") in ("oscura", "luminosa"):  # como Milkilla: el mood cambia y /estado lo dice
            type(self).estado = {**type(self).estado, "mood": body["que"] + " / enérgica", "moodFuente": "móvil"}
        self._di(200, {"ok": True, "dicho": "eso no, fuera: Bio - Mitosis"})

    def log_message(self, *a) -> None:
        pass


class ConMilkilla(unittest.TestCase):
    def setUp(self) -> None:
        Falsa.visto = []
        Falsa.estado = T132
        self.srv = HTTPServer(("127.0.0.1", 0), Falsa)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.p = patch.object(milkilla, "PUERTO", self.srv.server_port)
        self.p.start()

    def tearDown(self) -> None:
        self.p.stop()
        self.srv.shutdown()
        self.srv.server_close()

    def test_estado(self):
        st = milkilla.hacer({})
        self.assertTrue(st["abierta"])
        self.assertEqual(st["cancion"], "Hallucinogen - Solstice")

    def test_reporte_llega_limpio(self):
        out = milkilla.hacer({"que": "no", "hace": 99999, "nota": "  mucho\n ruido ", "otra": 1})
        self.assertEqual(out["detail"], "eso no, fuera: Bio - Mitosis")
        self.assertEqual(Falsa.visto, [("/reporte", "1", {"que": "no", "hace": 10000, "nota": "mucho ruido"})])

    def test_no_pasa_lo_que_no_conoce(self):
        for malo in ({"que": "apagar"}, {"que": 3}, {"que": "nota", "nota": "  "}, {"que": None}):
            with self.assertRaises(ValueError):
                milkilla.hacer(malo)
        self.assertEqual(Falsa.visto, [])

    def _ques(self) -> list:
        return [b["que"] for _ruta, _marca, b in Falsa.visto]

    def test_estado_t140_trae_mood_distorsion_y_partir(self):
        Falsa.estado = T140
        st = milkilla.hacer({})
        self.assertEqual((st["mood"], st["distorsion"], st["partir"]), ("oscura / enérgica", "Rasgado + Lente", 2))
        self.assertEqual(st["version"], "t140")

    def test_estado_antiguo_no_inventa_nada(self):
        st = milkilla.hacer({})
        for clave in ("mood", "moodFuente", "distorsion", "partir"):
            self.assertNotIn(clave, st)

    def test_estado_raro_no_llega_al_movil(self):
        Falsa.estado = {**T140, "mood": ["oscura"], "distorsion": "  ", "partir": 9, "moodFuente": 3}
        st = milkilla.hacer({})
        for clave in ("mood", "moodFuente", "distorsion", "partir"):
            self.assertNotIn(clave, st)
        Falsa.estado = {**T140, "partir": True, "mood": "x" * 500}
        st = milkilla.hacer({})
        self.assertNotIn("partir", st)
        self.assertEqual(len(st["mood"]), milkilla.TEXTO_MAX)
        Falsa.estado = {**T140, "partir": 0}
        self.assertEqual(milkilla.hacer({})["partir"], 0)

    def test_mood_valido_pasa(self):
        for que in ("oscura", "luminosa", "auto"):
            self.assertTrue(milkilla.hacer({"que": que})["ok"])
        self.assertEqual(self._ques(), ["oscura", "luminosa", "auto"])

    def test_mood_al_reves_lee_el_estado(self):
        Falsa.estado = T140  # «oscura / enérgica»
        milkilla.hacer({"que": "mood_reves", "hace": 40})
        self.assertEqual(Falsa.visto, [("/reporte", "1", {"que": "luminosa", "hace": 40, "nota": ""})])
        milkilla.hacer({"que": "mood_reves"})  # la falsa ya dice «luminosa / …»: el segundo toque vuelve
        self.assertEqual(self._ques(), ["luminosa", "oscura"])
        for mood, pide in (("Oscura", "luminosa"), ("  oscura/x", "luminosa"), ("neutra", "oscura"), ("luminosa / oscura", "oscura")):
            self.assertEqual(milkilla.mood_contrario(mood), pide)

    def test_mood_al_reves_sin_mood_no_manda_nada(self):
        with self.assertRaisesRegex(ValueError, "no dice el mood"):  # Milkilla anterior a la t139
            milkilla.hacer({"que": "mood_reves"})
        self.assertEqual(Falsa.visto, [])

    def test_mood_no_valido(self):
        for malo in ("mood", "claro", "Oscura", "reves", "luminosa ", ["oscura"]):
            with self.assertRaises(ValueError):
                milkilla.hacer({"que": malo})
        self.assertEqual(Falsa.visto, [])
        self.assertNotIn(milkilla.MOOD_REVES, milkilla.REPORTES)  # eso nunca se le manda a Milkilla

    def test_vigia_no_espera(self):
        v = milkilla._Vigia()
        with patch.object(milkilla.time, "monotonic", lambda: 1000.0):
            t = time.perf_counter()
            v.viva()
            self.assertLess(time.perf_counter() - t, 0.1)
            for _ in range(100):
                if v._viva:
                    break
                time.sleep(0.02)
            self.assertTrue(v.viva())


class SinMilkilla(unittest.TestCase):
    def test_cerrada(self):
        with patch.object(milkilla, "PUERTO", 9):
            self.assertEqual(milkilla.hacer({}), {"abierta": False})
            with self.assertRaisesRegex(ValueError, "no está abierta"):
                milkilla.hacer({"que": "gusta"})
            for que in ("oscura", "luminosa", "auto", "mood_reves"):
                with self.assertRaisesRegex(ValueError, "no está abierta"):
                    milkilla.hacer({"que": que})


class Interfaz(unittest.TestCase):
    def test_los_botones_son_reportes_que_existen(self):
        ids = re.findall(r'data-mk="(\w+)"', HTML)
        self.assertEqual(ids, V1)  # los botones de la pastilla v1, los mismos y en su orden
        self.assertEqual(set(ids) | {"nota", "oscura", "luminosa", "auto"}, set(milkilla.REPORTES))

    def test_mood_en_la_pagina(self):
        for trozo in ('id="mk-reves">Mood al revés<', 'id="mk-auto"', 'id="mk-mood" class="mk-mood" hidden',
                      'id="mk-ver-mood" hidden', 'id="mk-ver-distorsion" hidden', 'id="mk-ver-partir" hidden'):
            self.assertIn(trozo, HTML)
        self.assertIn('["#mk-reves", "mood_reves"], ["#mk-auto", "auto"]', JS)
        self.assertIn('document.querySelector("#mk-mood").hidden = !mood;', JS)
        self.assertIn('data.grabando === false', JS)  # la t140 no lo manda: no decir que no se graba

    def test_ruta_sellada_y_solo_este_pc(self):
        self.assertIn("self._guard(_milkilla)", PY)
        self.assertIn('"milkilla": milkilla.VIGIA.viva()', PY)
        self.assertIn("http://127.0.0.1:", (ROOT / "milkilla.py").read_text(encoding="utf-8"))

    def test_escondida_hasta_verla(self):
        self.assertIn('if (!milkillaVista) hiddenTools.add("milkilla");', JS)
        self.assertIn('{ id: "milkilla", name: "Milkilla" }', JS)


def _con_chrome() -> bool:
    return bool(importlib.util.find_spec("playwright")) and any(
        os.path.exists(p) for p in ("/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"))


@unittest.skipUnless(_con_chrome(), "sin Chrome/Playwright")
class EnChrome(unittest.TestCase):
    """La página de verdad en Chrome sin ventana, con un LaZoo temporal (otro puerto) y la Milkilla falsa."""

    ESTADO = T140

    def setUp(self) -> None:
        import aprobacion
        import lazo
        from test_v056 import Base, CHROME
        from test_v057 import _ip

        self.lazo, self.chrome = lazo, CHROME
        self.base = Base("setUp")
        self.base.setUp()
        self.addCleanup(self.base.tearDown)
        antes = list(aprobacion.EXTRA_NETS)
        self.addCleanup(lambda: aprobacion.EXTRA_NETS.__setitem__(slice(None), antes))
        aprobacion.add_allowed("0.0.0.0/0")
        self.ip = _ip()
        if not self.ip or self.ip.startswith("127."):
            self.skipTest("sin IP de red")
        Falsa.visto = []
        Falsa.estado = self.ESTADO
        self.mk = HTTPServer(("127.0.0.1", 0), Falsa)
        threading.Thread(target=self.mk.serve_forever, daemon=True).start()
        self.addCleanup(self.mk.server_close)
        self.addCleanup(self.mk.shutdown)
        real = lazo.control.status
        for parche in (patch.object(milkilla, "PUERTO", self.mk.server_port),
                       patch.object(milkilla, "VIGIA", milkilla._Vigia()),
                       # Milkilla es de Windows: con un PC Linux la pastilla no sale.
                       patch.object(lazo.control, "status", lambda: {**real(), "platform": "Windows"})):
            parche.start()
            self.addCleanup(parche.stop)
        self.server = lazo.LazoServer(("0.0.0.0", 0), lazo.Handler)
        self.port = lazo.PORT = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    async def _hasta(self, pg, js: str, secs: float = 15, que: str = ""):
        t0 = time.time()
        while time.time() - t0 < secs:
            for d in [d for d in self.lazo.APPROVALS.listing() if d["state"] == "pendiente"]:
                self.lazo.APPROVALS.decide(d["id"], True)
            out = await pg.evaluate(js)
            if out:
                return out
            await asyncio.sleep(0.2)
        self.fail(f"no llegó: {que or js}")

    async def _abrir(self, p, antes: str = ""):
        """Empareja por el QR y abre la pastilla. Devuelve (navegador, página, errores de JS)."""
        b = await p.chromium.launch(executable_path=self.chrome, args=["--no-sandbox"])
        ctx = await b.new_context(viewport={"width": 400, "height": 800})
        await ctx.add_init_script("try { localStorage.setItem('lazo-milkilla', '1'); } catch (e) {}" + antes)
        pg = await ctx.new_page()
        errores: list = []
        pg.on("pageerror", lambda e: errores.append(str(e)))
        await pg.goto(self.lazo.PAIRING.phone_url("http", self.ip, self.port))
        await self._hasta(pg, "!document.querySelector('#app').hidden && document.querySelector('#status').dataset.link === 'on'",
                          que="entrar en la app")
        await pg.evaluate("openCube('milkilla')")
        await self._hasta(pg, "!document.querySelector('#view-milkilla').hidden && "
                              "document.querySelector('#mk-cancion').textContent.includes('Solstice')", que="la pastilla con la canción")
        return b, pg, errores

    def _ques(self) -> list:
        return [b.get("que") for ruta, _marca, b in Falsa.visto if ruta == "/reporte"]

    def test_mood_en_el_movil(self):
        asyncio.run(self._mood())

    async def _mood(self):
        from playwright.async_api import async_playwright

        texto = "document.querySelector('{}').textContent"
        async with async_playwright() as p:
            b, pg, errores = await self._abrir(p)
            # Lo que manda la t140 se ve; los ocho botones de la v1 siguen ahí y se pueden pulsar.
            await self._hasta(pg, texto.format("#mk-ver-mood") + " === 'Mood: oscura / enérgica'")
            self.assertEqual(await pg.evaluate(texto.format("#mk-ver-distorsion")), "Distorsión: Rasgado + Lente")
            self.assertEqual(await pg.evaluate(texto.format("#mk-ver-partir")), "Partir: 2")
            self.assertEqual(await pg.evaluate("[...document.querySelectorAll('[data-mk]')].filter((b) => !b.disabled && b.offsetHeight > 40).length"), 8)
            self.assertNotIn("no se está grabando", await pg.evaluate(texto.format("#mk-visuales")))
            # «Mood al revés»: oscura → pide luminosa, y la pastilla enseña el mood nuevo sin esperar al sondeo.
            await pg.click("#mk-reves")
            await self._hasta(pg, texto.format("#mk-ver-mood") + " === 'Mood: luminosa / enérgica'", secs=2)
            await pg.click("#mk-reves")
            await self._hasta(pg, texto.format("#mk-ver-mood") + " === 'Mood: oscura / enérgica'", secs=2)
            await pg.click("#mk-auto")
            await pg.click("[data-mk='gusta']")
            t0 = time.time()
            while self._ques() != ["luminosa", "oscura", "auto", "gusta"] and time.time() - t0 < 5:
                await asyncio.sleep(0.1)
            self.assertEqual(self._ques(), ["luminosa", "oscura", "auto", "gusta"])
            # Una Milkilla anterior a la t139: ni la línea ni los dos botones del mood.
            Falsa.estado = T132
            await self._hasta(pg, "document.querySelector('#mk-mood').hidden && document.querySelector('#mk-detalles').hidden")
            self.assertEqual(await pg.evaluate("document.querySelector('#mk-reves').offsetHeight"), 0)
            # Solo distorsión (sin mood): se ve la línea, pero no los botones del mood.
            Falsa.estado = {**T132, "distorsion": "Lente"}
            await self._hasta(pg, "!document.querySelector('#mk-detalles').hidden && document.querySelector('#mk-mood').hidden")
            self.assertTrue(await pg.evaluate("document.querySelector('#mk-ver-mood').hidden"))
            self.assertEqual(errores, [])
            await b.close()


if __name__ == "__main__":
    unittest.main()
