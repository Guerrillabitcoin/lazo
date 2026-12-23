"""Pruebas de la 0.102: el Panel vuelve a enviar reportes a SponsorBlock.

Desde la 0.98 el botón «Enviar a SponsorBlock» del Panel recargaba el estado con
`sbCargar()`, que devolvía lo de `pintarSB` (nada): creía siempre que no había vídeo
y contestaba «No pude asegurar qué vídeo es el que suena», aunque encima se viera el
título y el id. Además, la barra de direcciones se leía con un `mando.Mando()` nuevo
en cada sondeo (un PowerShell nuevo cada vez en Windows).
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import avisar  # noqa: E402
import lazo  # noqa: E402
import mando  # noqa: E402
import patrocinios as P  # noqa: E402
import pcapc  # noqa: E402
import reportar  # noqa: E402

ROOT = Path(__file__).resolve().parent
MESA = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")
VIDEO = "XE9z9RX7HkQ"
TITULO = "El hombre que hundió a Saylor - YouTube"


class Version(unittest.TestCase):
    def test_version(self):
        self.assertEqual(lazo.VERSION, "0.111")
        self.assertEqual(pcapc.VERSION, "0.111")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.111")
        self.assertEqual(reportar.AGENTE, "LaZoo/0.111")
        self.assertEqual(avisar.AGENTE, "LaZoo/0.111")
        self.assertTrue(README.startswith("# LaZoo 0.111"))
        self.assertIn("Novedad 0.102", README)
        self.assertIn('const PAGE_VERSION = "0.111"', JS)
        self.assertIn('<p class="ver">0.111', MESA)
        self.assertIn("<title>LaZoo 0.111</title>", HTML)


class PanelEnvia(unittest.TestCase):
    """El Panel de verdad en Chrome, con el PC simulado."""

    def _panel(self, estado: dict):
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("google-chrome-stable")
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("sin playwright")
        if not chrome:
            self.skipTest("sin Chrome")
        enviados: list[dict] = []
        dialogos: list[str] = []

        def atender(route):
            req = route.request
            ruta = req.url.split("lazoo.test", 1)[1].split("?", 1)[0]
            if ruta == "/mesa":
                return route.fulfill(status=200, content_type="text/html; charset=utf-8", body=MESA)
            if ruta == "/api/reportar":
                body = {}
                if req.method == "POST":
                    body = json.loads(req.post_data or "{}")
                if body.get("accion") == "enviar":
                    enviados.append(body)
                    return route.fulfill(status=200, content_type="application/json",
                                         body=json.dumps({**estado, "enviado": True}))
                return route.fulfill(status=200, content_type="application/json", body=json.dumps(estado))
            if ruta.startswith("/api/"):
                return route.fulfill(status=200, content_type="application/json", body="{}")
            return route.fulfill(status=200, content_type="text/javascript", body="")

        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=chrome, args=["--no-sandbox", "--disable-gpu"])
            try:
                page = b.new_page(viewport={"width": 1366, "height": 900})
                page.route("**/*", atender)
                page.on("dialog", lambda d: (dialogos.append(d.message), d.accept()))
                page.goto("http://lazoo.test/mesa", wait_until="domcontentloaded")
                page.wait_for_function(
                    "() => document.querySelector('#sb-tipos') && document.querySelector('#sb-tipos').children.length > 0",
                    timeout=8000)
                page.click("#sb-inicio")
                page.click("#sb-fin")
                page.click("#sb-enviar")
                page.wait_for_timeout(700)
                aviso = page.evaluate(
                    "() => { const a = document.querySelector('#sb-aviso'); return a && !a.hidden ? a.textContent : ''; }")
            finally:
                b.close()
        return enviados, dialogos, aviso

    def _estado(self, **cambios) -> dict:
        st = {
            "video": VIDEO, "titulo": TITULO, "pos": 384.0, "duracion": 900.0,
            "url_yt": "https://www.youtube.com/watch?v=" + VIDEO,
            "marcas": [], "hay_marcas": False, "categoria": "selfpromo", "cerca": None, "pregunta": None,
            "categorias": [{"id": c, "nombre": P.NOMBRES[c]} for c in P.CATEGORIAS],
        }
        st.update(cambios)
        return st

    def test_enviar_desde_el_panel_manda_el_video_que_se_ve(self):
        enviados, dialogos, aviso = self._panel(self._estado())
        self.assertNotIn("No pude asegurar", aviso)
        self.assertEqual(len(enviados), 1, f"no se envió; aviso: {aviso!r}")
        self.assertEqual(enviados[0]["video"], VIDEO)
        self.assertTrue(enviados[0]["confirmar"])
        self.assertEqual(len(dialogos), 1)
        self.assertIn(VIDEO, dialogos[0])
        self.assertIn("El hombre que hundió a Saylor", dialogos[0])

    def test_sin_video_no_envia_y_dice_por_que(self):
        motivo = reportar.AVISOS_VIDEO["sin_direccion"]
        st = self._estado(video="", url_yt="", motivo_video="sin_direccion", aviso_video=motivo)
        enviados, dialogos, aviso = self._panel(st)
        self.assertFalse(enviados)
        self.assertFalse(dialogos)
        self.assertEqual(aviso, motivo)

    def test_sbcargar_devuelve_el_estado(self):
        trozo = MESA.split("function sbCargar(", 1)[1].split("function sbAccion", 1)[0]
        self.assertIn("return st;", trozo)
        self.assertNotIn(".then(pintarSB)", MESA)


class MovilEnvia(unittest.TestCase):
    def test_si_el_pc_no_contesta_no_dice_que_no_hay_video(self):
        trozo = JS.split("async function enviarConConfirmacion()", 1)[1].split("const ok = await askConfirm", 1)[0]
        self.assertIn('fresco: true', trozo)
        self.assertIn("if (!stAhora)", trozo)
        self.assertIn("El PC no contestó", trozo)
        self.assertIn("stAhora.aviso_video", trozo)


class LectorCompartido(unittest.TestCase):
    def setUp(self):
        reportar._sin_barra.clear()

    def test_la_barra_se_lee_con_el_mando_compartido(self):
        self.assertIs(reportar._lector(), mando.MANDO)
        codigo = (ROOT / "reportar.py").read_text(encoding="utf-8")
        self.assertNotIn("mando.Mando()", codigo.split("def _lector", 1)[1].split('"""', 2)[2])

    def _con_barra(self, direccion):
        lector = mock.Mock()
        lector.direccion.side_effect = direccion
        return lector, (
            mock.patch.object(reportar, "_lector", return_value=lector),
            mock.patch("control._lock"),
            mock.patch("control._find_youtube_unlocked", return_value={"id": "99", "title": TITULO}),
            mock.patch.object(P.PATROCINIOS, "_recuerda", mock.Mock()),
        )

    def test_un_fallo_no_se_reintenta_en_cada_sondeo(self):
        lector, parches = self._con_barra(lambda h: "")
        with parches[0], parches[1], parches[2], parches[3]:
            for _ in range(5):
                self.assertEqual(reportar._leer_id(TITULO, None), "")
            self.assertEqual(lector.direccion.call_count, 1)
            # Al enviar (fresco) se lee siempre.
            self.assertEqual(reportar._leer_id(TITULO, None, fresco=True), "")
            self.assertEqual(lector.direccion.call_count, 2)

    def test_tras_la_espera_se_vuelve_a_leer_y_acierta(self):
        respuestas = iter(["", "https://www.youtube.com/watch?v=" + VIDEO])
        lector, parches = self._con_barra(lambda h: next(respuestas))
        with parches[0], parches[1], parches[2], parches[3]:
            self.assertEqual(reportar._leer_id(TITULO, None), "")
            for clave in list(reportar._sin_barra):
                reportar._sin_barra[clave] -= reportar.REINTENTO_BARRA + 1
            self.assertEqual(reportar._leer_id(TITULO, None), VIDEO)
            self.assertFalse(reportar._sin_barra)


