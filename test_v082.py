"""Pruebas de la 0.82: el Panel no se solapa y «Sin móvil» no parece que esté caído."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import lazo  # noqa: E402
import pcapc  # noqa: E402

ROOT = Path(__file__).resolve().parent
MESA = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")


class Entrega(unittest.TestCase):
    def test_version_y_apk_igual(self):
        self.assertEqual(lazo.VERSION, "0.103")
        self.assertEqual(pcapc.VERSION, "0.103")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.103")
        self.assertIn("Novedad 0.82", (ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertIn("0.103", HTML)
        self.assertIn('const PAGE_VERSION = "0.103"', JS)
        self.assertIn('<p class="ver">0.103', MESA)
        mani = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', mani)
        self.assertIn('android:versionCode="67"', mani)

    def test_css_columnas_fluidas_y_categorias_sin_margen_que_desborde(self):
        self.assertNotIn(
            "grid-template-columns: 300px 280px minmax(0, 1fr) minmax(0, 1fr)",
            MESA,
        )
        self.assertIn("minmax(18rem, 0.9fr)", MESA)
        self.assertIn("max-width: 1100px", MESA)
        # El margen izquierdo de 18px era lo que ensanchaba Configuración 18 px.
        self.assertNotIn("minmax(230px, 1fr)); gap: 0 8px; margin: 0 0 6px 18px", MESA)
        self.assertIn("minmax(min(100%, 200px), 1fr)", MESA)

    def test_encabezado_sin_movil_no_parece_caido(self):
        self.assertIn(">Sin móvil</p>", MESA)
        self.assertIn(': "Sin móvil"', MESA)
        # El Panel no dice «Sin conexión» (en mayúsculas parecía que estaba caído).
        self.assertNotIn("Sin conexión", MESA)
        self.assertNotIn("text-transform: uppercase", MESA.split("#link-label", 1)[1][:200])


class Solape(unittest.TestCase):
    def test_tarjetas_no_se_pisan(self):
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("google-chrome-stable")
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("sin playwright")
        if not chrome:
            self.skipTest("sin Chrome")

        fill = """() => {
          const c = document.querySelector('#conexion');
          if (c) c.hidden = false;
          const mapa = document.querySelector('#pc-mapa');
          if (mapa) mapa.hidden = false;
          const tipos = document.querySelector('#sb-tipos');
          if (tipos && !tipos.children.length) {
            for (const n of ['Patrocinios','Autobombo / promo del canal','Recordatorios de suscribirse y like','Intros']) {
              const b = document.createElement('button'); b.type = 'button'; b.className = 'chip'; b.textContent = n; tipos.appendChild(b);
            }
          }
        }"""
        medidas = """() => {
          const rec = (el) => {
            if (!el) return null;
            const r = el.getBoundingClientRect();
            return {x:r.x, y:r.y, w:r.width, h:r.height, sw:el.scrollWidth, cw:el.clientWidth};
          };
          const inter = (a,b) => {
            if (!a||!b) return 0;
            const x1=Math.max(a.x,b.x), y1=Math.max(a.y,b.y);
            const x2=Math.min(a.x+a.w,b.x+b.w), y2=Math.min(a.y+a.h,b.y+b.h);
            return Math.max(0,x2-x1)*Math.max(0,y2-y1);
          };
          const conn = rec(document.querySelector('#conexion'));
          const est = rec(document.querySelector('.side > section.box'));
          const cfg = rec(document.querySelector('#config'));
          const disp = rec(document.querySelector('#dispositivos'));
          const cola = rec(document.querySelector('.col-a'));
          const side = rec(document.querySelector('.side'));
          const sb = rec(document.querySelector('#sb-pastilla'));
          const pasar = rec(document.querySelector('#pasar'));
          const h2 = document.querySelector('#conexion h2');
          const hr = h2.getBoundingClientRect();
          return {
            ov: {
              est_conn: inter(conn, est),
              disp_cfg: inter(disp, cfg),
              side_cola: inter(side, cola),
              sb_cfg: inter(sb, cfg),
              sb_pasar: inter(sb, pasar),
            },
            title: h2.textContent.trim(),
            titleRight: hr.right,
            estadoLeft: est.x,
            estadoTop: est.y,
            connBottom: conn.y + conn.h,
            overflowCfg: cfg.sw - cfg.cw,
            overflowConn: conn.sw - conn.cw,
            label: document.querySelector('#link-label').textContent.trim(),
          };
        }"""
        anchos = [900, 1100, 1280, 1366, 1440, 1600, 1920]
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=chrome, args=["--no-sandbox", "--disable-gpu"])
            try:
                for w in anchos:
                    page = b.new_page(viewport={"width": w, "height": 900})
                    page.goto((ROOT / "static" / "mesa.html").as_uri(), wait_until="domcontentloaded")
                    page.evaluate(fill)
                    m = page.evaluate(medidas)
                    page.close()
                    for nombre, val in m["ov"].items():
                        self.assertLess(val, 1, f"a {w}px se pisan {nombre}: {val}")
                    self.assertEqual(m["title"], "Conectar")
                    # Si Estado está al lado (misma franja vertical), el título no puede meterse debajo.
                    if m["estadoTop"] < m["connBottom"] - 8:
                        self.assertLessEqual(m["titleRight"], m["estadoLeft"] + 0.5,
                                             f"a {w}px el título Conectar queda bajo Estado")
                    self.assertLessEqual(m["overflowCfg"], 2, f"a {w}px Configuración desborda {m['overflowCfg']}")
                    self.assertLessEqual(m["overflowConn"], 2, f"a {w}px Conectar desborda {m['overflowConn']}")
                    self.assertEqual(m["label"], "Sin móvil")
            finally:
                b.close()


if __name__ == "__main__":
    unittest.main()
