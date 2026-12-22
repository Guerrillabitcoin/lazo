"""Pruebas de la 0.99: tramos retirados (votos ≤ -2) y revisar base online."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import avisar  # noqa: E402
import historial  # noqa: E402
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
VIDEO2 = "lmnopqrstuv"
UUID = "aa" * 32
UUID2 = "bb" * 32
UUID3 = "cc" * 32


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
        self.assertEqual(lazo.VERSION, "0.109")
        self.assertEqual(pcapc.VERSION, "0.109")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.109")
        self.assertEqual(reportar.AGENTE, "LaZoo/0.109")
        self.assertEqual(avisar.AGENTE, "LaZoo/0.109")
        self.assertTrue(README.startswith("# LaZoo 0.109"))
        self.assertIn("Novedad 0.99", README)
        self.assertIn("Revisar base online", README)
        self.assertIn("vídeos que este PC conoce", README)
        self.assertIn('const PAGE_VERSION = "0.109"', JS)
        self.assertIn('<p class="ver">0.109', MESA)
        self.assertIn("<title>LaZoo 0.109</title>", HTML)
        mani = (ROOT / "android" / "AndroidManifest.xml").read_text(encoding="utf-8")
        self.assertIn('android:versionName="4"', mani)
        self.assertIn('android:versionCode="67"', mani)

    def test_interfaz_revisar_online(self):
        self.assertIn("Revisar base online", MESA)
        self.assertIn("Revisar base online", HTML)
        self.assertIn("sb-revisar", MESA)
        self.assertIn("yt-sb-revisar", HTML)
        self.assertIn("yt-sb-revisar", JS)
        self.assertIn("En la base online", MESA)
        self.assertIn("En la base online", HTML)
        self.assertIn("sb-online", MESA)
        self.assertIn("yt-sb-online", HTML)
        self.assertIn("pintarOnline", MESA)
        self.assertIn("pintarOnlineMovil", JS)
        self.assertIn('accion: "revisar_online"', MESA)
        self.assertIn('accion: "revisar_online"', JS)
        self.assertIn("Ya retirado", MESA)
        self.assertIn("Ya retirado", JS)
        self.assertIn("def revisar_online", PY)
        self.assertIn("tramo_retirado", PY)
        self.assertIn("API_BUSCAR", PY)
        for blob, nombre in ((HTML, "html"), (MESA, "mesa"), (JS, "js"), (CSS, "css"), (README, "readme")):
            self.assertNotIn("user_id", blob, nombre)
            # userID solo puede aparecer en comentarios técnicos del README/código, no en UI
            if nombre in ("html", "mesa", "js", "css"):
                self.assertNotIn("userID", blob, nombre)


class RetiradoYRevisar(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.ruta = self.dir / "reportes.json"
        self.reloj = Reloj()

    def _enviar_mio(self, r, uuid=UUID, inicio=10, fin=25):
        prev = r.post

        def _post(url, payload, query):
            if prev is not None:
                out = prev(url, payload, query)
            else:
                out = {} if str(url).endswith("/api/voteOnSponsorTime") else [{"UUID": uuid}]
            if str(url).endswith("/api/skipSegments") or (
                not str(url).endswith("/api/voteOnSponsorTime") and not str(url).endswith("/api/setUsername")
            ):
                if not str(url).endswith("/api/voteOnSponsorTime"):
                    return [{"UUID": uuid}]
            return out

        def _post2(url, payload, query):
            if str(url).endswith("/api/voteOnSponsorTime"):
                return prev(url, payload, query) if prev else {}
            if prev:
                prev(url, payload, query)
            return [{"UUID": uuid}]

        r.post = _post2
        st = r.enviar({"inicio": inicio, "fin": fin, "categoria": "sponsor", "confirmar": True})
        self.assertEqual(st["historial"][0]["uuid"], uuid)
        return st

    def test_tramo_retirado_helper(self):
        self.assertTrue(reportar.tramo_retirado({"votes": -2}))
        self.assertTrue(reportar.tramo_retirado({"votes": -3, "hidden": 0}))
        self.assertTrue(reportar.tramo_retirado({"votes": 0, "hidden": 1}))
        self.assertTrue(reportar.tramo_retirado({"votes": 1, "shadowHidden": 1}))
        self.assertFalse(reportar.tramo_retirado({"votes": -1}))
        self.assertFalse(reportar.tramo_retirado({"votes": 0}))
        self.assertFalse(reportar.tramo_retirado(None))
        self.assertFalse(reportar.tramo_retirado({}))

    def test_comprobar_votes_menos_2_pasa_a_quitado(self):
        """Tramo con votes=-2 sigue en segmentInfo → quitado y oculto."""
        r, posts, gets = motor(ruta=self.ruta, reloj=self.reloj)
        self._enviar_mio(r)
        h = huella_de(self.ruta)

        def get_fn(url, query):
            self.assertIn("segmentInfo", url)
            return [{"UUID": UUID, "userID": h, "startTime": 10, "endTime": 25,
                     "category": "sponsor", "votes": -2, "hidden": 0, "shadowHidden": 0}]

        r.get = get_fn
        out = r.comprobar({"uuid": UUID, "video": VIDEO})
        self.assertTrue(out.get("quitado"))
        self.assertEqual(out["historial"], [])
        self.assertEqual(reportar._leer(self.ruta)["entradas"][0]["estado"], "quitado")
        self.assertIn("retirado", out["aviso"].lower())
        # No se votó.
        self.assertEqual(len([p for p in posts if "voteOn" in p["url"]]), 0)

    def test_quitar_ya_retirado_no_vota_otra_vez(self):
        r, posts, _ = motor(ruta=self.ruta, reloj=self.reloj)
        self._enviar_mio(r)
        h = huella_de(self.ruta)

        def get_fn(url, query):
            return [{"UUID": UUID, "userID": h, "startTime": 10, "endTime": 25,
                     "category": "sponsor", "votes": -2, "hidden": 0}]

        r.get = get_fn
        out = r.quitar({"uuid": UUID, "confirmar": True})
        self.assertTrue(out.get("quitado"))
        self.assertEqual(out["historial"], [])
        self.assertEqual(len([p for p in posts if "voteOn" in p["url"]]), 0)
        self.assertIn("retirado", out["aviso"].lower())

    def test_quitar_uuid_sin_historial_local(self):
        """✕ por UUID que no está en el historial local: verifica autor y añade."""
        r, posts, _ = motor(ruta=self.ruta, reloj=self.reloj)
        # Crear user_id sin entradas.
        reportar.asegurar_user_id(reportar._leer(self.ruta), self.ruta)
        h = huella_de(self.ruta)
        llamadas = {"n": 0}

        def get_fn(url, query):
            llamadas["n"] += 1
            if llamadas["n"] == 1:
                return [{"UUID": UUID2, "userID": h, "videoID": VIDEO,
                         "startTime": 50, "endTime": 80, "category": "intro",
                         "votes": 0, "hidden": 0}]
            return {}  # tras el voto, desapareció

        r.get = get_fn
        self.assertEqual(reportar._leer(self.ruta).get("entradas") or [], [])
        out = r.quitar({"uuid": UUID2, "confirmar": True})
        self.assertTrue(out.get("quitado"))
        guardado = reportar._leer(self.ruta)["entradas"]
        self.assertEqual(len(guardado), 1)
        self.assertEqual(guardado[0]["uuid"], UUID2)
        self.assertEqual(guardado[0]["estado"], "quitado")
        votos = [p for p in posts if "voteOn" in p["url"]]
        self.assertEqual(len(votos), 1)
        self.assertEqual(votos[0]["query"]["UUID"], UUID2)
        blob = json.dumps(out, ensure_ascii=False)
        self.assertNotIn(uid_de(self.ruta), blob)

    def test_fallo_red_no_oculta(self):
        r, _, _ = motor(ruta=self.ruta)
        self._enviar_mio(r)

        def get_fn(url, query):
            raise ValueError("Sin red para hablar con SponsorBlock")

        r.get = get_fn
        out = r.comprobar({"uuid": UUID, "video": VIDEO})
        self.assertEqual(out["historial"][0]["estado"], "error")
        self.assertEqual(len(out["historial"]), 1)

        out2 = r.revisar_online({})
        self.assertFalse(out2.get("revisado"))
        self.assertEqual(out2.get("online"), [])
        self.assertIn("No se pudo revisar", out2["aviso"])
        # Sigue visible tras el fallo de revisión.
        self.assertEqual(len(out2["historial"]), 1)
        self.assertEqual(reportar._leer(self.ruta)["entradas"][0]["estado"], "error")

    def test_revisar_online_filtra_por_autor(self):
        r, _, gets = motor(ruta=self.ruta, reloj=self.reloj)
        self._enviar_mio(r)
        h = huella_de(self.ruta)
        ajeno = "ffff" * 16

        def get_fn(url, query):
            if "searchSegments" in url:
                self.assertEqual(query.get("videoID"), VIDEO)
                self.assertEqual(query.get("ignored"), "true")
                return {
                    "segmentCount": 2,
                    "page": 0,
                    "segments": [
                        {"UUID": UUID, "userID": h, "startTime": 10, "endTime": 25,
                         "category": "sponsor", "votes": 1, "hidden": 0, "shadowHidden": 0},
                        {"UUID": UUID3, "userID": ajeno, "startTime": 100, "endTime": 120,
                         "category": "sponsor", "votes": 0, "hidden": 0, "shadowHidden": 0},
                    ],
                }
            if "segmentInfo" in url:
                # Lote de UUID locales
                return [{"UUID": UUID, "userID": h, "videoID": VIDEO,
                         "startTime": 10, "endTime": 25, "category": "sponsor",
                         "votes": 1, "hidden": 0}]
            return {}

        r.get = get_fn
        with mock.patch.object(r, "_videos_conocidos", return_value={VIDEO: "Vídeo de prueba"}):
            out = r.revisar_online({})
        self.assertTrue(out.get("revisado"))
        online = out["online"]
        uuids = {f["uuid"] for f in online}
        self.assertIn(UUID, uuids)
        self.assertNotIn(UUID3, uuids)
        activos = [f for f in online if f["uuid"] == UUID]
        self.assertEqual(len(activos), 1)
        self.assertTrue(activos[0]["activo"])
        self.assertTrue(activos[0]["puede_quitar"])
        self.assertNotIn("userID", json.dumps(out))
        self.assertNotIn(uid_de(self.ruta), json.dumps(out))

    def test_revisar_online_marca_retirados_y_anade_faltantes(self):
        r, _, _ = motor(ruta=self.ruta, reloj=self.reloj)
        # Solo vídeo conocido vía historial de saltos (sin reportes locales).
        hist_path = self.dir / "historial.json"
        hist = historial.Historial(file=hist_path, clock=self.reloj)
        hist.apuntar("patrocinio", titulo="Otro vídeo", video=VIDEO2, desde=1, hasta=10, seg=9)
        h = None

        # Crear user id
        reportar.asegurar_user_id({}, self.ruta)
        h = huella_de(self.ruta)

        def get_fn(url, query):
            if "searchSegments" in url and query.get("videoID") == VIDEO2:
                return {
                    "segmentCount": 2,
                    "page": 0,
                    "segments": [
                        {"UUID": UUID2, "userID": h, "startTime": 258.5, "endTime": 351.5,
                         "category": "sponsor", "votes": 0, "hidden": 0},
                        {"UUID": UUID3, "userID": h, "startTime": 10, "endTime": 20,
                         "category": "intro", "votes": -2, "hidden": 0},
                    ],
                }
            return {}

        r.get = get_fn
        with mock.patch.object(historial, "Historial", lambda *a, **k: hist):
            # Forzar que _videos_conocidos lea nuestro historial
            with mock.patch.object(r, "_videos_conocidos", return_value={VIDEO2: "Otro vídeo"}):
                out = r.revisar_online({})

        self.assertTrue(out["revisado"])
        online = {f["uuid"]: f for f in out["online"]}
        self.assertIn(UUID2, online)
        self.assertIn(UUID3, online)
        self.assertTrue(online[UUID2]["activo"])
        self.assertTrue(online[UUID2]["puede_quitar"])
        self.assertFalse(online[UUID3]["activo"])
        self.assertFalse(online[UUID3]["puede_quitar"])
        self.assertEqual(online[UUID3]["estado_texto"], "Ya retirado")
        # Activo añadido al historial local; retirado también (como quitado).
        entradas = reportar._leer(self.ruta)["entradas"]
        por_uuid = {e["uuid"]: e for e in entradas}
        self.assertEqual(por_uuid[UUID2]["estado"], "en_base")
        self.assertEqual(por_uuid[UUID3]["estado"], "quitado")
        # «Tus reportes» solo enseña el activo.
        visibles = {e["uuid"] for e in out["historial"]}
        self.assertIn(UUID2, visibles)
        self.assertNotIn(UUID3, visibles)

    def test_hacer_revisar_online(self):
        r, _, _ = motor(ruta=self.ruta)

        def get_fn(url, query):
            return {}

        r.get = get_fn
        with mock.patch.object(reportar, "REPORTES", r):
            out = reportar.hacer({"accion": "revisar_online"})
        self.assertTrue(out.get("revisado"))
        self.assertEqual(out.get("online"), [])

    def test_quitar_tras_voto_si_queda_retirado(self):
        r, posts, _ = motor(ruta=self.ruta, reloj=self.reloj)
        self._enviar_mio(r)
        h = huella_de(self.ruta)
        n = {"i": 0}

        def get_fn(url, query):
            n["i"] += 1
            if n["i"] == 1:
                return [{"UUID": UUID, "userID": h, "startTime": 10, "endTime": 25,
                         "category": "sponsor", "votes": 0, "locked": 0}]
            # Tras el downvote: sigue en segmentInfo pero votes=-2
            return [{"UUID": UUID, "userID": h, "startTime": 10, "endTime": 25,
                     "category": "sponsor", "votes": -2, "locked": 0}]

        r.get = get_fn
        out = r.quitar({"uuid": UUID, "confirmar": True})
        self.assertTrue(out.get("quitado"))
        self.assertEqual(out["historial"], [])
        self.assertEqual(len([p for p in posts if "voteOn" in p["url"]]), 1)


if __name__ == "__main__":
    unittest.main()
