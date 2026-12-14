"""Pruebas de la 0.98: quitar un reporte tuyo de la base de SponsorBlock."""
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
import reportar  # noqa: E402

ROOT = Path(__file__).resolve().parent
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
MESA = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
README = (ROOT / "README.md").read_text(encoding="utf-8")
PY = (ROOT / "reportar.py").read_text(encoding="utf-8")

VIDEO = "abcdefghijk"
UUID = "aa" * 32


class Reloj:
    def __init__(self) -> None:
        self.t = 3000.0

    def __call__(self) -> float:
        return self.t

    def avanza(self, s: float) -> None:
        self.t += s


def motor(posts=None, gets=None, post_res=None, get_fn=None, ruta=None, reloj=None, foto=None):
    posts = posts if posts is not None else []
    gets = gets if gets is not None else []
    foto = foto if foto is not None else {
        "video": VIDEO, "titulo": "Vídeo de prueba", "pos": 12.0, "duracion": 300.0,
    }

    def _post(url, payload, query):
        posts.append({"url": url, "payload": payload, "query": query})
        if post_res is not None:
            return post_res
        if url.endswith("/api/voteOnSponsorTime"):
            return {}
        return [{"UUID": UUID}]

    def _get(url, query):
        gets.append({"url": url, "query": query})
        if get_fn is not None:
            return get_fn(url, query)
        return {}

    r = reportar.Reportes(
        file=ruta,
        fetch=lambda _vid: [],
        post=_post,
        get=_get,
        foto=lambda: dict(foto),
        clock=(reloj or Reloj()),
    )
    return r, posts, gets


def uid_de(ruta: Path) -> str:
    return reportar._leer(ruta)["user_id"]


def huella_de(ruta: Path) -> str:
    return reportar.huella_publica(uid_de(ruta))


class VersionYUI(unittest.TestCase):
    def test_version_apk_y_novedad(self):
        self.assertEqual(lazo.VERSION, "0.100")
        self.assertEqual(pcapc.VERSION, "0.100")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.100")
        self.assertEqual(reportar.AGENTE, "LaZoo/0.100")
        self.assertEqual(avisar.AGENTE, "LaZoo/0.100")
        self.assertTrue(README.startswith("# LaZoo 0.100"))
        self.assertIn("Novedad 0.99", README)
        self.assertIn("Novedad 0.98", README)
        self.assertIn("Novedad 0.96", README)
        self.assertIn('const PAGE_VERSION = "0.100"', JS)
        self.assertIn('<p class="ver">0.100', MESA)
        self.assertIn("<title>LaZoo 0.100</title>", HTML)
        mani = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', mani)
        self.assertIn('android:versionCode="67"', mani)

    def test_interfaz_boton_x_y_confirmacion(self):
        self.assertIn("sb-quitar", MESA)
        self.assertIn("sb-quitar", JS)
        self.assertIn("sb-quitar", CSS)
        self.assertIn("sbQuitar", MESA)
        self.assertIn("quitarReporte", JS)
        self.assertIn("¿Quitar este tramo de la base de SponsorBlock?", MESA)
        self.assertIn("¿Quitar este tramo de la base de SponsorBlock?", JS)
        self.assertIn("askConfirm", JS)
        # En el móvil no usamos confirm() del navegador (falla en algunos).
        trozo = JS[JS.index("async function quitarReporte"):JS.index("async function votar")]
        self.assertIn("askConfirm", trozo)
        self.assertNotIn("confirm(", trozo)
        self.assertIn('accion: "quitar"', MESA)
        self.assertIn('accion: "quitar"', JS)
        self.assertIn("puede_quitar", MESA)
        self.assertIn("puede_quitar", JS)
        self.assertIn("confirmar: true", MESA)
        for blob, nombre in ((HTML, "html"), (MESA, "mesa"), (JS, "js"), (CSS, "css"), (README, "readme")):
            self.assertNotIn("user_id", blob, nombre)
            self.assertNotIn("userID", blob, nombre)
        self.assertIn("def quitar", PY)
        self.assertIn("_voto_sponsor", PY)
        self.assertIn("ESTADO_QUITADO", PY)


