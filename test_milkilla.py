"""Pruebas de la pastilla de Milkilla VJ: votar y reportar desde el móvil."""
from __future__ import annotations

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

import milkilla

ROOT = Path(__file__).resolve().parent
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
PY = (ROOT / "lazo.py").read_text(encoding="utf-8")


class Falsa(BaseHTTPRequestHandler):
    visto: list = []

    def _di(self, code: int, obj: dict) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        if self.headers.get("X-Milkilla") != "1":
            return self._di(403, {})
        return self._di(200, {"cancion": "Hallucinogen - Solstice", "deck1": "Bio - Mitosis", "crossfade": 64})

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.visto.append((self.path, self.headers.get("X-Milkilla"), body))
        self._di(200, {"ok": True, "dicho": "eso no, fuera: Bio - Mitosis"})

    def log_message(self, *a) -> None:
        pass


class ConMilkilla(unittest.TestCase):
    def setUp(self) -> None:
        Falsa.visto = []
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


class Interfaz(unittest.TestCase):
    def test_los_botones_son_reportes_que_existen(self):
        ids = re.findall(r'data-mk="(\w+)"', HTML)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(ids) | {"nota"}, set(milkilla.REPORTES))

    def test_ruta_sellada_y_solo_este_pc(self):
        self.assertIn("self._guard(_milkilla)", PY)
        self.assertIn('"milkilla": milkilla.VIGIA.viva()', PY)
        self.assertIn("http://127.0.0.1:", (ROOT / "milkilla.py").read_text(encoding="utf-8"))

    def test_escondida_hasta_verla(self):
        self.assertIn('if (!milkillaVista) hiddenTools.add("milkilla");', JS)
        self.assertIn('{ id: "milkilla", name: "Milkilla" }', JS)


if __name__ == "__main__":
    unittest.main()
