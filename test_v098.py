"""Pruebas de la 0.98: el reporte es del vídeo que suena; título e id coinciden."""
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
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")
PY = (ROOT / "reportar.py").read_text(encoding="utf-8")

VID_A = "aaaaaaaaaaa"
VID_B = "bbbbbbbbbbb"


class Version(unittest.TestCase):
    def test_version_apk_y_novedad(self):
        self.assertEqual(lazo.VERSION, "0.108")
        self.assertEqual(pcapc.VERSION, "0.108")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.108")
        self.assertEqual(reportar.AGENTE, "LaZoo/0.108")
        self.assertEqual(avisar.AGENTE, "LaZoo/0.108")
        self.assertTrue(README.startswith("# LaZoo 0.108"))
        self.assertIn("Novedad 0.99", README)
        self.assertIn("Novedad 0.98", README)
        self.assertIn("Novedad 0.97", README)
        self.assertIn('const PAGE_VERSION = "0.108"', JS)
        self.assertIn('<p class="ver">0.108', MESA)
        self.assertIn("<title>LaZoo 0.108</title>", HTML)
        mani = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', mani)
        self.assertIn('android:versionCode="67"', mani)


class TitulosEstrictos(unittest.TestCase):
    def test_una_palabra_compartida_no_basta(self):
        # Canal / palabra común: antes _titulos_mismo_video decía que eran el mismo.
        self.assertFalse(reportar._titulos_mismo_video(
            "Entrevista oficial con Ana - YouTube - Brave",
            "Resumen oficial del partido - YouTube - Chrome",
        ))
        self.assertFalse(reportar._titulos_mismo_video(
            "Gatos divertidos",
            "Perros divertidos",
        ))

    def test_mismo_titulo_o_contencion(self):
        self.assertTrue(reportar._titulos_mismo_video(
            "Gatos - YouTube - Google Chrome",
            "Gatos - YouTube - Brave",
        ))
        self.assertTrue(reportar._titulos_mismo_video(
            "Cómo cocinar paella valenciana paso a paso",
            "Cómo cocinar paella valenciana paso a paso - YouTube",
        ))

    def test_cache_titulo_no_reutiliza_id_por_una_palabra(self):
        saved = dict(P.PATROCINIOS.titulos)
        try:
            P.PATROCINIOS.titulos = {
                P._limpio("Entrevista oficial con Ana"): VID_B,
            }
            # Título nuevo que solo comparte «oficial» → no debe devolver VID_B.
            self.assertEqual(
                reportar._vid_de_titulo("Resumen oficial del partido - YouTube"),
                "",
            )
        finally:
            P.PATROCINIOS.titulos = saved


class EnviarVideoActual(unittest.TestCase):
    def test_body_video_viejo_no_gana_sobre_el_que_suena(self):
        posts = []

        def post(url, payload, query):
            posts.append(payload)
            return [{"UUID": "aa" * 32}]

        r = reportar.Reportes(
            file=Path(tempfile.mkdtemp()) / "reportes.json",
            fetch=lambda _v: [],
            post=post,
            get=lambda *a, **k: {},
            foto=lambda: {"video": VID_A, "titulo": "Gatos", "pos": 20.0, "duracion": 200.0},
        )
        with self.assertRaises(ValueError) as ctx:
            r.enviar({
                "inicio": 10, "fin": 25, "categoria": "sponsor", "confirmar": True,
                "video": VID_B,  # el que tenía el Panel (otro vídeo)
            })
        self.assertIn("no es el que tenía", str(ctx.exception).lower())
        self.assertFalse(posts)

    def test_enviar_usa_foto_aunque_el_cuerpo_traiga_el_mismo(self):
        posts = []

        def post(url, payload, query):
            posts.append(payload)
            return [{"UUID": "bb" * 32}]

        r = reportar.Reportes(
            file=Path(tempfile.mkdtemp()) / "reportes.json",
            fetch=lambda _v: [],
            post=post,
            get=lambda *a, **k: {},
            foto=lambda: {"video": VID_A, "titulo": "Gatos", "pos": 20.0, "duracion": 200.0},
        )
        st = r.enviar({
            "inicio": 10, "fin": 25, "categoria": "sponsor", "confirmar": True,
            "video": VID_A,
        })
        self.assertTrue(st["enviado"])
        self.assertEqual(posts[0]["videoID"], VID_A)
        self.assertEqual(st["historial"][0]["video"], VID_A)
        self.assertEqual(st.get("url_yt"), "https://www.youtube.com/watch?v=" + VID_A)

    def test_sin_id_en_foto_no_envia_el_del_cuerpo(self):
        posts = []
        r = reportar.Reportes(
            file=Path(tempfile.mkdtemp()) / "reportes.json",
            fetch=lambda _v: [],
            post=lambda *a, **k: posts.append(a) or [{"UUID": "cc" * 32}],
            get=lambda *a, **k: {},
            foto=lambda: {"video": "", "titulo": "Gatos", "pos": 5.0, "duracion": 100.0},
        )
        with self.assertRaises(ValueError) as ctx:
            r.enviar({
                "inicio": 1, "fin": 10, "categoria": "sponsor", "confirmar": True,
                "video": VID_B,
            })
        self.assertIn("asegurar", str(ctx.exception).lower())
        self.assertFalse(posts)


