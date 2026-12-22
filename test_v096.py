"""Pruebas de la 0.96: el reporte es del vídeo que estás viendo, no el de otra ventana."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import avisar  # noqa: E402
import control  # noqa: E402
import lazo  # noqa: E402
import linux_yt  # noqa: E402
import pcapc  # noqa: E402
import patrocinios as P  # noqa: E402
import reportar  # noqa: E402
import test_v067  # noqa: E402

ROOT = Path(__file__).resolve().parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
MESA = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")

A = {"id": "1", "title": "Gatos - YouTube - Google Chrome", "process": "chrome"}
B = {"id": "2", "title": "Perros - YouTube - Google Chrome", "process": "chrome"}
VID_A = "aaaaaaaaaaa"
VID_B = "bbbbbbbbbbb"


def ses(title, status="Paused", app="chrome.exe"):
    return {"app": app, "status": status, "title": title, "artist": "", "pos": 0, "len": 100, "rate": 1}


def pagina_dos(activa_a=False, activa_b=False):
    """Dos ventanas de YouTube (A=Gatos, B=Perros); ninguna ACTIVE si el Panel está delante."""
    def marco(titulo, vid, activo):
        barra = test_v067.N("entry", "Barra de direcciones", texto=f"youtube.com/watch?v={vid}")
        doc = test_v067.N("document web", titulo.split(" - ")[0], [
            test_v067.N("section", "Reproductor de vídeo de YouTube", []),
        ])
        return test_v067.N("frame", titulo, [test_v067.N("tool bar", "", [barra]), doc], activo=activo)

    m_a = marco("Gatos - YouTube - Brave", VID_A, activa_a)
    m_b = marco("Perros - YouTube - Brave", VID_B, activa_b)
    # Orden del árbol: B primero (como a veces pasa); ACTIVE ninguno → antes cogía B.
    brave = test_v067.N("application", "Brave", [m_b, m_a])
    raiz = test_v067.N("desktop", "main", [brave])
    return SimpleNamespace(raiz=raiz, marco_a=m_a, marco_b=m_b)


class Version(unittest.TestCase):
    def test_version_apk_y_novedad(self):
        self.assertEqual(lazo.VERSION, "0.109")
        self.assertEqual(pcapc.VERSION, "0.109")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.109")
        self.assertEqual(reportar.AGENTE, "LaZoo/0.109")
        self.assertEqual(avisar.AGENTE, "LaZoo/0.109")
        self.assertTrue(README.startswith("# LaZoo 0.109"))
        self.assertIn("Novedad 0.96", README)
        self.assertIn("Novedad 0.95", README)
        self.assertIn('const PAGE_VERSION = "0.109"', JS)
        self.assertIn('<p class="ver">0.109', MESA)
        self.assertIn("<title>LaZoo 0.109</title>", HTML)
        mani = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', mani)
        self.assertIn('android:versionCode="67"', mani)


class ElegirVentana(unittest.TestCase):
    def test_sonando_gana_aunque_panel_delante_y_otra_primera(self):
        # Panel delante: ninguna ACTIVE. A suena; B es la primera del árbol.
        row, why = control.elegir_youtube(
            [B, A], [ses("Gatos", "Playing"), ses("Perros")], {"id": "2", "title": B["title"]})
        self.assertEqual((row["id"], why), ("1", "sonando"))

    def test_activa_antes_que_recordada(self):
        row, why = control.elegir_youtube(
            [A, dict(B, active=True)], [ses("Gatos"), ses("Perros")], {"id": "1", "title": A["title"]})
        self.assertEqual((row["id"], why), ("2", "activa"))

    def test_linux_elegir_ventana_por_mpris(self):
        p = pagina_dos()
        t = test_v067.T(p.raiz)
        vents = linux_yt.ventanas_youtube(t)
        self.assertEqual([x[1] for x in vents], [
            "Perros - YouTube - Brave", "Gatos - YouTube - Brave",
        ])  # sin ACTIVE: orden del árbol
        # A suena → Gatos, no la primera (Perros).
        elegida = linux_yt.elegir_ventana(
            vents,
            [{"app": "brave", "titulo": "Gatos", "estado": "playing"},
             {"app": "brave", "titulo": "Perros", "estado": "paused"}],
            memory={"id": "", "title": ""},
        )
        self.assertIsNotNone(elegida)
        self.assertIn("Gatos", elegida[1])

    def test_linux_find_row_con_panel_delante(self):
        p = pagina_dos()  # ninguna ACTIVE
        t = test_v067.T(p.raiz)
        sesiones = [
            {"app": "brave.instance1", "titulo": "Gatos", "estado": "playing",
             "pos": 10.0, "len": 100.0, "vel": 1.0, "saltar": True},
            {"app": "brave.instance2", "titulo": "Perros", "estado": "paused",
             "pos": 3.0, "len": 200.0, "vel": 1.0, "saltar": True},
        ]
        l = linux_yt.Linux(arbol=t, sesiones=lambda: sesiones, saltar=lambda *a: True,
                           espera=lambda _s: None)
        linux_yt.quitar_glib()
        row = l.find_row()
        self.assertIsNotNone(row)
        self.assertIn("Gatos", row["title"])
        # La URL de mira debe ser la de Gatos (A), no la de Perros (primera).
        mira = l.orden(json.dumps({"c": "mira", "url": True}))
        self.assertTrue(mira.get("ok", True))
        self.assertIn(VID_A, mira.get("url") or "")
        self.assertNotIn(VID_B, mira.get("url") or "")


class FotoVideo(unittest.TestCase):
    def setUp(self):
        self.saved_v = dict(getattr(P.PATROCINIOS, "v", {}) or {})
        self.saved_titulos = dict(P.PATROCINIOS.titulos)
        P.PATROCINIOS.v = {}
        P.PATROCINIOS.titulos = {}

    def tearDown(self):
        P.PATROCINIOS.v = self.saved_v
        P.PATROCINIOS.titulos = self.saved_titulos

    def test_no_mezcla_titulo_de_a_con_id_de_b(self):
        # Status (suena A) + PATROCINIOS.v apunta a B → el id tiene que ser el de A o vacío.
        P.PATROCINIOS.v = {"vid": VID_B, "vid_url": VID_B, "titulo": "Perros - YouTube - Brave", "hwnd": "atspi"}
        P.PATROCINIOS.titulos = {P._limpio("Gatos"): VID_A, P._limpio("Perros"): VID_B}
        st = {"title": "Gatos - YouTube - Google Chrome", "pos": 42.0, "len": 300.0}
        with mock.patch("control.youtube", return_value=st):
            with mock.patch.object(reportar, "_leer_id", return_value=""):
                with mock.patch.object(reportar, "_leer_id_linux", return_value=""):
                    foto = reportar._foto_video()
        self.assertIn("Gatos", foto["titulo"])
        self.assertEqual(foto["video"], VID_A)
        self.assertNotEqual(foto["video"], VID_B)

    def test_sin_id_fiable_no_usa_el_de_otra_ventana(self):
        P.PATROCINIOS.v = {"vid": VID_B, "titulo": "Perros - YouTube - Brave"}
        P.PATROCINIOS.titulos = {P._limpio("Perros"): VID_B}  # Gatos no está mapeado
        st = {"title": "Gatos - YouTube - Google Chrome", "pos": 5.0, "len": 100.0}
        with mock.patch("control.youtube", return_value=st):
            with mock.patch.object(reportar, "_leer_id", return_value=""):
                with mock.patch.object(reportar, "_leer_id_linux", return_value=""):
                    foto = reportar._foto_video()
        self.assertIn("Gatos", foto["titulo"])
        self.assertEqual(foto["video"], "")  # mejor vacío que el id de B

    def test_mismo_video_acepta_v(self):
        P.PATROCINIOS.v = {"vid": VID_A, "titulo": "Gatos - YouTube - Brave"}
        st = {"title": "Gatos - YouTube - Google Chrome", "pos": 1.0, "len": 50.0}
        with mock.patch("control.youtube", return_value=st):
            with mock.patch.object(reportar, "_leer_id", return_value=""):
                with mock.patch.object(reportar, "_leer_id_linux", return_value=""):
                    foto = reportar._foto_video()
        self.assertEqual(foto["video"], VID_A)

    def test_youtube_ultima_no_ancla_si_otra_suena(self):
        # Memoria de B; A suena → foto/elegir cogen A.
        mem = {"id": "2", "title": B["title"]}
        row, why = control.elegir_youtube(
            [A, B], [ses("Gatos", "Playing"), ses("Perros")], mem)
        self.assertEqual((row["id"], why), ("1", "sonando"))


class EnviarMismoVideo(unittest.TestCase):
    def test_enviar_usa_el_video_de_la_foto(self):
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
        st = r.enviar({"inicio": 10, "fin": 25, "categoria": "sponsor", "confirmar": True})
        self.assertTrue(st["enviado"])
        self.assertEqual(posts[0]["videoID"], VID_A)
        self.assertEqual(st["historial"][0]["video"], VID_A)


if __name__ == "__main__":
    unittest.main()
