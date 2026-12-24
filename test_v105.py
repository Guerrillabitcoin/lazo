"""Pruebas de la 0.105: la pastilla de Milkilla v2 (eventos, nota para Claude y reporte de sesión).

Lo que hace la pastilla se prueba en `test_milkilla.py` (Milkilla falsa y la página real en Chrome).
Aquí: versión, notas, que la App no cambia y que no hay ninguna conexión nueva a internet.
"""

from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path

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
README = (ROOT / "README.md").read_text(encoding="utf-8")
AGENTS = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
MILKILLA = (ROOT / "milkilla.py").read_text(encoding="utf-8")


class Version(unittest.TestCase):
    def test_version(self):
        self.assertEqual(lazo.VERSION, "0.114")
        self.assertEqual(pcapc.VERSION, "0.114")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.114")
        self.assertEqual(reportar.AGENTE, "LaZoo/0.114")
        self.assertEqual(avisar.AGENTE, "LaZoo/0.114")
        self.assertTrue(README.startswith("# LaZoo 0.114"))
        self.assertIn('const PAGE_VERSION = "0.114"', JS)
        self.assertIn('<p class="ver">0.114', MESA)
        self.assertIn("<title>LaZoo 0.114</title>", HTML)

    def test_notas(self):
        self.assertIn("Novedad 0.105", README)
        self.assertIn("nota para Claude", README)
        self.assertTrue(("- 0." + "105 (rama `claude/milkilla-v2`") in AGENTS)
        for foto in ("1-en-directo", "2-juzgar-un-evento", "3-nota-para-claude", "4-reporte-de-sesion"):
            self.assertTrue((ROOT / "docs" / "milkilla" / f"{foto}.png").exists())

    def test_la_app_no_cambia(self):
        man = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', man)
        self.assertIn('android:versionCode="67"', man)


class NadaSaleDelPC(unittest.TestCase):
    def test_milkilla_solo_habla_con_este_pc(self):
        urls = re.findall(r"https?://[^\s\"\']+", MILKILLA)
        self.assertEqual(urls, ["http://127.0.0.1:{PUERTO}{ruta}"])
        self.assertIn("urllib.request.ProxyHandler({})", MILKILLA)  # ni por el proxy del sistema
        self.assertEqual(milkilla.PUERTO, 8791)

    def test_sobre_internet_no_cambia(self):
        caja = HTML[HTML.index('id="about-internet"'):]
        caja = caja[:caja.index("</section>")]
        self.assertNotIn("ilkilla", caja)
        # La lista sigue siendo la de siempre: SponsorBlock, la búsqueda de YouTube y «Buscar actualización».
        self.assertEqual(len(re.findall(r"<li", caja)), 6)

    def test_el_movil_no_llama_a_milkilla(self):
        self.assertNotIn("8791", JS)
        self.assertNotIn("8791", HTML)


class Ruta(unittest.TestCase):
    def test_api_milkilla_va_sellada(self):
        py = (ROOT / "lazo.py").read_text(encoding="utf-8")
        self.assertIn('if path == "/api/milkilla":', py)
        self.assertIn("self._guard(_milkilla)", py)

    def test_la_app_sigue_sin_vibrar_ni_pantalla_encendida(self):
        # Si un día cambia la APK (App 5), esta prueba y las notas de la 0.104 se actualizan a la vez.
        man = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertNotIn("android.permission.VIBRATE", man)
        self.assertIn("FLAG_KEEP_SCREEN_ON", AGENTS)

    def test_rutas_de_preguntas(self):
        for trozo in ('_pedir("/respuesta"', '_pedir("/preguntas"', 'SIN_RUTA = "no está"', "CUERPO_MAX = 4096"):
            self.assertIn(trozo, MILKILLA)
        self.assertEqual(milkilla.TIPOS, ("drop", "efecto", "visuales", "cancion", "opcion", "deslizador"))
        self.assertEqual(milkilla.MODOS, ("si", "no", "silencio"))

    def test_reportes(self):
        for que in ("oscura", "luminosa", "auto"):
            self.assertIn(que, milkilla.REPORTES)
        self.assertIn("sobra_efecto", milkilla.REPORTES)

    def test_rutas_de_la_v2(self):
        for trozo in ('_pedir("/evento"', '_pedir("/nota"', '_pedir("/reporte-sesion"', '_pedir("/" + que)'):
            self.assertIn(trozo, MILKILLA)
        self.assertEqual(milkilla.SOBRE, ("momento", "evento", "cancion", "sesion"))
        self.assertEqual((milkilla.NOTA_EVENTO, milkilla.NOTA_CLAUDE, milkilla.NOTA_REPORTE, milkilla.UID_MAX, milkilla.ETIQUETA_EVENTO), (500, 1000, 2000, 40, 40))
        for tema in milkilla.TEMAS:
            self.assertEqual(HTML.count(f'data-tema="{tema}"'), 2)


if __name__ == "__main__":
    unittest.main()