class FotoYResumen(unittest.TestCase):
    def setUp(self):
        self.saved_v = dict(getattr(P.PATROCINIOS, "v", {}) or {})
        self.saved_titulos = dict(P.PATROCINIOS.titulos)
        P.PATROCINIOS.v = {}
        P.PATROCINIOS.titulos = {}

    def tearDown(self):
        P.PATROCINIOS.v = self.saved_v
        P.PATROCINIOS.titulos = self.saved_titulos

    def test_sin_youtube_ahora_no_enseña_titulo_viejo(self):
        P.PATROCINIOS.v = {"vid": VID_B, "titulo": "Perros - YouTube - Brave", "hwnd": "1"}
        with mock.patch("control.youtube", return_value={}):
            with mock.patch.object(reportar, "_leer_id", return_value=""):
                with mock.patch.object(reportar, "_leer_id_linux", return_value=""):
                    foto = reportar._foto_video()
        self.assertEqual(foto["titulo"], "")
        self.assertEqual(foto["video"], "")

    def test_resumen_no_usa_patrocinios_v_viejo(self):
        P.PATROCINIOS.v = {"vid": VID_B, "titulo": "Perros viejos"}
        r = reportar.Reportes(
            file=Path(tempfile.mkdtemp()) / "reportes.json",
            fetch=lambda _v: [],
            foto=lambda: {"video": VID_A, "titulo": "Gatos ahora", "pos": 1.0, "duracion": 50.0},
        )
        s = r.resumen()
        self.assertEqual(s["video"], VID_A)
        self.assertIn("Gatos", s["titulo"])
        self.assertNotIn("Perros", s["titulo"])
        self.assertEqual(s.get("url_yt"), "https://www.youtube.com/watch?v=" + VID_A)

    def test_foto_no_mezcla_por_palabra_suelta(self):
        P.PATROCINIOS.v = {
            "vid": VID_B,
            "titulo": "Noticias oficial del día - YouTube",
        }
        P.PATROCINIOS.titulos = {
            P._limpio("Noticias oficial del día"): VID_B,
        }
        st = {"title": "Documental oficial de ballenas - YouTube - Chrome", "pos": 3.0, "len": 90.0}
        with mock.patch("control.youtube", return_value=st):
            with mock.patch.object(reportar, "_leer_id", return_value=""):
                with mock.patch.object(reportar, "_leer_id_linux", return_value=""):
                    foto = reportar._foto_video()
        self.assertIn("ballenas", foto["titulo"].lower())
        self.assertEqual(foto["video"], "")  # mejor vacío que el id de B


class InterfazConfirmacion(unittest.TestCase):
    def test_panel_confirma_con_titulo_y_enlace(self):
        self.assertIn("pintarVideoLinea", MESA)
        self.assertIn("url_yt", MESA)
        self.assertIn("¿Enviar al vídeo", MESA)
        self.assertIn("youtube.com/watch?v=", MESA)
        # Ya no manda a ciegas el sb.st.video sin refrescar.
        self.assertIn("sbCargar().then", MESA)

    def test_movil_confirma_con_titulo_y_enlace(self):
        self.assertIn("Vídeo: «", JS)
        self.assertIn("url_yt", JS)
        self.assertIn("youtube.com/watch?v=", JS)

    def test_codigo_documenta_el_arreglo(self):
        self.assertIn("body_vid and foto_vid", PY)
        self.assertIn("need = max(2", PY)


if __name__ == "__main__":
    unittest.main()