class QuitarYPrivacidad(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.ruta = self.dir / "reportes.json"
        self.reloj = Reloj()

    def _enviar_mio(self, r):
        st = r.enviar({"inicio": 10, "fin": 25, "categoria": "sponsor", "confirmar": True})
        self.assertEqual(st["historial"][0]["uuid"], UUID)
        return st

    def test_quitar_ok_oculta_si_la_base_ya_no_lo_tiene(self):
        r, posts, gets = motor(ruta=self.ruta, reloj=self.reloj)
        self._enviar_mio(r)
        h = huella_de(self.ruta)
        llamadas = {"n": 0}

        def get_fn(url, query):
            self.assertIn("segmentInfo", url)
            llamadas["n"] += 1
            if llamadas["n"] == 1:
                return [{"UUID": UUID, "userID": h, "startTime": 10, "endTime": 25,
                         "category": "sponsor", "locked": 0}]
            return {}  # tras el voto, ya no está

        r.get = get_fn
        out = r.quitar({"uuid": UUID, "video": VIDEO, "inicio": 10, "fin": 25,
                        "categoria": "sponsor", "confirmar": True})
        self.assertTrue(out.get("quitado"))
        self.assertIn("Quitado", out["aviso"])
        self.assertEqual(out["historial"], [])  # oculto
        self.assertEqual(reportar._leer(self.ruta)["entradas"][0]["estado"], "quitado")
        votos = [p for p in posts if p["url"].endswith("/api/voteOnSponsorTime")]
        self.assertEqual(len(votos), 1)
        self.assertEqual(votos[0]["query"]["type"], "0")
        self.assertEqual(votos[0]["query"]["UUID"], UUID)
        self.assertEqual(votos[0]["query"]["userID"], uid_de(self.ruta))
        blob = json.dumps(out, ensure_ascii=False)
        self.assertNotIn(uid_de(self.ruta), blob)
        self.assertNotIn("user_id", out)
        self.assertNotIn("userID", blob)

    def test_quitar_sin_confirmar_rechaza(self):
        r, posts, _ = motor(ruta=self.ruta)
        self._enviar_mio(r)
        with self.assertRaises(ValueError) as ctx:
            r.quitar({"uuid": UUID, "confirmar": False})
        self.assertIn("confirmar", str(ctx.exception).lower())
        # Solo el envío inicial; ningún voto.
        self.assertEqual(len([p for p in posts if "voteOn" in p["url"]]), 0)

    def test_quitar_sin_confirmar_body_true_requerido_via_hacer(self):
        r, _, _ = motor(ruta=self.ruta)
        with mock.patch.object(reportar, "REPORTES", r):
            reportar.hacer({"accion": "enviar", "inicio": 10, "fin": 25,
                            "categoria": "sponsor", "confirmar": True})
            with self.assertRaises(ValueError):
                reportar.hacer({"accion": "quitar", "uuid": UUID})

    def test_no_quitar_enviado_sin_confirmar(self):
        r, posts, _ = motor(ruta=self.ruta, post_res={})
        st = r.enviar({"inicio": 40, "fin": 55, "categoria": "intro", "confirmar": True})
        self.assertEqual(st["historial"][0]["estado"], "sin_confirmar")
        self.assertFalse(st["historial"][0].get("puede_quitar"))
        with self.assertRaises(ValueError) as ctx:
            r.quitar({"video": VIDEO, "inicio": 40, "fin": 55, "categoria": "intro",
                      "confirmar": True})
        self.assertIn("sin confirmar", str(ctx.exception).lower())
        self.assertEqual(len([p for p in posts if "voteOn" in p["url"]]), 0)

    def test_no_quitar_tramo_ajeno(self):
        r, posts, _ = motor(ruta=self.ruta)
        self._enviar_mio(r)

        def get_fn(url, query):
            return [{"UUID": UUID, "userID": "ffff" * 16, "startTime": 10, "endTime": 25,
                     "category": "sponsor", "locked": 0}]

        r.get = get_fn
        with self.assertRaises(ValueError) as ctx:
            r.quitar({"uuid": UUID, "confirmar": True})
        self.assertIn("no es tuyo", str(ctx.exception).lower())
        self.assertEqual(len([p for p in posts if "voteOn" in p["url"]]), 0)
        # Sigue visible en la lista.
        self.assertEqual(len(r.status()["historial"]), 1)

    def test_comprobar_oculta_si_antes_en_base_y_ya_no(self):
        r, _, _ = motor(ruta=self.ruta, reloj=self.reloj)
        self._enviar_mio(r)
        h = huella_de(self.ruta)

        def get_ok(url, query):
            return [{"UUID": UUID, "userID": h, "startTime": 10, "endTime": 25, "category": "sponsor"}]

        r.get = get_ok
        out = r.comprobar({"uuid": UUID, "video": VIDEO})
        self.assertEqual(out["historial"][0]["estado"], "en_base")
        self.assertTrue(out["historial"][0]["puede_quitar"])

        def get_gone(url, query):
            return {}

        r.get = get_gone
        out2 = r.comprobar({"uuid": UUID, "video": VIDEO})
        self.assertTrue(out2.get("quitado"))
        self.assertEqual(out2["historial"], [])
        self.assertEqual(reportar._leer(self.ruta)["entradas"][0]["estado"], "quitado")

    def test_comprobar_red_no_filtra_lista(self):
        r, _, _ = motor(ruta=self.ruta)
        self._enviar_mio(r)

        def get_fn(url, query):
            raise ValueError("Sin red para hablar con SponsorBlock")

        r.get = get_fn
        out = r.comprobar({"uuid": UUID, "video": VIDEO})
        self.assertEqual(out["historial"][0]["estado"], "error")
        self.assertEqual(len(out["historial"]), 1)
        self.assertEqual(reportar._leer(self.ruta)["entradas"][0]["estado"], "error")

    def test_comprobar_enviado_aun_no_no_oculta(self):
        # Acaba de enviarse con UUID; la base aún no lo lista → «Aún no», no ocultar.
        r, _, _ = motor(ruta=self.ruta)
        self._enviar_mio(r)

        def get_fn(url, query):
            return {}

        r.get = get_fn
        out = r.comprobar({"uuid": UUID, "video": VIDEO})
        self.assertEqual(out["historial"][0]["estado"], "aun_no")
        self.assertEqual(len(out["historial"]), 1)

    def test_pedido_quitar_si_sigue_apareciendo(self):
        r, posts, _ = motor(ruta=self.ruta, reloj=self.reloj)
        self._enviar_mio(r)
        h = huella_de(self.ruta)

        def get_fn(url, query):
            return [{"UUID": UUID, "userID": h, "startTime": 10, "endTime": 25,
                     "category": "sponsor", "locked": 0}]

        r.get = get_fn
        out = r.quitar({"uuid": UUID, "confirmar": True})
        self.assertTrue(out.get("pedido_quitar"))
        self.assertIn("Aún aparece", out["aviso"])
        self.assertEqual(out["historial"][0]["estado"], "pedido_quitar")
        self.assertTrue(out["historial"][0]["puede_quitar"])
        self.assertEqual(len([p for p in posts if "voteOn" in p["url"]]), 1)

    def test_aviso_vip_bloqueado(self):
        r, posts, _ = motor(ruta=self.ruta)
        self._enviar_mio(r)
        h = huella_de(self.ruta)

        def get_fn(url, query):
            return [{"UUID": UUID, "userID": h, "startTime": 10, "endTime": 25,
                     "category": "sponsor", "locked": 1}]

        r.get = get_fn
        out = r.quitar({"uuid": UUID, "confirmar": True})
        self.assertIn("VIP", out["aviso"])
        self.assertEqual(out["historial"][0]["estado"], "pedido_quitar")

    def test_respuesta_api_sin_userid_privado(self):
        r, _, _ = motor(ruta=self.ruta)
        self._enviar_mio(r)
        h = huella_de(self.ruta)
        uid = uid_de(self.ruta)

        def get_fn(url, query):
            return [{"UUID": UUID, "userID": h, "startTime": 10, "endTime": 25, "category": "sponsor"}]

        r.get = get_fn
        with mock.patch.object(reportar, "REPORTES", r):
            out = reportar.hacer({"accion": "quitar", "uuid": UUID, "confirmar": True})
        blob = json.dumps(out, ensure_ascii=False)
        self.assertNotIn(uid, blob)
        self.assertNotIn("user_id", out)
        self.assertNotIn('"userID"', blob)
        # La huella pública sí puede salir en ficha, pero quitar no debe meter el privado.
        self.assertNotIn(uid, json.dumps(r.status(), ensure_ascii=False))

    def test_entrada_publica_puede_quitar(self):
        fila = reportar.entrada_publica({
            "t": 1, "video": VIDEO, "titulo": "x", "categoria": "sponsor",
            "inicio": 1, "fin": 10, "seg": 9, "uuid": UUID, "estado": "en_base",
        })
        self.assertTrue(fila["puede_quitar"])
        fila2 = reportar.entrada_publica({
            "t": 1, "video": VIDEO, "titulo": "x", "categoria": "sponsor",
            "inicio": 1, "fin": 10, "seg": 9, "uuid": "", "estado": "sin_confirmar",
        })
        self.assertFalse(fila2["puede_quitar"])
        oculto = reportar.historial_publico({
            "entradas": [{
                "t": 1, "video": VIDEO, "titulo": "x", "categoria": "sponsor",
                "inicio": 1, "fin": 10, "seg": 9, "uuid": UUID, "estado": "quitado",
            }],
        })
        self.assertEqual(oculto, [])


if __name__ == "__main__":
    unittest.main()
