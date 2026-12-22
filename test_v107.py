"""Pruebas de la 0.107: preguntas con opciones y parar los efectos (Milkilla t148 o posterior)."""

from __future__ import annotations

import json
import os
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
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")
AGENTS = (ROOT / "AGENTS.md").read_text(encoding="utf-8")

PREG = {"id": "p7", "tipo": "opcion", "texto": "¿Cuál cambiarías?", "sobre": "El que elijas se cambia", "hace": 21, "caduca": 55,
        "etiquetas": [], "cambialo": False, "opciones": ["Bio -  Mitosis", "Weave", "Ninguno", "Los dos"]}


def con(**cambios) -> dict:
    return {"version": "t148", "puede": ["opcion", "parar", "volar"], "parado": False, "preguntas": "si",
            "pregunta": {**PREG, **cambios}}


class Falsa(BaseHTTPRequestHandler):
    visto: list = []
    estado: dict = {}

    def _di(self, obj: dict) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        type(self).visto.append((self.path, self.headers.get("X-Pastilla"), None))
        self._di(type(self).estado)

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).visto.append((self.path, self.headers.get("X-Pastilla"), body))
        self._di({"ok": True, "dicho": "hecho"})

    def log_message(self, *a) -> None:
        pass


class Opciones(unittest.TestCase):
    def setUp(self) -> None:
        Falsa.visto, Falsa.estado = [], con()
        milkilla._vistas.clear()
        self.srv = HTTPServer(("127.0.0.1", 0), Falsa)
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.p = patch.object(milkilla, "PUERTO", self.srv.server_port)
        self.p.start()

    def tearDown(self) -> None:
        self.p.stop()
        self.srv.shutdown()
        self.srv.server_close()

    def test_llega_al_movil(self):
        st = milkilla.estado()
        self.assertEqual(st["pregunta"]["opciones"], ["Bio - Mitosis", "Weave", "Ninguno", "Los dos"])
        self.assertEqual(st["puede"], ["opcion", "parar"])
        self.assertIs(st["parado"], False)
        self.assertEqual(Falsa.visto[0][:2], ("/estado", "2"))  # así sabe Milkilla que puede mandarlas

    def test_responder(self):
        milkilla.estado()
        out = milkilla.hacer({"respuesta": {"id": "p7", "opcion": "Bio - Mitosis", "tarda": 1200}})
        self.assertEqual((out["pregunta"], out["detail"]), ("ok", "hecho"))
        ruta, _, cuerpo = Falsa.visto[-1]
        self.assertEqual(ruta, "/respuesta")
        self.assertEqual(cuerpo["opcion"], "Bio -  Mitosis")  # tal como la mandó Milkilla
        self.assertIsNone(cuerpo["estrellas"])

    def test_como_la_manda_el_movil(self):
        milkilla.estado()
        milkilla.responder({"id": "p7", "estrellas": None, "saltada": False, "etiquetas": [], "mood": None, "tarda": 5,
                            "cambialo": False, "opcion": "Weave"})
        self.assertEqual(Falsa.visto[-1][2]["opcion"], "Weave")

    def test_saltar(self):
        milkilla.estado()
        milkilla.responder({"id": "p7", "saltada": True})
        self.assertTrue(Falsa.visto[-1][2]["saltada"])
        self.assertNotIn("opcion", Falsa.visto[-1][2])

    def test_lo_invalido_no_llega(self):
        milkilla.estado()
        antes = len(Falsa.visto)
        for malo in ({}, {"opcion": "Otra"}, {"opcion": 3}, {"estrellas": 4}, {"opcion": "Weave", "estrellas": 4},
                     {"opcion": "Weave", "mood": "ok"}, {"opcion": "Weave", "cambialo": True}):
            with self.assertRaises(ValueError, msg=repr(malo)):
                milkilla.responder({"id": "p7", **malo})
        self.assertEqual(len(Falsa.visto), antes)

    def test_opciones_raras(self):
        for malas in (None, "a", [], ["una"], ["a", "a"], ["a", "b", "c", "d", "e"], [1, 2]):
            Falsa.estado = con(opciones=malas)
            self.assertIsNone(milkilla.estado()["pregunta"], repr(malas))

    def test_opcion_en_una_de_estrellas(self):
        Falsa.estado = con(tipo="drop")
        self.assertNotIn("opciones", milkilla.estado()["pregunta"])
        with self.assertRaises(ValueError):
            milkilla.responder({"id": "p7", "opcion": "Weave"})
        milkilla.responder({"id": "p7", "estrellas": 4})
        self.assertNotIn("opcion", Falsa.visto[-1][2])

    def test_parar(self):
        self.assertTrue(milkilla.reportar({"que": "parar"})["ok"])
        self.assertEqual(Falsa.visto[-1][2]["que"], "parar")


class Pagina(unittest.TestCase):
    def test_parar_oculto_de_serie(self):
        self.assertIn('data-mk="parar" hidden', HTML)
        self.assertIn('id="mk-p-opciones"', HTML)
        self.assertIn(".mk-p-opciones", CSS)

    def test_js(self):
        self.assertLess(JS.index("mkPuede(mkAhora);"), JS.index("mkPreguntas(mkAhora);"))
        self.assertIn("cuerpo.opcion = mkP.opcion", JS)


class Version(unittest.TestCase):
    def test_version(self):
        self.assertEqual(lazo.VERSION, "0.110")
        self.assertEqual(pcapc.VERSION, "0.110")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.110")
        self.assertEqual(reportar.AGENTE, "LaZoo/0.110")
        self.assertEqual(avisar.AGENTE, "LaZoo/0.110")
        self.assertIn('const PAGE_VERSION = "0.110"', JS)

    def test_notas(self):
        self.assertIn("Novedad 0.107", README)
        self.assertTrue(("- 0." + "107 (rama `claude/milkilla-opciones`") in AGENTS)


if __name__ == "__main__":
    unittest.main()
