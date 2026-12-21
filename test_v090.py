"""Pruebas de la 0.90: barra de marcado y cifras de ahorro visibles."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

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


class CifrasDeAhorro(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.ruta = Path(self.td.name) / "reportes.json"

    def tearDown(self):
        self.td.cleanup()

    def test_userinfo_usa_la_huella_y_el_sondeo_no_pierde_las_cifras(self):
        r, _, gets = motor(self.ruta)
        r.status()
        uid = secreto(self.ruta)
        h = reportar.huella_publica(uid)

        def _get(url, query):
            gets.append({"url": url, "query": query})
            if "userInfo" in url:
                self.assertEqual(query.get("publicUserID"), h)
                self.assertNotIn("userID", query or {})
                self.assertNotIn(uid, json.dumps(query))
                return {"userID": h, "minutesSaved": 12.5, "segmentCount": 3, "viewCount": 40}
            if "getUsername" in url:
                self.assertEqual(query.get("userID"), uid)
                return {"userName": "SpanAir"}
            return {}

        r.get = _get
        st = r.ficha()
        self.assertEqual(st["ahorrado"], 12.5)
        self.assertTrue(st["ahorrado_texto"])
        self.assertEqual(st["vistas"], 40)
        self.assertEqual(st["nombre"], "SpanAir")
        blob = json.dumps(st)
        self.assertNotIn(uid, blob)
        self.assertNotIn("user_id", st)
        self.assertNotIn("userID", blob)

        # Lo que rompía 0.89: el GET /api/reportar (status) volvía a ocultar las cifras.
        st2 = r.status()
        self.assertEqual(st2["ahorrado"], 12.5)
        self.assertEqual(st2["ahorrado_texto"], st["ahorrado_texto"])
        self.assertEqual(st2["vistas"], 40)
        res = r.resumen()
        self.assertEqual(res["ahorrado"], 12.5)
        self.assertEqual(res["vistas"], 40)
        self.assertNotIn(uid, json.dumps(st2) + json.dumps(res))

    def test_si_la_api_falla_no_inventa_numeros(self):
        r, _, gets = motor(self.ruta)

        def _get(url, query):
            gets.append({"url": url, "query": query})
            if "userInfo" in url:
                raise ValueError("SponsorBlock no responde")
            return {}

        r.get = _get
        st = r.ficha()
        self.assertNotIn("ahorrado", st)
        self.assertNotIn("ahorrado_texto", st)
        self.assertNotIn("vistas", st)
        self.assertNotIn(secreto(self.ruta), json.dumps(st))


class BarraDeMarcado(unittest.TestCase):
    def test_va_junto_a_inicio_y_fin_con_etiqueta(self):
        self.assertIn('id="sb-linea-caja"', MESA)
        self.assertIn("En este vídeo", MESA)
        self.assertIn("function pintarLinea", MESA)
        self.assertIn("registrando", MESA)
        self.assertIn("enviando el tramo", MESA.lower())
        self.assertIn("sb-tramo", MESA)
        self.assertIn("sb-marca-ini", MESA)
        self.assertIn("sb-marca-fin", MESA)
        self.assertLess(MESA.index('id="sb-rango"'), MESA.index('id="sb-linea-caja"'))
        self.assertLess(MESA.index('id="sb-linea-caja"'), MESA.index('id="sb-enviar"'))
        self.assertLess(MESA.index('id="sb-enviar"'), MESA.index('id="sb-ficha"'))
        # La barra ya no se queda entre Enviar y el usuario.
        entre = MESA[MESA.index('id="sb-enviar"'):MESA.index('id="sb-ficha"')]
        self.assertNotIn('id="sb-linea"', entre)
        self.assertIn("pintarLinea(sb.st)", MESA)
        self.assertIn("sb.enviando = true", MESA)
        # El móvil no tenía esta barra: no se inventa.
        self.assertNotIn("yt-sb-linea", HTML + JS + CSS)

    def test_version_apk_y_privacidad(self):
        self.assertEqual(lazo.VERSION, "0.106")
        self.assertEqual(pcapc.VERSION, "0.106")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.106")
        self.assertEqual(reportar.AGENTE, "LaZoo/0.106")
        self.assertIn("Novedad 0.90", README)
        self.assertTrue(README.startswith("# LaZoo 0.106"))
        self.assertIn('const PAGE_VERSION = "0.106"', JS)
        self.assertIn('<p class="ver">0.106', MESA)
        mani = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', mani)
        self.assertIn('android:versionCode="67"', mani)
        for blob in (HTML, MESA, JS, CSS, README):
            self.assertNotIn("user_id", blob)
            self.assertNotIn("userID", blob)


class LayoutEnChrome(unittest.TestCase):
    def test_barra_guia_y_no_se_pisan(self):
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("google-chrome-stable")
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("sin playwright")
        if not chrome:
            self.skipTest("sin Chrome")

        preparar = """() => {
          const c = document.querySelector('#conexion');
          if (c) c.hidden = false;
          const mapa = document.querySelector('#pc-mapa');
          if (mapa) mapa.hidden = false;
          sb.st = {
            video: 'BgrvzMcs3h4', titulo: 'Vídeo de prueba', pos: 40, duracion: 300,
            hay_marcas: true,
            marcas: [{ inicio: 80, nombre: 'Patrocinios', popular: true }],
          };
          sb.inicio = 10;
          sb.fin = null;
          sb.enviando = false;
          pintarLinea(sb.st);
          return {
            hidden: document.querySelector('#sb-linea-caja').hidden,
            cls: document.querySelector('#sb-linea').className,
            estado: document.querySelector('#sb-linea-estado').textContent,
            ticks: document.querySelectorAll('#sb-linea i').length,
            tramo: !!document.querySelector('#sb-linea .sb-tramo'),
            ini: !!document.querySelector('#sb-linea .sb-marca-ini'),
            fin: !!document.querySelector('#sb-linea .sb-marca-fin'),
          };
        }"""
        fin_y_envio = """() => {
          sb.fin = 40;
          sb.enviando = false;
          pintarLinea(sb.st);
          const marcado = {
            cls: document.querySelector('#sb-linea').className,
            estado: document.querySelector('#sb-linea-estado').textContent,
            fin: !!document.querySelector('#sb-linea .sb-marca-fin'),
            ticks: document.querySelectorAll('#sb-linea i').length,
            w: document.querySelector('#sb-linea .sb-tramo').getBoundingClientRect().width,
            track: document.querySelector('#sb-linea').getBoundingClientRect().width,
          };
          sb.enviando = true;
          pintarLinea(sb.st);
          const enviando = {
            cls: document.querySelector('#sb-linea').className,
            estado: document.querySelector('#sb-linea-estado').textContent,
          };
          return { marcado, enviando };
        }"""
        medidas = """() => {
          const rec = (el) => {
            if (!el || el.hidden) return null;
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
          const sbx = rec(document.querySelector('#sb-pastilla'));
          const pasar = rec(document.querySelector('#pasar'));
          const caja = rec(document.querySelector('#sb-linea-caja'));
          const rango = rec(document.querySelector('#sb-rango'));
          const enviar = rec(document.querySelector('#sb-enviar'));
          const ficha = rec(document.querySelector('#sb-ficha'));
          return {
            ov: { sb_cfg: inter(sbx, cfg), sb_pasar: inter(sbx, pasar), caja_ficha: inter(caja, ficha) },
            cajaEntre: !!(caja && rango && enviar && caja.y >= rango.bottom - 2 && caja.bottom <= enviar.y + 2),
            cajaW: caja && caja.w,
          };
        }"""
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=chrome, args=["--no-sandbox", "--disable-gpu"])
            try:
                for w in (1366, 1920):
                    page = b.new_page(viewport={"width": w, "height": 1100})
                    page.goto((ROOT / "static" / "mesa.html").as_uri(), wait_until="domcontentloaded")
                    ini = page.evaluate(preparar)
                    self.assertFalse(ini["hidden"], f"a {w}px la barra sigue oculta al marcar inicio: {ini}")
                    self.assertIn("registrando", ini["cls"])
                    self.assertIn("Registrando desde", ini["estado"])
                    self.assertEqual(ini["ticks"], 1)
                    self.assertTrue(ini["tramo"])
                    self.assertTrue(ini["ini"])
                    self.assertFalse(ini["fin"])
                    paso = page.evaluate(fin_y_envio)
                    self.assertIn("marcado", paso["marcado"]["cls"])
                    self.assertNotIn("registrando", paso["marcado"]["cls"])
                    self.assertIn("Tramo de", paso["marcado"]["estado"])
                    self.assertTrue(paso["marcado"]["fin"])
                    self.assertEqual(paso["marcado"]["ticks"], 1)
                    self.assertGreater(paso["marcado"]["w"] / paso["marcado"]["track"], 0.05)
                    self.assertIn("enviando", paso["enviando"]["cls"])
                    self.assertIn("Enviando", paso["enviando"]["estado"])
                    m = page.evaluate(medidas)
                    page.close()
                    self.assertLess(m["ov"]["sb_cfg"], 1, f"a {w}px se pisan SB y Configuración: {m['ov']}")
                    self.assertLess(m["ov"]["sb_pasar"], 1, f"a {w}px se pisan SB y Portapapeles: {m['ov']}")
                    self.assertLess(m["ov"]["caja_ficha"], 1, f"a {w}px se pisan la barra y el usuario: {m['ov']}")
                    self.assertTrue(m["cajaEntre"], f"a {w}px la barra no queda entre las marcas y Enviar: {m}")
                    self.assertGreater(m["cajaW"], 200, f"a {w}px la barra es estrecha: {m['cajaW']}")
            finally:
                b.close()


if __name__ == "__main__":
    unittest.main()
