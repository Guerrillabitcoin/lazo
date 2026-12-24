"""Pruebas de la 0.92: reportar a SponsorBlock solo desde el móvil, sin abrir el Panel."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import avisar  # noqa: E402
import lazo  # noqa: E402
import pcapc  # noqa: E402
import patrocinios as P  # noqa: E402
import reportar  # noqa: E402

ROOT = Path(__file__).resolve().parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
MESA = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")

VIDEO = "abcdefghijk"


def iife_movil() -> str:
    a = JS.index("function reportarSponsorBlock")
    b = JS.index("})();", a)
    return JS[a:b]


def motor(foto, ruta):
    posts: list[dict] = []

    def _post(url, payload, query):
        posts.append({"url": url, "payload": payload, "query": query})
        return [{"UUID": "nuevo-uuid"}]

    r = reportar.Reportes(
        file=ruta,
        fetch=lambda _vid: [],
        post=_post,
        foto=lambda: dict(foto),
        clock=lambda: 2000.0,
    )
    return r, posts


class FotoYEnvio(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.ruta = Path(self.td.name) / "reportes.json"

    def tearDown(self):
        self.td.cleanup()

    def test_foto_sin_patrocinios_pide_el_id_a_la_ventana(self):
        st = {"title": "Un vídeo - YouTube", "pos": 12.3, "len": 200}
        vacio = mock.Mock(v={}, titulos={}, _recuerda=mock.Mock())
        with mock.patch.object(P, "PATROCINIOS", vacio):
            with mock.patch("control.youtube", return_value=st):
                with mock.patch("reportar._leer_id", return_value=VIDEO) as leer:
                    foto = reportar._foto_video()
        self.assertEqual(foto["video"], VIDEO)
        self.assertEqual(foto["pos"], 12.3)
        self.assertEqual(foto["duracion"], 200.0)
        self.assertEqual(foto["titulo"], "Un vídeo - YouTube")
        self.assertTrue(leer.called)
        self.assertIsNone(leer.call_args_list[0][0][1])

    def test_leer_id_prueba_la_ventana_actual_si_el_hwnd_no_da_id(self):
        inst = mock.Mock()
        inst.direccion.side_effect = (
            lambda h: "https://www.youtube.com/watch?v=" + VIDEO if str(h) == "99" else ""
        )
        with mock.patch.object(reportar, "_lector", return_value=inst), mock.patch("control._lock"), mock.patch(
            "control._find_youtube_unlocked", return_value={"id": "99", "title": "Un vídeo - YouTube"}
        ), mock.patch.object(P.PATROCINIOS, "_recuerda", mock.Mock()):
            vid = reportar._leer_id("Un vídeo", "12")
        self.assertEqual(vid, VIDEO)
        self.assertGreaterEqual(inst.direccion.call_count, 1)

    def test_enviar_no_usa_el_video_del_cuerpo_si_la_foto_no_trae_id(self):
        # 0.98: un id viejo en el cuerpo ya no basta; sin id fiable del que suena, no se envía.
        r, posts = motor({"video": "", "titulo": "X", "pos": 12, "duracion": 300}, self.ruta)
        with self.assertRaises(ValueError) as ctx:
            r.enviar({
                "inicio": 10, "fin": 40, "categoria": "sponsor", "confirmar": True, "video": VIDEO,
            })
        self.assertIn("asegurar", str(ctx.exception).lower())
        self.assertFalse(posts)

    def test_enviar_explica_pantalla_completa_si_hay_reproductor_sin_id(self):
        r, posts = motor({"video": "", "titulo": "X", "pos": 12, "duracion": 300}, self.ruta)
        with self.assertRaises(ValueError) as ctx:
            r.enviar({"inicio": 10, "fin": 40, "categoria": "sponsor", "confirmar": True})
        self.assertIn("pantalla completa", str(ctx.exception))
        self.assertIn("Panel", str(ctx.exception))
        self.assertFalse(posts)

    def test_enviar_explica_si_no_hay_youtube_en_el_pc(self):
        r, posts = motor({"video": "", "titulo": "", "pos": None, "duracion": 0}, self.ruta)
        with self.assertRaises(ValueError) as ctx:
            r.enviar({"inicio": 10, "fin": 40, "categoria": "sponsor", "confirmar": True})
        self.assertIn("No veo el vídeo de YouTube en este PC", str(ctx.exception))
        self.assertIn("Panel", str(ctx.exception))
        self.assertFalse(posts)


class InterfazMovil(unittest.TestCase):
    def test_version_apk_y_novedad(self):
        self.assertEqual(lazo.VERSION, "0.114")
        self.assertEqual(pcapc.VERSION, "0.114")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.114")
        self.assertEqual(reportar.AGENTE, "LaZoo/0.114")
        self.assertEqual(avisar.AGENTE, "LaZoo/0.114")
        self.assertTrue(README.startswith("# LaZoo 0.114"))
        self.assertIn("Novedad 0.92", README)
        self.assertIn("Novedad 0.91", README)
        self.assertIn('const PAGE_VERSION = "0.114"', JS)
        self.assertIn('<p class="ver">0.114', MESA)
        self.assertIn("<title>LaZoo 0.114</title>", HTML)
        mani = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', mani)
        self.assertIn('android:versionCode="67"', mani)

    def test_flujo_encima_de_la_ficha_y_confirmacion_propia(self):
        js = iife_movil()
        self.assertLess(HTML.index('id="yt-sb-flujo"'), HTML.index('id="yt-sb-ficha"'))
        self.assertLess(HTML.index('id="yt-sb-abrir"'), HTML.index('id="yt-sb-flujo"'))
        self.assertIn('id="yt-sb-ahora"', HTML)
        self.assertIn("class=\"split three\"", HTML)
        self.assertIn("Marcar inicio", HTML)
        self.assertIn("Marcar fin", HTML)
        self.assertIn("Enviar a SponsorBlock", HTML)
        self.assertIn("posParaMarcar", js)
        self.assertIn("ytPosNow", js)
        self.assertIn("function marcar(", js)
        self.assertIn("askConfirm", js)
        self.assertNotIn("confirm(", js)
        self.assertIn("body.video", js)
        self.assertIn("body.duracion", js)
        self.assertIn("no hace falta abrir el Panel", js)
        self.assertIn("pantalla completa", js)
        self.assertIn(".yt-sb-ahora", CSS)
        # El interruptor de avisar saltos sigue solo en el Panel.
        self.assertIn('id="sb-avisar"', MESA)
        self.assertNotIn('id="sb-avisar"', HTML)
        self.assertNotIn("Avisar a SponsorBlock cuando se salte", HTML)
        # El Panel no pierde marcas ni envío.
        self.assertIn("Marcar inicio", MESA)
        self.assertIn("Enviar a SponsorBlock", MESA)
        self.assertLess(MESA.index('id="sb-enviar"'), MESA.index('id="sb-ficha"'))

    def test_privacidad_sin_id_privado_ni_nombre_inventado(self):
        for blob, nombre in ((HTML, "html"), (MESA, "mesa"), (JS, "js"), (CSS, "css"), (README, "readme")):
            self.assertNotIn("user_id", blob, nombre)
            self.assertNotIn("userID", blob, nombre)
            self.assertNotIn("SpanAir", blob, nombre)
            self.assertNotIn("SpanAIr", blob, nombre)


if __name__ == "__main__":
    unittest.main()
