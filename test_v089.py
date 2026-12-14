"""Pruebas de la 0.89: historial de reportes, tablón reorganizado y notas compactas."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import lazo  # noqa: E402
import pcapc  # noqa: E402
import reportar  # noqa: E402

ROOT = Path(__file__).resolve().parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
MESA = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")


def motor(ruta, posts=None, gets=None, n=0):
    posts = posts if posts is not None else []
    gets = gets if gets is not None else []

    def _post(url, payload, query):
        posts.append({"url": url, "payload": payload, "query": query})
        return [{"UUID": "tramo-1"}]

    def _get(url, query):
        gets.append({"url": url, "query": query})
        return {}

    r = reportar.Reportes(
        file=ruta,
        fetch=lambda _vid: [],
        post=_post,
        get=_get,
        foto=lambda: {"video": "BgrvzMcs3h4", "titulo": "Vídeo de prueba", "pos": 12.0, "duracion": 300.0},
        atras_fn=lambda s: {"ok": True, "pos": 7.0, "via": "smtc"},
    )
    if n:
        data = {"user_id": reportar.nuevo_user_id(), "n": n, "segundos": n * 30.0, "entradas": []}
        reportar._escribir(data, ruta)
    return r, posts, gets


def secreto(ruta: Path) -> str:
    return reportar._leer(ruta)["user_id"]


class HistorialPublico(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.ruta = Path(self.td.name) / "reportes.json"

    def tearDown(self):
        self.td.cleanup()

    def test_status_incluye_historial_sin_el_id(self):
        r, posts, _ = motor(self.ruta)
        st = r.enviar({"inicio": 10, "fin": 40, "categoria": "sponsor", "confirmar": True})
        uid = secreto(self.ruta)
        self.assertEqual(len(st["historial"]), 1)
        fila = st["historial"][0]
        self.assertEqual(fila["video"], "BgrvzMcs3h4")
        self.assertEqual(fila["titulo"], "Vídeo de prueba")
        self.assertEqual(fila["categoria"], "sponsor")
        self.assertEqual(fila["tipo"], "Patrocinios")
        self.assertEqual(fila["inicio"], 10.0)
        self.assertEqual(fila["fin"], 40.0)
        self.assertEqual(fila["seg"], 30.0)
        self.assertEqual(fila["rango"], "0:10–0:40")
        self.assertEqual(fila["duracion"], "0,5 min")
        blob = json.dumps(st)
        self.assertNotIn(uid, blob)
        self.assertNotIn("user_id", st)
        self.assertNotIn("user_id", fila)
        self.assertNotIn("userID", blob)
        res = r.resumen()
        self.assertEqual(len(res["historial"]), 1)
        self.assertNotIn(uid, json.dumps(res))

    def test_vacio_si_no_hay_reportes_y_cifras_de_la_ficha(self):
        r, _, gets = motor(self.ruta)
        st = r.status()
        self.assertEqual(st["historial"], [])
        self.assertEqual(st["n"], 0)
        uid = secreto(self.ruta)
        h = reportar.huella_publica(uid)

        def _get(url, query):
            gets.append({"url": url, "query": query})
            if "userInfo" in url:
                return {"userID": h, "minutesSaved": 12.5, "segmentCount": 3, "viewCount": 40}
            return {}

        r.get = _get
        st = r.ficha()
        self.assertEqual(st["ahorrado"], 12.5)
        self.assertTrue(st["ahorrado_texto"])
        self.assertEqual(st["tramos"], 3)
        self.assertEqual(st["vistas"], 40)
        blob = json.dumps(st)
        self.assertNotIn(uid, blob)
        self.assertNotIn("userID", blob)


class Tablon(unittest.TestCase):
    def test_sponsorblock_esta_a_la_derecha_no_en_config(self):
        cfg = MESA[MESA.index('id="config"'):MESA.index('id="historial"')]
        self.assertNotIn('id="sb-pastilla"', cfg)
        self.assertIn('id="patrocinios"', cfg)
        self.assertIn("Saltar patrocinios", cfg)
        self.assertIn('<div class="col-c">', MESA)
        self.assertLess(MESA.index('id="pasar"'), MESA.index('id="sb-pastilla"'))
        self.assertLess(MESA.index('id="clip-box"'), MESA.index('id="sb-pastilla"'))
        self.assertLess(MESA.index('id="sb-pastilla"'), MESA.index("</div>\n      </div>\n    </main>"))
        self.assertIn('id="sb-hist"', MESA)
        self.assertIn("Tus reportes", MESA)
        self.assertIn("Aún no has reportado ningún tramo.", MESA)
        self.assertIn("Has reportado: 0 min", MESA)
        self.assertIn("Ahorrados a otras personas", MESA)
        self.assertIn("Ver mi usuario", MESA)
        self.assertIn("Guardar nombre", MESA)
        self.assertIn("Atrás 5 s", MESA)
        self.assertIn("minmax(18rem, 0.9fr)", MESA)
        self.assertNotIn("grid-template-columns: 300px 280px minmax(0, 1fr) minmax(0, 1fr)", MESA)
        self.assertIn('id="yt-sb-hist"', HTML)
        self.assertIn("Tus reportes", HTML)

    def test_notas_son_un_recuadro_con_pie(self):
        self.assertIn("#clips li {", MESA)
        self.assertIn("flex-direction: column", MESA)
        self.assertIn("#clips li .pie", MESA)
        self.assertIn("overflow-wrap: break-word", MESA)
        self.assertIn("pie.append(copy, when, del)", MESA)
        self.assertIn("button.textContent = item.text;", MESA)
        self.assertNotIn("item.text.slice(0, 180)", MESA)
        # El texto no se parte en cualquier carácter por el recuadro heredado.
        self.assertIn("#clips { display: grid;", MESA)

    def test_version_y_apk_y_privacidad(self):
        self.assertEqual(lazo.VERSION, "0.100")
        self.assertEqual(pcapc.VERSION, "0.100")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.100")
        self.assertEqual(reportar.AGENTE, "LaZoo/0.100")
        self.assertIn("Novedad 0.89", README)
        self.assertTrue(README.startswith("# LaZoo 0.100"))
        self.assertIn('const PAGE_VERSION = "0.100"', JS)
        self.assertIn('<p class="ver">0.100', MESA)
        mani = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', mani)
        self.assertIn('android:versionCode="67"', mani)
        for blob in (HTML, MESA, JS, CSS, README):
            self.assertNotIn("user_id", blob)
            self.assertNotIn("userID", blob)


class LayoutEnChrome(unittest.TestCase):
    def test_no_se_pisan_y_las_notas_van_anchas(self):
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
          const ul = document.querySelector('#clips');
          if (ul) {
            ul.innerHTML = '';
            const li = document.createElement('li');
            const body = document.createElement('button');
            body.type = 'button';
            body.className = 'body';
            body.textContent = 'https://www.youtube.com/watch?v=BgrvzMcs3h4&t=123s mas texto de la nota para ver el ancho';
            const pie = document.createElement('div');
            pie.className = 'pie';
            const copy = document.createElement('button'); copy.type='button'; copy.className='copy'; copy.textContent='Copiar';
            const when = document.createElement('small'); when.textContent='23:19';
            const del = document.createElement('button'); del.type='button'; del.className='icon'; del.textContent='x';
            pie.append(copy, when, del);
            li.append(body, pie);
            ul.append(li);
          }
        }"""
        medidas = """() => {
          const rec = (el) => {
            if (!el) return null;
            const r = el.getBoundingClientRect();
            return {x:r.x, y:r.y, w:r.width, h:r.height, bottom:r.bottom, right:r.right};
          };
          const inter = (a,b) => {
            if (!a||!b) return 0;
            const x1=Math.max(a.x,b.x), y1=Math.max(a.y,b.y);
            const x2=Math.min(a.x+a.w,b.x+b.w), y2=Math.min(a.y+a.h,b.y+b.h);
            return Math.max(0,x2-x1)*Math.max(0,y2-y1);
          };
          const cfg = rec(document.querySelector('#config'));
          const sb = rec(document.querySelector('#sb-pastilla'));
          const pasar = rec(document.querySelector('#pasar'));
          const body = rec(document.querySelector('#clips li .body'));
          const li = rec(document.querySelector('#clips li'));
          const pie = rec(document.querySelector('#clips li .pie'));
          const wrap = body ? getComputedStyle(document.querySelector('#clips li .body')).overflowWrap : '';
          return {
            ov: { sb_cfg: inter(sb, cfg), sb_pasar: inter(sb, pasar) },
            sbBajoPasar: !!(sb && pasar && sb.y >= pasar.bottom - 2),
            bodyW: body && body.w, liW: li && li.w, bodyH: body && body.h,
            pieH: pie && pie.h, wrap,
            sbEnConfig: !!document.querySelector('#config #sb-pastilla'),
          };
        }"""
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=chrome, args=["--no-sandbox", "--disable-gpu"])
            try:
                for w in (1366, 1920):
                    page = b.new_page(viewport={"width": w, "height": 1100})
                    page.goto((ROOT / "static" / "mesa.html").as_uri(), wait_until="domcontentloaded")
                    page.evaluate(fill)
                    m = page.evaluate(medidas)
                    page.close()
                    self.assertFalse(m["sbEnConfig"], f"a {w}px SponsorBlock sigue en Configuración")
                    self.assertLess(m["ov"]["sb_cfg"], 1, f"a {w}px se pisan SB y Configuración: {m['ov']}")
                    self.assertLess(m["ov"]["sb_pasar"], 1, f"a {w}px se pisan SB y Portapapeles: {m['ov']}")
                    self.assertTrue(m["sbBajoPasar"], f"a {w}px SponsorBlock no queda debajo de las notas: {m}")
                    self.assertGreater(m["bodyW"], 200, f"a {w}px el texto de la nota es estrecho: {m['bodyW']}")
                    self.assertGreater(m["bodyW"] / m["liW"], 0.85, f"a {w}px el texto no usa el ancho del recuadro: {m}")
                    self.assertLess(m["bodyH"], 120, f"a {w}px la nota se alarga demasiado: {m['bodyH']}")
                    self.assertEqual(m["wrap"], "break-word")
            finally:
                b.close()


if __name__ == "__main__":
    unittest.main()