class Motivo(unittest.TestCase):
    def test_motivos(self):
        self.assertEqual(reportar.motivo_sin_video(VIDEO, TITULO, 3.0), "")
        self.assertEqual(reportar.motivo_sin_video("", TITULO, None), "sin_direccion")
        self.assertEqual(reportar.motivo_sin_video("", "", 3.0), "sin_direccion")
        self.assertEqual(reportar.motivo_sin_video("", "", None), "sin_youtube")

    def test_el_estado_lleva_el_aviso_solo_si_falta_el_video(self):
        ruta = Path(tempfile.mkdtemp()) / "reportes.json"
        con = reportar.Reportes(file=ruta, foto=lambda: {"video": VIDEO, "titulo": TITULO, "pos": 3, "duracion": 60},
                                fetch=lambda v: [])
        self.assertNotIn("aviso_video", con.status())
        self.assertNotIn("aviso_video", con.resumen())
        sin = reportar.Reportes(file=ruta, foto=lambda: {"video": "", "titulo": TITULO, "pos": 3, "duracion": 60},
                                fetch=lambda v: [])
        self.assertEqual(sin.status()["motivo_video"], "sin_direccion")
        self.assertIn("pantalla completa", sin.resumen()["aviso_video"])
        nada = reportar.Reportes(file=ruta, foto=lambda: {"video": "", "titulo": "", "pos": None, "duracion": 0},
                                 fetch=lambda v: [])
        self.assertEqual(nada.status()["motivo_video"], "sin_youtube")


if __name__ == "__main__":
    unittest.main()
