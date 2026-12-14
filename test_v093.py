"""Pruebas de la 0.93: al marcar el fin en el móvil, pedir tipo si falta y enviar con confirmación."""
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import avisar  # noqa: E402
import lazo  # noqa: E402
import pcapc  # noqa: E402
import reportar  # noqa: E402

ROOT = Path(__file__).resolve().parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
MESA = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")


def iife_movil() -> str:
    a = JS.index("function reportarSponsorBlock")
    b = JS.index("})();", a)
    return JS[a:b]


class InterfazMovil(unittest.TestCase):
    def test_version_apk_y_novedad(self):
        self.assertEqual(lazo.VERSION, "0.100")
        self.assertEqual(pcapc.VERSION, "0.100")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.100")
        self.assertEqual(reportar.AGENTE, "LaZoo/0.100")
        self.assertEqual(avisar.AGENTE, "LaZoo/0.100")
        self.assertTrue(README.startswith("# LaZoo 0.100"))
        self.assertIn("Novedad 0.93", README)
        self.assertIn("Novedad 0.92", README)
        self.assertIn('const PAGE_VERSION = "0.100"', JS)
        self.assertIn('<p class="ver">0.100', MESA)
        self.assertIn("<title>LaZoo 0.100</title>", HTML)
        mani = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', mani)
        self.assertIn('android:versionCode="67"', mani)

    def test_marcar_fin_pide_tipo_o_confirma_y_envia(self):
        js = iife_movil()
        self.assertIn("catElegida: false", js)
        self.assertIn("function elegirTipo(", js)
        self.assertIn("sb.catElegida = true", js)
        self.assertIn("function pedirTipo(", js)
        self.assertIn("Elige el tipo de tramo", js)
        self.assertIn("function enviarConConfirmacion(", js)
        self.assertIn("askConfirm", js)
        self.assertNotIn("confirm(", js)
        self.assertIn('if (sb.catElegida) await enviarConConfirmacion()', js)
        self.assertIn("else pedirTipo()", js)
        # El default interno no cuenta como elección.
        self.assertIn('cat: "sponsor"', js)
        self.assertNotIn("sb.catElegida = true", js.split("function elegirTipo(")[0])
        # Tras elegir tipo, si estábamos esperando, confirma y envía.
        elegir = js.split("function elegirTipo(")[1].split("async function enviarConConfirmacion(")[0]
        self.assertIn("sb.esperandoTipo", elegir)
        self.assertIn("enviarConConfirmacion()", elegir)
        # Sin confirmación no se manda; el botón manual sigue ahí.
        self.assertIn("confirmar: true", js)
        self.assertIn('id="yt-sb-enviar"', HTML)
        self.assertIn("Enviar a SponsorBlock", HTML)
        self.assertIn('enviarConConfirmacion()', js[js.index('yt-sb-enviar'):])
        # El interruptor de avisar saltos sigue solo en el Panel.
        self.assertIn('id="sb-avisar"', MESA)
        self.assertNotIn('id="sb-avisar"', HTML)
        self.assertIn("Marcar inicio", MESA)
        self.assertIn("Enviar a SponsorBlock", MESA)
        self.assertLess(MESA.index('id="sb-enviar"'), MESA.index('id="sb-ficha"'))

    def test_privacidad_sin_id_privado_ni_nombre_inventado(self):
        CSS = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
        for blob, nombre in ((HTML, "html"), (MESA, "mesa"), (JS, "js"), (CSS, "css"), (README, "readme")):
            self.assertNotIn("user_id", blob, nombre)
            self.assertNotIn("userID", blob, nombre)
            self.assertNotIn("SpanAir", blob, nombre)
            self.assertNotIn("SpanAIr", blob, nombre)


if __name__ == "__main__":
    unittest.main()
