"""Pruebas de la 0.81: reportar tramos a SponsorBlock (la red va simulada)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import lazo  # noqa: E402
import pcapc  # noqa: E402
import patrocinios as P  # noqa: E402
import reportar  # noqa: E402

ROOT = Path(__file__).resolve().parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
MESA = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
CI = (ROOT / "ci" / "construir.yml").read_text(encoding="utf-8")

VIDEO = "abcdefghijk"


def tramos_ejemplo():
    return [
        {"inicio": 10.0, "fin": 25.0, "categoria": "sponsor", "uuid": "aaa", "votos": 12},
        {"inicio": 80.0, "fin": 95.0, "categoria": "selfpromo", "uuid": "bbb", "votos": 3},
        {"inicio": 200.0, "fin": 210.0, "categoria": "intro", "uuid": "ccc", "votos": 0},
    ]


class Reloj:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def avanza(self, s: float) -> None:
        self.t += s


def motor(tramos=None, foto=None, posts=None, ruta=None, reloj=None, atras=None):
    posts = posts if posts is not None else []
    foto = foto if foto is not None else {
        "video": VIDEO, "titulo": "Vídeo de prueba", "pos": 12.0, "duracion": 300.0,
    }
    def _post(url, payload, query):
        posts.append({"url": url, "payload": payload, "query": query})
        return [{"UUID": "nuevo-uuid"}]
    r = reportar.Reportes(
        file=ruta,
        fetch=lambda _vid: list(tramos if tramos is not None else []),
        post=_post,
        foto=lambda: dict(foto),
        atras_fn=atras or (lambda s: {"ok": True, "pos": max(0.0, float(foto.get("pos") or 0) - s), "via": "smtc"}),
        clock=(reloj or Reloj()),
    )
    return r, posts, foto


class Ayudas(unittest.TestCase):
    def test_user_id_tiene_32_o_mas(self):
        uid = reportar.nuevo_user_id()
        self.assertGreaterEqual(len(uid), 32)
        self.assertTrue(uid.isalnum())
        self.assertEqual(len({reportar.nuevo_user_id() for _ in range(8)}), 8)

    def test_fmt_minutos(self):
        self.assertEqual(reportar.fmt_minutos(0), "0 min")
        self.assertEqual(reportar.fmt_minutos(30), "0,5 min")
        self.assertEqual(reportar.fmt_minutos(180), "3,0 min")
        self.assertEqual(reportar.fmt_minutos(12 * 60), "12 min")

    def test_marcas_vacias_si_no_hay_tramos(self):
        self.assertEqual(reportar.marcas_populares([]), [])
        self.assertEqual(reportar.marcas_populares(None), [])

    def test_marcas_orden_por_votos_y_bandera_popular(self):
        m = reportar.marcas_populares(tramos_ejemplo(), duracion=300)
        self.assertEqual([x["uuid"] for x in m], ["aaa", "bbb", "ccc"])
        self.assertTrue(m[0]["popular"])
        self.assertTrue(m[1]["popular"])
        self.assertFalse(m[2]["popular"])  # 0 votos
        self.assertEqual(m[0]["nombre"], "Patrocinios")

    def test_cerca_de_y_categoria(self):
        t = tramos_ejemplo()
        c = reportar.cerca_de(t, 11.0)
        self.assertEqual(c["uuid"], "aaa")
        self.assertIsNone(reportar.cerca_de(t, 50.0))
        self.assertEqual(reportar.cerca_de(t, 11.0, "selfpromo"), None)
        self.assertEqual(reportar.categoria_sugerida([], None), "sponsor")
        self.assertEqual(reportar.categoria_sugerida(t, 11.0), "sponsor")
        self.assertEqual(reportar.categoria_sugerida(t, None), "sponsor")

    def test_validar_exige_confirmar_y_tramo_corto(self):
        with self.assertRaises(ValueError):
            reportar.validar_envio(1, 10, "sponsor", False)
        with self.assertRaises(ValueError):
            reportar.validar_envio(1, 1.2, "sponsor", True)
        a, b, c = reportar.validar_envio(10, 20, "intro", True, duracion=100)
        self.assertEqual((a, b, c), (10.0, 20.0, "intro"))


class Registro(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.ruta = Path(self.td.name) / "reportes.json"

    def tearDown(self):
        self.td.cleanup()

    def test_status_nunca_lleva_user_id(self):
        r, _, _ = motor(tramos=[], ruta=self.ruta)
        st = r.status()
        blob = json.dumps(st)
        self.assertNotIn("user_id", st)
        self.assertNotIn("userID", blob)
        self.assertNotIn("user_id", blob)
        pub = reportar.registro_publico(reportar._leer(self.ruta))
        self.assertNotIn("user_id", pub)
        self.assertEqual(pub["minutos_texto"], "0 min")
        uid, data = reportar.asegurar_user_id(ruta=self.ruta)
        self.assertGreaterEqual(len(uid), 32)
        self.assertEqual(data["user_id"], uid)
        # Aunque el archivo lo tenga, status y resumen no lo enseñan.
        st = r.status()
        res = r.resumen()
        self.assertNotIn("user_id", st)
        self.assertNotIn("user_id", res)
        self.assertNotIn(uid, json.dumps(st) + json.dumps(res))

    def test_enviar_sin_confirmar_no_habla_con_la_red(self):
        r, posts, _ = motor(tramos=[], ruta=self.ruta)
        with self.assertRaises(ValueError) as ctx:
            r.enviar({"inicio": 10, "fin": 20, "categoria": "sponsor", "confirmar": False})
        self.assertFalse(posts)
        self.assertIn("confirmar", str(ctx.exception).lower())

    def test_cerca_no_envia_si_no_se_fuerza(self):
        r, posts, _ = motor(tramos=tramos_ejemplo(), ruta=self.ruta)
        st = r.enviar({"inicio": 11, "fin": 24, "categoria": "sponsor", "confirmar": True})
        self.assertFalse(posts)
        self.assertFalse(st.get("enviado"))
        self.assertEqual(st["cerca"]["uuid"], "aaa")
        self.assertIn("Ya hay un reporte", st["aviso"])

    def test_enviar_suma_minutos_y_no_filtra_el_id(self):
        r, posts, _ = motor(tramos=[], ruta=self.ruta)
        st = r.enviar({"inicio": 10, "fin": 40, "categoria": "sponsor", "confirmar": True})
        self.assertTrue(st["enviado"])
        self.assertEqual(len(posts), 1)
        self.assertIn("/api/skipSegments", posts[0]["url"])
        self.assertEqual(posts[0]["payload"]["userAgent"], reportar.AGENTE)
        self.assertEqual(reportar.AGENTE, "LaZoo/0.101")
        self.assertNotIn("AUTO", reportar.AGENTE)
        self.assertNotIn("AUTO", posts[0]["payload"]["userAgent"])
        self.assertEqual(posts[0]["payload"]["segments"][0]["category"], "sponsor")
        self.assertEqual(st["n"], 1)
        self.assertEqual(st["segundos"], 30.0)
        self.assertEqual(st["minutos_texto"], "0,5 min")
        uid = reportar._leer(self.ruta)["user_id"]
        self.assertEqual(posts[0]["payload"]["userID"], uid)
        self.assertNotIn(uid, json.dumps({k: v for k, v in st.items()}))
        self.assertNotIn("user_id", st)

    def test_votar_exige_confirmar(self):
        r, posts, _ = motor(ruta=self.ruta)
        with self.assertRaises(ValueError):
            r.votar({"uuid": "aaa", "tipo": 1})
        self.assertFalse(posts)
        st = r.votar({"uuid": "aaa", "tipo": 1, "confirmar": True})
        self.assertTrue(st["votado"])
        self.assertEqual(posts[0]["url"], reportar.API_VOTAR)
        self.assertEqual(posts[0]["query"]["type"], "1")
        uid = reportar._leer(self.ruta)["user_id"]
        self.assertEqual(posts[0]["query"]["userID"], uid)
        self.assertNotIn(uid, json.dumps(st))

    def test_atras_no_usa_seek_con_foco(self):
        visto = []
        r, _, _ = motor(ruta=self.ruta, atras=lambda s: visto.append(s) or {"ok": True, "pos": 7, "via": "smtc"})
        st = r.atras(5)
        self.assertEqual(visto, [5.0])
        self.assertEqual(st["via"], "smtc")
        src = (ROOT / "reportar.py").read_text(encoding="utf-8")
        self.assertNotIn('youtube("seek")', src)
        self.assertNotIn('youtube("back")', src)
        self.assertIn("smtc", src)

    def test_status_vacio_sin_linea_de_marcas(self):
        r, _, _ = motor(tramos=[], ruta=self.ruta)
        st = r.status()
        self.assertFalse(st["hay_marcas"])
        self.assertEqual(st["marcas"], [])
        self.assertIsNone(st["cerca"])
        self.assertEqual(st["categoria"], "sponsor")
        self.assertEqual([c["id"] for c in st["categorias"]], list(P.CATEGORIAS))
        self.assertEqual(st["categorias"][0]["nombre"], "Patrocinios")


class Tramos(unittest.TestCase):
    def test_tramos_guardan_uuid_y_votos(self):
        raw = [{
            "videoID": VIDEO,
            "segments": [{
                "segment": [5, 15],
                "category": "sponsor",
                "actionType": "skip",
                "UUID": "u-1",
                "votes": 9,
                "videoDuration": 200,
            }],
        }]
        out = P.tramos(raw, VIDEO)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["uuid"], "u-1")
        self.assertEqual(out[0]["votos"], 9)
        self.assertEqual(out[0]["inicio"], 5.0)
        self.assertEqual(out[0]["categoria"], "sponsor")


class Interfaz(unittest.TestCase):
    def test_version_y_apk_igual(self):
        self.assertEqual(lazo.VERSION, "0.101")
        self.assertEqual(pcapc.VERSION, "0.101")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.101")
        self.assertIn("Novedad 0.81", (ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertIn("vídeos en español", (ROOT / "README.md").read_text(encoding="utf-8"))
        self.assertIn("0.101", HTML)
        self.assertIn('const PAGE_VERSION = "0.101"', JS)
        self.assertIn('<p class="ver">0.101', MESA)
        mani = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', mani)
        self.assertIn('android:versionCode="67"', mani)
        self.assertIn("reportar.py", CI)

    def test_pastilla_y_movil_ponen_reportar_primero(self):
        self.assertIn('id="sb-pastilla"', MESA)
        self.assertIn("Has reportado:", MESA)
        self.assertIn("Este vídeo aún no tiene reportes (pasa a menudo en vídeos en español).", MESA)
        self.assertIn("Atrás 5 s", MESA)
        self.assertIn("Marcar inicio", MESA)
        self.assertIn("Marcar fin", MESA)
        self.assertIn("Enviar a SponsorBlock", MESA)
        # La barra de este vídeo nace oculta y va junto a las marcas, no entre Enviar y el usuario.
        self.assertIn('id="sb-linea-caja" hidden', MESA)
        self.assertIn('id="sb-linea"', MESA)
        self.assertIn("En este vídeo", MESA)
        self.assertLess(MESA.index('id="sb-rango"'), MESA.index('id="sb-linea-caja"'))
        self.assertLess(MESA.index('id="sb-linea-caja"'), MESA.index('id="sb-enviar"'))
        self.assertLess(MESA.index('id="sb-enviar"'), MESA.index('id="sb-ficha"'))
        self.assertIn('id="yt-sb-abrir"', HTML)
        self.assertIn(">Reportar</button>", HTML)
        self.assertIn("Has reportado: 0 min", HTML)
        self.assertIn("Este vídeo aún no tiene reportes (pasa a menudo en vídeos en español).", HTML)
        self.assertIn('id="yt-sb-flujo" hidden', HTML)
        self.assertIn('id="yt-sb-ticks"', HTML)
        self.assertIn("Atrás 5 s", HTML)
        self.assertIn("¿Estaba bien", JS)
        self.assertIn("confirmar: true", JS)
        self.assertIn("confirmar: true", MESA)

    def test_nombres_en_espanol_y_aviso_de_internet(self):
        for nombre in P.NOMBRES.values():
            self.assertTrue(any(c.isalpha() and ord(c) > 127 or c.isalpha() or " " in nombre for c in nombre))
        self.assertEqual(P.NOMBRES["sponsor"], "Patrocinios")
        self.assertEqual(P.NOMBRES["selfpromo"], "Autobombo / promo del canal")
        self.assertIn("Reportar un tramo a SponsorBlock", HTML)
        self.assertIn('id="about-internet"', HTML)
        # El identificador no se documenta ni se pinta en la interfaz.
        for blob in (HTML, MESA, JS, CSS, (ROOT / "README.md").read_text(encoding="utf-8")):
            self.assertNotIn("user_id", blob)
            self.assertNotIn("userID", blob)

    def test_api_en_el_servidor(self):
        src = (ROOT / "lazo.py").read_text(encoding="utf-8")
        self.assertIn('path == "/api/reportar"', src)
        self.assertIn("reportar.hacer", src)
        self.assertIn('"reportar": reportar.resumen()', src)


if __name__ == "__main__":
    unittest.main()
