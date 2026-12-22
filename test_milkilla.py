"""Pruebas de la pastilla de Milkilla VJ: votar y reportar desde el móvil.

0.103: mood, distorsión y «partir» de /estado (Milkilla t139 y t140), «Mood al revés» y «Auto».
0.104: preguntas de Milkilla (t141): tarjeta, respuesta, caducada, ya contestada, interruptor y Milkilla antigua.
"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import re
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import milkilla  # noqa: E402

ROOT = Path(__file__).resolve().parent
JS = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
HTML = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
PY = (ROOT / "lazo.py").read_text(encoding="utf-8")

T132 = {"version": "t132", "grabando": True, "cancion": "Hallucinogen - Solstice", "deck1": "Bio - Mitosis", "crossfade": 64}
T140 = {"version": "t140", "cancion": "Hallucinogen - Solstice", "deck1": "Bio - Mitosis", "deck2": "Geo - Túnel",
        "crossfade": 64, "fusion": "Suma", "bpm": 145.0, "mirando": 0.8, "mood": "oscura / enérgica",
        "moodFuente": "audio", "distorsion": "Rasgado + Lente", "partir": 2, "rutas": ["/estado", "/reporte"]}
T141 = {**T140, "version": "t141", "pregunta": None, "preguntas": "si", "silencioHasta": 0}
ETIQUETAS = ["muy rápido", "mareante", "bonito", "repetitivo", "no pega", "más así"]
EFECTO = {"id": "p-17", "tipo": "efecto", "texto": "¿Qué tal este efecto?", "sobre": "Rasgado + Lente", "hace": 6,
          "caduca": 40, "etiquetas": ETIQUETAS, "cambialo": True}
CANCION = {"id": 23, "tipo": "cancion", "texto": "¿Qué tal los visuales de esta canción?", "sobre": "Hallucinogen - Solstice",
           "hace": 30, "caduca": 60, "etiquetas": ["encajan", "sosos"], "mood": "oscura / enérgica", "cambialo": False}
# 0.105: los votos rápidos de la pastilla v2 (los de la v1 más «Sobra efecto»)
VOTOS = ["gusta", "no", "otro", "parar", "mas_mov", "menos_mov", "menos_parpadeo", "mas_distorsion", "sobra_efecto", "no_pega"]
EV_PARTIR = {"id": "e-7", "tipo": "partir", "titulo": "PARTIR", "texto": "Pantalla partida 2×2", "pregunta": "¿Qué tal la pantalla partida 2×2?",
             "hace": 12, "sonando": True, "juzgable": True, "etiquetas": ["Mareante", "Muy pronto", "Duró poco", "Encajó"], "juicio": None}
EV_DROP = {"id": "e-8", "tipo": "drop", "titulo": "DROP", "texto": "Drop de verdad tras 8 compases sin bombo", "pregunta": "¿Qué tal el drop?",
           "hace": 8, "sonando": False, "juzgable": True, "etiquetas": [], "juicio": None}
EV_MOOD = {"id": "e-6", "tipo": "mood", "titulo": "MOOD", "texto": "Leído: luminosa · enérgica (audio, 55 %)", "pregunta": "",
           "hace": 60, "sonando": False, "juzgable": True, "etiquetas": [], "juicio": None}
EV_CARGA = {"id": "e-5", "tipo": "carga", "titulo": "CARGA", "texto": "Parón tapado", "hace": 90, "sonando": False, "juzgable": False}
V2 = {**T141, "grabando": True, "segundo": 161, "fijo": True, "rutas": ["bombo → caleido"],
      "sesion": {"id": "20261220-172638", "desde": "17:26"}, "eventos": [EV_DROP, EV_PARTIR, EV_MOOD, EV_CARGA]}
RESUMEN = {"sesion": "20261220-172638", "desde": "17:26", "hasta": "19:03", "minutos": 97, "votos": {"si": 81, "no": 33},
           "rutas": {"si": 19, "total": 20}, "partir": {"si": 2, "total": 7}, "cargas": {"tapadas": 25, "total": 28},
           "emergencias": 59, "notas": 3, "canciones": 21}


class Falsa(BaseHTTPRequestHandler):
    """Una Milkilla de mentira: contesta /estado con `estado` y apunta en `visto` lo que le mandan."""
    visto: list = []
    estado: dict = T132
    rutas141 = False          # ¿tiene /respuesta y /preguntas?
    contestadas: set = set()
    falla = 0                 # si no es 0, /respuesta contesta con ese código
    estados: list = []        # cuándo se pidió /estado
    rutas_v2 = False          # ¿tiene /evento, /nota, /notas, /resumen y /reporte-sesion? (t141)
    notas: list = []

    def _di(self, code: int, obj: dict) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        if self.headers.get("X-Milkilla") != "1":
            return self._di(403, {})
        yo = type(self)
        if self.path == "/notas":
            return self._di(200, {"notas": yo.notas}) if yo.rutas_v2 else self._di(404, {"error": "no está"})
        if self.path == "/resumen":
            return self._di(200, RESUMEN) if yo.rutas_v2 else self._di(404, {"error": "no está"})
        yo.estados.append(time.time())
        return self._di(200, type(self).estado)

    def do_POST(self) -> None:  # noqa: N802
        largo = int(self.headers["Content-Length"])
        if largo > 4096:
            return self._di(413, {"error": "demasiado largo"})
        body = json.loads(self.rfile.read(largo))
        self.visto.append((self.path, self.headers.get("X-Milkilla"), body))
        yo = type(self)
        if self.path in ("/evento", "/nota", "/reporte-sesion") and yo.rutas_v2:
            if self.path == "/evento":
                ids = [e["id"] for e in yo.estado.get("eventos", [])]
                if body["id"] not in ids:
                    return self._di(404, {"ok": False, "motivo": "no_existe"})
                return self._di(200, {"ok": True, "dicho": "apuntado"})
            if self.path == "/nota":
                if body["uid"] not in [n["uid"] for n in yo.notas]:  # un uid repetido da 200 sin duplicar
                    yo.notas = yo.notas + [{"uid": body["uid"], "hora": "18:02", "sobre": body["sobre"], "cancion": "Psyk", "texto": body["texto"]}]
                return self._di(200, {"ok": True, "n": len(yo.notas)})
            return self._di(200, {"ok": True})
        if self.path != "/reporte" and not (yo.rutas141 and self.path in ("/respuesta", "/preguntas")):
            return self._di(404, {"error": "no está"})  # lo que contesta la Milkilla de verdad a una ruta que no tiene
        if self.path == "/respuesta":
            actual = yo.estado.get("pregunta")
            if yo.falla:
                return self._di(yo.falla, {"error": "Milkilla está ocupado"})
            if body["id"] in yo.contestadas:
                return self._di(409, {"ok": False, "motivo": "contestada"})  # los cuerpos de la t141
            if not actual or actual["id"] != body["id"]:
                return self._di(404, {"ok": False, "motivo": "caducada"})
            yo.contestadas.add(body["id"])
            yo.estado = {**yo.estado, "pregunta": None}
            return self._di(200, {"ok": True, "dicho": "gracias"})
        if self.path == "/preguntas":
            yo.estado = {**yo.estado, "preguntas": body["modo"], "silencioHasta": 600 if body["modo"] == "silencio" else 0}
            return self._di(200, {"ok": True})
        if body.get("que") in ("oscura", "luminosa"):  # como Milkilla: el mood cambia y /estado lo dice
            type(self).estado = {**type(self).estado, "mood": body["que"] + " / enérgica", "moodFuente": "móvil"}
        self._di(200, {"ok": True, "dicho": "eso no, fuera: Bio - Mitosis"})

    def log_message(self, *a) -> None:
        pass


class ConMilkilla(unittest.TestCase):
    def setUp(self) -> None:
        Falsa.visto = []
        Falsa.estado = T132
        Falsa.rutas141, Falsa.contestadas, Falsa.falla = False, set(), 0
        Falsa.rutas_v2, Falsa.notas = False, []
        milkilla._vistas.clear()
        milkilla._eventos.clear()
        milkilla._por_reporte.clear()
        self.srv = HTTPServer(("127.0.0.1", 0), Falsa)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.p = patch.object(milkilla, "PUERTO", self.srv.server_port)
        self.p.start()

    def tearDown(self) -> None:
        self.p.stop()
        self.srv.shutdown()
        self.srv.server_close()

    def test_estado(self):
        st = milkilla.hacer({})
        self.assertTrue(st["abierta"])
        self.assertEqual(st["cancion"], "Hallucinogen - Solstice")

    def test_reporte_llega_limpio(self):
        out = milkilla.hacer({"que": "no", "hace": 99999, "nota": "  mucho\n ruido ", "otra": 1})
        self.assertEqual(out["detail"], "eso no, fuera: Bio - Mitosis")
        self.assertEqual(Falsa.visto, [("/reporte", "1", {"que": "no", "hace": 10000, "nota": "mucho ruido"})])

    def test_no_pasa_lo_que_no_conoce(self):
        for malo in ({"que": "apagar"}, {"que": 3}, {"que": "nota", "nota": "  "}, {"que": None}):
            with self.assertRaises(ValueError):
                milkilla.hacer(malo)
        self.assertEqual(Falsa.visto, [])

    def _ques(self) -> list:
        return [b["que"] for _ruta, _marca, b in Falsa.visto]

    def test_estado_t140_trae_mood_distorsion_y_partir(self):
        Falsa.estado = T140
        st = milkilla.hacer({})
        self.assertEqual((st["mood"], st["distorsion"], st["partir"]), ("oscura / enérgica", "Rasgado + Lente", 2))
        self.assertEqual(st["version"], "t140")

    def test_estado_antiguo_no_inventa_nada(self):
        st = milkilla.hacer({})
        for clave in ("mood", "moodFuente", "distorsion", "partir"):
            self.assertNotIn(clave, st)

    def test_estado_raro_no_llega_al_movil(self):
        Falsa.estado = {**T140, "mood": ["oscura"], "distorsion": "  ", "partir": 9, "moodFuente": 3}
        st = milkilla.hacer({})
        for clave in ("mood", "moodFuente", "distorsion", "partir"):
            self.assertNotIn(clave, st)
        Falsa.estado = {**T140, "partir": True, "mood": "x" * 500}
        st = milkilla.hacer({})
        self.assertNotIn("partir", st)
        self.assertEqual(len(st["mood"]), milkilla.TEXTO_MAX)
        Falsa.estado = {**T140, "partir": 0}
        self.assertEqual(milkilla.hacer({})["partir"], 0)

    def test_mood_valido_pasa(self):
        for que in ("oscura", "luminosa", "auto"):
            self.assertTrue(milkilla.hacer({"que": que})["ok"])
        self.assertEqual(self._ques(), ["oscura", "luminosa", "auto"])

    def test_mood_al_reves_lee_el_estado(self):
        Falsa.estado = T140  # «oscura / enérgica»
        milkilla.hacer({"que": "mood_reves", "hace": 40})
        self.assertEqual(Falsa.visto, [("/reporte", "1", {"que": "luminosa", "hace": 40, "nota": ""})])
        milkilla.hacer({"que": "mood_reves"})  # la falsa ya dice «luminosa / …»: el segundo toque vuelve
        self.assertEqual(self._ques(), ["luminosa", "oscura"])
        for mood, pide in (("Oscura", "luminosa"), ("  oscura/x", "luminosa"), ("neutra", "oscura"), ("luminosa / oscura", "oscura")):
            self.assertEqual(milkilla.mood_contrario(mood), pide)

    def test_mood_al_reves_sin_mood_no_manda_nada(self):
        with self.assertRaisesRegex(ValueError, "no dice el mood"):  # Milkilla anterior a la t139
            milkilla.hacer({"que": "mood_reves"})
        self.assertEqual(Falsa.visto, [])

    def test_mood_no_valido(self):
        for malo in ("mood", "claro", "Oscura", "reves", "luminosa ", ["oscura"]):
            with self.assertRaises(ValueError):
                milkilla.hacer({"que": malo})
        self.assertEqual(Falsa.visto, [])
        self.assertNotIn(milkilla.MOOD_REVES, milkilla.REPORTES)  # eso nunca se le manda a Milkilla

    # ---- 0.104: preguntas (Milkilla t141) ----

    def _t141(self, pregunta=None, **mas) -> None:
        Falsa.rutas141 = True
        Falsa.estado = {**T141, "pregunta": pregunta, **mas}

    def _respuestas(self) -> list:
        return [b for ruta, _marca, b in Falsa.visto if ruta == "/respuesta"]

    def test_pregunta_llega_al_movil(self):
        self._t141(EFECTO)
        st = milkilla.hacer({})
        self.assertEqual(st["pregunta"], {**EFECTO, "hace": 6.0, "caduca": 40.0})
        self.assertEqual((st["preguntas"], st["silencioQueda"]), ("si", 0))
        self._t141(CANCION)
        self.assertEqual(milkilla.hacer({})["pregunta"]["mood"], "oscura / enérgica")
        self._t141(None)
        st = milkilla.hacer({})
        self.assertIn("pregunta", st)  # la clave está aunque no haya pregunta: el móvil enseña el interruptor
        self.assertIsNone(st["pregunta"])

    def test_pregunta_rara_no_llega(self):
        for mala in ("hola", 7, [EFECTO], {**EFECTO, "tipo": "anuncio"}, {**EFECTO, "tipo": 3}, {**EFECTO, "texto": "  "},
                     {**EFECTO, "texto": None}, {**EFECTO, "caduca": 0}, {**EFECTO, "caduca": "40"}, {**EFECTO, "caduca": True},
                     {**EFECTO, "id": True}, {**EFECTO, "id": ""}, {**EFECTO, "id": "x" * 65}, {**EFECTO, "id": 2 ** 60},
                     {**EFECTO, "id": None}, {**EFECTO, "id": "a\nb"}, {k: v for k, v in EFECTO.items() if k != "id"}):
            self._t141(mala)
            st = milkilla.hacer({})
            self.assertIn("pregunta", st)
            self.assertIsNone(st["pregunta"], mala)

    def test_pregunta_recortada(self):
        self._t141({**EFECTO, "texto": "x" * 999, "sobre": 5, "hace": -3, "caduca": 99999, "cambialo": "sí", "mood": "oscura",
                    "etiquetas": ["a", "a", "  b  ", 4, "", "c" * 99] + [f"e{i}" for i in range(30)]})
        q = milkilla.hacer({})["pregunta"]
        self.assertEqual((len(q["texto"]), q["sobre"], q["hace"], q["caduca"]), (200, "", 0, 3600))
        self.assertIs(q["cambialo"], False)
        self.assertNotIn("mood", q)  # el mood solo va en las de tipo cancion
        self.assertEqual(q["etiquetas"][:3], ["a", "b", "c" * 30])
        self.assertEqual(len(q["etiquetas"]), milkilla.ETIQUETAS_MAX)
        self._t141({**EFECTO, "etiquetas": "bonito"})
        self.assertEqual(milkilla.hacer({})["pregunta"]["etiquetas"], [])

    def test_modo_y_silencio(self):
        self._t141(None, preguntas="silencio", silencioHasta=420)
        st = milkilla.hacer({})
        self.assertEqual((st["preguntas"], st["silencioQueda"]), ("silencio", 420))
        self.assertNotIn("silencioHasta", st)
        for hasta in (time.time() + 300, (time.time() + 300) * 1000):  # también si Milkilla manda la hora en que acaba
            self._t141(None, preguntas="silencio", silencioHasta=hasta)
            self.assertAlmostEqual(milkilla.hacer({})["silencioQueda"], 300, delta=3)
        self._t141(None, preguntas="si", silencioHasta=420)
        self.assertEqual(milkilla.hacer({})["silencioQueda"], 0)
        self._t141(None, preguntas="a veces")
        self.assertIsNone(milkilla.hacer({})["preguntas"])

    def test_respuesta_llega_limpia(self):
        self._t141(EFECTO)
        milkilla.hacer({})
        out = milkilla.hacer({"respuesta": {"id": "p-17", "estrellas": 2, "saltada": False, "etiquetas": ["mareante", "no pega"],
                                            "mood": None, "tarda": 3210.7, "cambialo": True, "otra": "cosa"}})
        self.assertEqual(out, {"ok": True, "pregunta": "ok", "detail": "gracias"})
        self.assertEqual(Falsa.visto, [("/respuesta", "1", {"id": "p-17", "estrellas": 2, "saltada": False,
                                                            "etiquetas": ["mareante", "no pega"], "mood": None,
                                                            "tarda": 3210, "cambialo": True})])

    def test_respuesta_de_cancion_con_mood_y_id_numero(self):
        self._t141(CANCION)
        milkilla.hacer({})
        milkilla.hacer({"respuesta": {"id": 23, "estrellas": None, "saltada": False, "etiquetas": [], "mood": "reves", "tarda": 900}})
        self.assertEqual(self._respuestas(), [{"id": 23, "estrellas": None, "saltada": False, "etiquetas": [], "mood": "reves",
                                               "tarda": 900, "cambialo": False}])

    def test_saltada_va_vacia(self):
        self._t141(EFECTO)
        milkilla.hacer({})
        milkilla.hacer({"respuesta": {"id": "p-17", "saltada": True, "estrellas": 4, "etiquetas": ["bonito"], "tarda": "mucho"}})
        self.assertEqual(self._respuestas(), [{"id": "p-17", "estrellas": None, "saltada": True, "etiquetas": [], "mood": None,
                                               "tarda": 0, "cambialo": False}])

    def test_respuesta_no_valida_no_pasa(self):
        self._t141(EFECTO)
        milkilla.hacer({})
        base = {"id": "p-17", "estrellas": 4, "saltada": False, "etiquetas": [], "mood": None, "tarda": 100, "cambialo": False}
        malas = ["hola", None, {}, {**base, "id": True}, {**base, "id": ["p-17"]},
                 {**base, "estrellas": 0}, {**base, "estrellas": 6}, {**base, "estrellas": "4"}, {**base, "estrellas": True},
                 {**base, "estrellas": 4.5}, {**base, "saltada": "no"}, {**base, "cambialo": 1},
                 {**base, "etiquetas": "bonito"}, {**base, "etiquetas": ETIQUETAS}, {**base, "etiquetas": ["inventada"]},
                 {**base, "etiquetas": ["bonito", "bonito"]}, {**base, "etiquetas": [3]},
                 {**base, "mood": "ok"},        # el mood solo se contesta en las de tipo cancion
                 {**base, "mood": "si"},
                 {**base, "cambialo": True},    # con 4 estrellas no hay «Cámbialo»
                 {**base, "estrellas": None}]   # ni estrellas, ni etiquetas, ni mood, ni saltada: no es una respuesta
        for mala in malas:
            with self.assertRaises(ValueError, msg=mala):
                milkilla.hacer({"respuesta": mala})
        self._t141({**EFECTO, "cambialo": False})
        milkilla.hacer({})
        with self.assertRaisesRegex(ValueError, "Cámbialo"):  # Milkilla no lo ofrecía en esta pregunta
            milkilla.hacer({"respuesta": {**base, "estrellas": 1, "cambialo": True}})
        self.assertEqual(Falsa.visto, [])

    def test_caducada_se_quita_sin_error(self):
        self._t141(EFECTO)
        milkilla.hacer({})
        self._t141(None)  # Milkilla ya no la ofrece
        buena = {"id": "p-17", "estrellas": 5, "saltada": False, "etiquetas": [], "mood": None, "tarda": 10, "cambialo": False}
        self.assertEqual(milkilla.hacer({"respuesta": buena}), {"ok": True, "pregunta": "caducada"})
        self.assertEqual(len(self._respuestas()), 1)  # se le mandó y Milkilla dijo 404
        # Una que LaZoo no ha visto nunca (se acaba de abrir) y Milkilla tampoco tiene: ni se manda.
        self.assertEqual(milkilla.hacer({"respuesta": {**buena, "id": "p-99"}}), {"ok": True, "pregunta": "caducada"})
        self.assertEqual(len(self._respuestas()), 1)

    def test_ya_contestada_se_quita_sin_error(self):
        self._t141(EFECTO)
        milkilla.hacer({})
        buena = {"id": "p-17", "estrellas": 5, "saltada": False, "etiquetas": [], "mood": None, "tarda": 10, "cambialo": False}
        self.assertEqual(milkilla.hacer({"respuesta": buena})["pregunta"], "ok")
        self.assertEqual(milkilla.hacer({"respuesta": buena}), {"ok": True, "pregunta": "contestada"})

    def test_lazoo_recien_abierto_mira_la_pregunta_antes_de_contestar(self):
        self._t141(EFECTO)  # el móvil la vio con el LaZoo de antes; este no ha pedido /estado todavía
        out = milkilla.hacer({"respuesta": {"id": "p-17", "estrellas": 3, "etiquetas": ["bonito"]}})
        self.assertEqual(out["pregunta"], "ok")
        self.assertEqual(self._respuestas()[0]["etiquetas"], ["bonito"])

    def test_milkilla_ocupada_es_un_error(self):
        self._t141(EFECTO)
        milkilla.hacer({})
        Falsa.falla = 500
        with self.assertRaisesRegex(ValueError, "ocupada"):
            milkilla.hacer({"respuesta": {"id": "p-17", "estrellas": 3}})

    def test_interruptor(self):
        self._t141(None)
        for modo in ("no", "silencio", "si"):
            self.assertEqual(milkilla.hacer({"preguntas": modo})["preguntas"], modo)
        self.assertEqual(Falsa.visto, [("/preguntas", "1", {"modo": m}) for m in ("no", "silencio", "si")])
        for malo in ("a veces", "", None, 1, True, ["si"]):
            with self.assertRaises(ValueError):
                milkilla.hacer({"preguntas": malo})
        self.assertEqual(len(Falsa.visto), 3)

    def test_milkilla_antigua_no_ensena_nada(self):
        Falsa.estado = {**T140, "preguntas": "si", "silencioHasta": 9}  # sin la clave "pregunta": no es la t141
        st = milkilla.hacer({})
        for clave in ("pregunta", "preguntas", "silencioHasta", "silencioQueda"):
            self.assertNotIn(clave, st)
        self.assertEqual(milkilla.hacer({"preguntas": "no"}), {"ok": True, "sin_ruta": True})
        milkilla._pregunta(EFECTO)  # como si el móvil contestara una que vio antes de cambiar de Milkilla
        self.assertEqual(milkilla.hacer({"respuesta": {"id": "p-17", "estrellas": 4}}), {"ok": True, "pregunta": "sin_ruta"})

    def test_cuerpo_de_mas_de_4_kb_no_sale(self):
        with self.assertRaisesRegex(ValueError, "demasiado largo"):
            milkilla._pedir("/reporte", {"que": "nota", "nota": "x" * 5000})
        self.assertEqual(Falsa.visto, [])

    # ---- 0.105: pastilla v2 (eventos, nota para Claude, reporte de sesión) ----

    def _v2(self, **mas) -> None:
        Falsa.rutas141 = Falsa.rutas_v2 = True
        Falsa.estado = {**V2, **mas}

    def _a(self, ruta: str) -> list:
        return [b for r, _marca, b in Falsa.visto if r == ruta]

    def test_estado_v2(self):
        self._v2()
        st = milkilla.hacer({})
        self.assertEqual([e["id"] for e in st["eventos"]], ["e-8", "e-7", "e-6"])  # solo los juzgables, el más nuevo arriba
        self.assertEqual(st["eventos"][1], {"id": "e-7", "tipo": "partir", "titulo": "PARTIR", "texto": "Pantalla partida 2×2",
                                            "pregunta": "¿Qué tal la pantalla partida 2×2?", "hace": 12, "sonando": True,
                                            "etiquetas": ["Mareante", "Muy pronto", "Duró poco", "Encajó"], "juicio": None})
        self.assertEqual((st["sesion"], st["fijo"], st["grabando"], st["rutas"]),
                         ({"id": "20261220-172638", "desde": "17:26"}, True, True, ["bombo → caleido"]))
        self._v2(eventos=[{**EV_DROP, "tipo": "anuncio"}, {**EV_DROP, "id": 7}, "x", {**EV_DROP, "juicio": 9}, {**EV_MOOD, "juicio": "reves"}],
                 fijo="sí", sesion="hoy")
        st = milkilla.hacer({})
        self.assertEqual([(e["id"], e["juicio"]) for e in st["eventos"]], [("e-8", None), ("e-6", "reves")])
        self.assertNotIn("fijo", st)
        self.assertEqual(st["sesion"], {"id": "", "desde": ""})

    def test_estado_sin_eventos_no_los_inventa(self):
        Falsa.estado = T140
        st = milkilla.hacer({})
        for clave in ("eventos", "sesion"):
            self.assertNotIn(clave, st)

    def test_evento_valido(self):
        self._v2()
        milkilla.hacer({})
        out = milkilla.hacer({"evento": {"id": "e-7", "estrellas": 2, "etiquetas": ["Mareante"], "nota": "  muy pronto ", "cambialo": True, "tarda": 1500.2}})
        self.assertEqual(out, {"ok": True, "evento": "ok", "detail": "apuntado"})
        milkilla.hacer({"evento": {"id": "e-8", "estrellas": 5}})
        milkilla.hacer({"evento": {"id": "e-6", "mood": "reves", "tarda": 300}})
        self.assertEqual(self._a("/evento"), [
            {"id": "e-7", "estrellas": 2, "etiquetas": ["Mareante"], "nota": "muy pronto", "cambialo": True, "tarda": 1500},
            {"id": "e-8", "estrellas": 5, "etiquetas": [], "nota": "", "cambialo": False, "tarda": 0},
            {"id": "e-6", "mood": "reves", "tarda": 300}])

    def test_evento_no_valido_no_pasa(self):
        self._v2()
        milkilla.hacer({})
        base = {"id": "e-7", "estrellas": 4, "etiquetas": [], "nota": "", "cambialo": False}
        for malo in ("x", {}, {**base, "id": 7}, {**base, "estrellas": 0}, {**base, "estrellas": 6}, {**base, "estrellas": "4"},
                     {**base, "estrellas": None}, {**base, "estrellas": True},
                     {**base, "etiquetas": ["x" * 41]},                      # etiqueta demasiado larga
                     {**base, "etiquetas": ["Mareante", "Muy pronto", "Duró poco", "Encajó", "a", "b"]},
                     {**base, "etiquetas": ["inventada"]}, {**base, "etiquetas": ["Mareante", "Mareante"]}, {**base, "etiquetas": "Mareante"},
                     {**base, "nota": "x" * 501}, {**base, "nota": 5}, {**base, "cambialo": "sí"}, {**base, "cambialo": True},
                     {"id": "e-7", "mood": "ok"}, {"id": "e-6", "mood": "regular"}, {**base, "id": "e-6"}):
            with self.assertRaises(ValueError, msg=malo):
                milkilla.hacer({"evento": malo})
        self.assertEqual(self._a("/evento"), [])

    def test_evento_que_ya_no_esta(self):
        self._v2()
        milkilla.hacer({})
        self._v2(eventos=[])
        self.assertEqual(milkilla.hacer({"evento": {"id": "e-8", "estrellas": 3}}), {"ok": True, "evento": "no_esta"})
        Falsa.rutas_v2 = False  # Milkilla anterior a la t141
        self.assertEqual(milkilla.hacer({"evento": {"id": "e-8", "estrellas": 3}}), {"ok": True, "evento": "sin_ruta"})

    def test_nota_valida(self):
        self._v2()
        out = milkilla.hacer({"nota_claude": {"uid": "abc123", "texto": "  El drop llegó tarde. ", "sobre": "evento", "evento": "e-8",
                                             "atajos": ["Es una prueba"], "hace": 420.9, "otra": 1}})
        self.assertEqual(out, {"ok": True, "via": "nota", "n": 1})
        self.assertEqual(self._a("/nota"), [{"uid": "abc123", "texto": "El drop llegó tarde.", "sobre": "evento", "evento": "e-8",
                                             "atajos": ["Es una prueba"], "hace": 420}])
        milkilla.hacer({"nota_claude": {"uid": "abc124", "texto": "a" * 1000, "sobre": "cancion", "evento": "e-8"}})
        self.assertIsNone(self._a("/nota")[1]["evento"])  # el evento solo va si la nota es sobre el evento

    def test_nota_vacia_o_larga_no_pasa(self):
        self._v2()
        base = {"uid": "abc123", "texto": "hola", "sobre": "momento", "evento": None, "atajos": []}
        for mala in ("x", {**base, "texto": ""}, {**base, "texto": "   "}, {**base, "texto": "x" * 1001}, {**base, "texto": None},
                     {**base, "sobre": "todo"}, {**base, "uid": ""}, {**base, "uid": "x" * 41}, {**base, "uid": "a b"}, {**base, "uid": 5},
                     {**base, "atajos": ["x" * 41]}, {**base, "atajos": ["a"] * 7}, {**base, "evento": 9}):
            with self.assertRaises(ValueError, msg=mala):
                milkilla.hacer({"nota_claude": mala})
        self.assertEqual(Falsa.visto, [])

    def test_uid_repetido_no_duplica(self):
        self._v2()
        nota = {"uid": "rep-1", "texto": "una vez", "sobre": "sesion"}
        self.assertEqual(milkilla.hacer({"nota_claude": nota})["n"], 1)
        self.assertEqual(milkilla.hacer({"nota_claude": nota}), {"ok": True, "via": "nota", "n": 1})
        self.assertEqual(len(Falsa.notas), 1)
        self.assertEqual(milkilla.hacer({"pide": "notas"})["notas"], [{"uid": "rep-1", "hora": "18:02", "sobre": "sesion", "cancion": "Psyk", "texto": "una vez"}])

    def test_alternativa_la_nota_va_por_reporte(self):
        Falsa.estado = T140  # Milkilla actual: /nota contesta 404 «no está»
        nota = {"uid": "alt-1", "texto": "ñ" * 700, "sobre": "cancion", "hace": 99999999}
        self.assertEqual(milkilla.hacer({"nota_claude": nota}), {"ok": True, "via": "reporte", "cortada": True})
        self.assertEqual(self._a("/reporte"), [{"que": "nota", "hace": 10000, "nota": ("[cancion] " + "ñ" * 700)[:500]}])
        self.assertEqual(milkilla.hacer({"nota_claude": nota}), {"ok": True, "via": "reporte", "repetida": True})  # el mismo uid no va dos veces
        self.assertEqual(len(self._a("/reporte")), 1)
        self.assertEqual(milkilla.hacer({"pide": "notas"}), {"ok": True, "sin_ruta": True})
        self.assertEqual(milkilla.hacer({"pide": "resumen"}), {"ok": True, "sin_ruta": True})

    def test_reporte_de_sesion(self):
        self._v2()
        rep = {"uid": "r-1", "estrellas": 4, "mejor": ["Rutas", "Mood"], "peor": ["Partir"], "probar": " Que partir espere. ", "nota": "Bien."}
        self.assertEqual(milkilla.hacer({"reporte_sesion": rep}), {"ok": True, "via": "reporte-sesion"})
        self.assertEqual(self._a("/reporte-sesion"), [{**rep, "probar": "Que partir espere."}])
        for malo in ({**rep, "estrellas": 0}, {**rep, "estrellas": None}, {**rep, "mejor": ["Luces"]}, {**rep, "peor": "Partir"},
                     {**rep, "mejor": ["Mood", "Mood"]}, {**rep, "probar": "x" * 501}, {**rep, "nota": "x" * 2001}, {**rep, "uid": None}):
            with self.assertRaises(ValueError, msg=malo):
                milkilla.hacer({"reporte_sesion": malo})
        self.assertEqual(len(self._a("/reporte-sesion")), 1)
        self.assertEqual(milkilla.hacer({"pide": "resumen"})["resumen"]["rutas"], {"si": 19, "total": 20})
        with self.assertRaisesRegex(ValueError, "demasiado largo"):  # 2000 letras con tilde no caben en los 4 KB de Milkilla
            milkilla.hacer({"reporte_sesion": {**rep, "nota": "ñ" * 2000}})

    def test_alternativa_el_reporte_va_por_reporte(self):
        Falsa.estado = T140
        rep = {"uid": "r-2", "estrellas": 4, "mejor": ["Rutas"], "peor": [], "probar": "más drops", "nota": "x" * 900}
        self.assertEqual(milkilla.hacer({"reporte_sesion": rep})["via"], "reporte")
        self.assertEqual(milkilla.hacer({"reporte_sesion": rep})["via"], "reporte")  # el reporte sí se repite: cuenta el último
        notas = [b["nota"] for b in self._a("/reporte")]
        self.assertEqual(len(notas), 2)
        self.assertTrue(notas[0].startswith("[REPORTE] 4★ · mejor: Rutas · peor: — · probar: más drops · nota: xxx"))
        self.assertEqual(len(notas[0]), 500)

    def test_milkilla_ocupada_deja_la_nota_pendiente(self):
        self._v2()
        Falsa.rutas_v2 = False
        Falsa.estado = {**V2}
        with patch.object(milkilla, "_pedir", side_effect=milkilla.Rechazo("ocupada", 500)):
            self.assertEqual(milkilla.hacer({"nota_claude": {"uid": "p-1", "texto": "hola", "sobre": "momento"}}), {"ok": False, "pendiente": True})

    def test_vigia_no_espera(self):
        v = milkilla._Vigia()
        with patch.object(milkilla.time, "monotonic", lambda: 1000.0):
            t = time.perf_counter()
            v.viva()
            self.assertLess(time.perf_counter() - t, 0.1)
            for _ in range(100):
                if v._viva:
                    break
                time.sleep(0.02)
            self.assertTrue(v.viva())


class SinMilkilla(unittest.TestCase):
    def test_cerrada(self):
        with patch.object(milkilla, "PUERTO", 9):
            self.assertEqual(milkilla.hacer({}), {"abierta": False})
            with self.assertRaisesRegex(ValueError, "no está abierta"):
                milkilla.hacer({"que": "gusta"})
            for que in ("oscura", "luminosa", "auto", "mood_reves"):
                with self.assertRaisesRegex(ValueError, "no está abierta"):
                    milkilla.hacer({"que": que})
            milkilla._pregunta(EFECTO)
            with self.assertRaisesRegex(ValueError, "no está abierta"):
                milkilla.hacer({"respuesta": {"id": "p-17", "estrellas": 4}})
            with self.assertRaisesRegex(ValueError, "no está abierta"):
                milkilla.hacer({"preguntas": "no"})
            # 0.105: con Milkilla cerrada la nota y el reporte no son un error: quedan pendientes en el móvil.
            self.assertEqual(milkilla.hacer({"nota_claude": {"uid": "c-1", "texto": "hola", "sobre": "momento"}}), {"ok": False, "pendiente": True})
            self.assertEqual(milkilla.hacer({"reporte_sesion": {"uid": "c-2", "estrellas": 3}}), {"ok": False, "pendiente": True})
            self.assertEqual(milkilla.hacer({"pide": "notas"}), {"ok": False, "cerrada": True})
            with self.assertRaisesRegex(ValueError, "no está abierta"):
                milkilla.hacer({"evento": {"id": "e-1", "estrellas": 3}})


class Interfaz(unittest.TestCase):
    def test_los_botones_son_reportes_que_existen(self):
        ids = re.findall(r'data-mk="(\w+)"', HTML)
        self.assertEqual(ids, VOTOS)
        self.assertEqual(set(ids) | {"nota", "oscura", "luminosa", "auto"}, set(milkilla.REPORTES))
        for texto in ("Me gusta", "No me gusta", "Otro visual", "Más movimiento", "Menos movimiento", "Menos parpadeo",
                      "Más distorsión", "Sobra efecto", "No pega", "Nota para Claude", "Reporte de sesión", "Acaba de pasar",
                      "¿Sobre qué es?", "Guardar nota", "Lo mejor", "Lo que falló", "Enviar reporte", "Cámbialo"):
            self.assertIn(texto, HTML)

    def test_mood_en_la_pagina(self):
        for trozo in ('id="mk-reves">Mood al revés<', 'id="mk-auto"', 'id="mk-mood" class="mk-mood" hidden',
                      'id="mk-ver-mood"', 'id="mk-ver-distorsion" hidden', 'id="mk-ver-partir" hidden', 'id="mk-eventos" class="mk-eventos"'):
            self.assertIn(trozo, HTML)
        self.assertIn('["#mk-reves", "mood_reves"], ["#mk-auto", "auto"]', JS)
        self.assertIn('mk("#mk-mood").hidden = !mood;', JS)
        self.assertIn('mk("#mk-eventos").hidden = !hay;', JS)  # sin "eventos" en /estado no hay «Acaba de pasar»
        trozo = JS[JS.index("pastilla v2 (0.105)"):JS.index("Aprobación en el PC")]
        self.assertNotIn("innerHTML", trozo)  # lo de Milkilla, siempre como texto
        self.assertNotIn("fonts.googleapis", HTML)  # nada nuevo sale a internet: ni las fuentes del diseño
        self.assertIn('data.grabando === false', JS)  # la t140 no lo manda: no decir que no se graba

    def test_preguntas_en_la_pagina(self):
        self.assertLess(HTML.index('id="mk-ir-reporte"'), HTML.index('id="mk-pregunta"'))  # 0.108: fija abajo, fuera de lo que se desliza
        self.assertIn('id="mk-pregunta" class="mk-pregunta" hidden', HTML)
        self.assertIn('id="mk-preguntas" class="mk-preguntas" hidden', HTML)
        self.assertIn('id="mk-ajustes"', HTML)  # 0.105: el interruptor se abre con el botón de ajustes
        self.assertEqual(re.findall(r'data-estrella="(\d)"', HTML), list("12345"))
        self.assertEqual(re.findall(r'data-preguntas="(\w+)"', HTML), list(milkilla.MODOS))
        self.assertIn('Object.prototype.hasOwnProperty.call(data, "pregunta")', JS)
        self.assertIn('navigator.wakeLock.request("screen")', JS)
        self.assertIn("navigator.vibrate([70, 90, 70])", JS)
        self.assertNotIn("innerHTML", JS[JS.index("0.104: Milkilla pregunta"):JS.index("Aprobación en el PC")])

    def test_ruta_sellada_y_solo_este_pc(self):
        self.assertIn("self._guard(_milkilla)", PY)
        self.assertIn('"milkilla": milkilla.VIGIA.viva()', PY)
        self.assertIn("http://127.0.0.1:", (ROOT / "milkilla.py").read_text(encoding="utf-8"))

    def test_escondida_hasta_verla(self):
        self.assertIn('if (!milkillaVista) hiddenTools.add("milkilla");', JS)
        self.assertIn('{ id: "milkilla", name: "Milkilla" }', JS)


def _con_chrome() -> bool:
    return bool(importlib.util.find_spec("playwright")) and any(
        os.path.exists(p) for p in ("/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"))


@unittest.skipUnless(_con_chrome(), "sin Chrome/Playwright")
class EnChrome(unittest.TestCase):
    """La página de verdad en Chrome sin ventana, con un LaZoo temporal (otro puerto) y la Milkilla falsa."""

    ESTADO = T140

    def setUp(self) -> None:
        import aprobacion
        import lazo
        from test_v056 import Base, CHROME
        from test_v057 import _ip

        self.lazo, self.chrome = lazo, CHROME
        self.base = Base("setUp")
        self.base.setUp()
        self.addCleanup(self.base.tearDown)
        antes = list(aprobacion.EXTRA_NETS)
        self.addCleanup(lambda: aprobacion.EXTRA_NETS.__setitem__(slice(None), antes))
        aprobacion.add_allowed("0.0.0.0/0")
        self.ip = _ip()
        if not self.ip or self.ip.startswith("127."):
            self.skipTest("sin IP de red")
        Falsa.visto = []
        Falsa.estado = self.ESTADO
        Falsa.rutas141, Falsa.contestadas, Falsa.falla = False, set(), 0
        Falsa.rutas_v2, Falsa.notas = False, []
        milkilla._vistas.clear()
        milkilla._eventos.clear()
        milkilla._por_reporte.clear()
        self.mk = HTTPServer(("127.0.0.1", 0), Falsa)
        threading.Thread(target=self.mk.serve_forever, daemon=True).start()
        self.addCleanup(self.mk.server_close)
        self.addCleanup(self.mk.shutdown)
        real = lazo.control.status
        for parche in (patch.object(milkilla, "PUERTO", self.mk.server_port),
                       patch.object(milkilla, "VIGIA", milkilla._Vigia()),
                       # Milkilla es de Windows: con un PC Linux la pastilla no sale.
                       patch.object(lazo.control, "status", lambda: {**real(), "platform": "Windows"})):
            parche.start()
            self.addCleanup(parche.stop)
        self.server = lazo.LazoServer(("0.0.0.0", 0), lazo.Handler)
        self.port = lazo.PORT = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    async def _hasta(self, pg, js: str, secs: float = 15, que: str = ""):
        t0 = time.time()
        while time.time() - t0 < secs:
            for d in [d for d in self.lazo.APPROVALS.listing() if d["state"] == "pendiente"]:
                self.lazo.APPROVALS.decide(d["id"], True)
            out = await pg.evaluate(js)
            if out:
                return out
            await asyncio.sleep(0.2)
        self.fail(f"no llegó: {que or js}")

    async def _abrir(self, p, antes: str = ""):
        """Empareja por el QR y abre la pastilla. Devuelve (navegador, página, errores de JS)."""
        b = await p.chromium.launch(executable_path=self.chrome, args=["--no-sandbox"])
        ctx = await b.new_context(viewport={"width": 400, "height": 800})
        await ctx.add_init_script("try { localStorage.setItem('lazo-milkilla', '1'); } catch (e) {}" + antes)
        pg = await ctx.new_page()
        errores: list = []
        pg.on("pageerror", lambda e: errores.append(str(e)))
        await pg.goto(self.lazo.PAIRING.phone_url("http", self.ip, self.port))
        await self._hasta(pg, "!document.querySelector('#app').hidden && document.querySelector('#status').dataset.link === 'on'",
                          que="entrar en la app")
        await pg.evaluate("openCube('milkilla')")
        await self._hasta(pg, "!document.querySelector('#view-milkilla').hidden && "
                              "document.querySelector('#mk-cancion').textContent.includes('Solstice')", que="la pastilla con la canción")
        return b, pg, errores

    def _ques(self) -> list:
        return [b.get("que") for ruta, _marca, b in Falsa.visto if ruta == "/reporte"]

    def test_mood_en_el_movil(self):
        asyncio.run(self._mood())

    async def _mood(self):
        from playwright.async_api import async_playwright

        texto = "document.querySelector('{}').textContent"
        async with async_playwright() as p:
            b, pg, errores = await self._abrir(p)
            # Lo que manda la t140 se ve; los ocho botones de la v1 siguen ahí y se pueden pulsar.
            await self._hasta(pg, texto.format("#mk-ver-mood") + " === 'oscura / enérgica'")
            self.assertEqual(await pg.evaluate(texto.format("#mk-ver-distorsion")), "Distorsión: Rasgado + Lente")
            self.assertEqual(await pg.evaluate(texto.format("#mk-ver-partir")), "Partir: 2")
            self.assertEqual(await pg.evaluate("[...document.querySelectorAll('[data-mk]')].filter((b) => !b.disabled && b.offsetHeight >= 44).length"), 9)
            self.assertEqual(await pg.evaluate(texto.format("#mk-cab-texto")), "t140 · 145 BPM")  # la t140 no dice si graba: no se inventa
            self.assertTrue(await pg.evaluate("document.querySelector('#mk-eventos').hidden && document.querySelector('#mk-aviso').hidden"))
            # «Mood al revés»: oscura → pide luminosa, y la pastilla enseña el mood nuevo sin esperar al sondeo.
            await pg.click("#mk-reves")
            await self._hasta(pg, texto.format("#mk-ver-mood") + " === 'luminosa / enérgica'", secs=2)
            await pg.click("#mk-reves")
            await self._hasta(pg, texto.format("#mk-ver-mood") + " === 'oscura / enérgica'", secs=2)
            await pg.click("#mk-auto")
            await pg.click("[data-mk='gusta']")
            t0 = time.time()
            while self._ques() != ["luminosa", "oscura", "auto", "gusta"] and time.time() - t0 < 5:
                await asyncio.sleep(0.1)
            self.assertEqual(self._ques(), ["luminosa", "oscura", "auto", "gusta"])
            # Una Milkilla anterior a la t139: ni la línea ni los dos botones del mood.
            Falsa.estado = T132
            await self._hasta(pg, "document.querySelector('#mk-mood').hidden && document.querySelector('#mk-detalles').hidden", secs=20)
            self.assertEqual(await pg.evaluate("document.querySelector('#mk-reves').offsetHeight"), 0)
            # Solo distorsión (sin mood): se ve la línea, pero no los botones del mood.
            Falsa.estado = {**T132, "distorsion": "Lente"}
            await self._hasta(pg, "!document.querySelector('#mk-detalles').hidden && document.querySelector('#mk-mood').hidden")
            self.assertEqual(await pg.evaluate("document.querySelector('#mk-reves').offsetHeight"), 0)
            # 0.104: con una Milkilla sin preguntas (t140 o anterior) no se ve ni la tarjeta ni el interruptor.
            Falsa.estado = T140
            await self._hasta(pg, texto.format("#mk-ver-mood") + ".startsWith('oscura')")
            self.assertTrue(await pg.evaluate("document.querySelector('#mk-pregunta').hidden && document.querySelector('#mk-preguntas').hidden && document.querySelector('#mk-ajustes').hidden"))
            self.assertEqual(await pg.evaluate("document.querySelector('#mk-pregunta').offsetHeight + document.querySelector('#mk-preguntas').offsetHeight"), 0)
            self.assertEqual(errores, [])
            await b.close()

    def test_preguntas_en_el_movil(self):
        asyncio.run(self._preguntas())

    async def _espera(self, cond, secs=8.0, que=""):
        t0 = time.time()
        while time.time() - t0 < secs:
            if cond():
                return
            await asyncio.sleep(0.1)
        self.fail(f"no llegó: {que}")

    def _resp(self) -> list:
        return [b for ruta, _m, b in Falsa.visto if ruta == "/respuesta"]

    async def _preguntas(self):
        from playwright.async_api import async_playwright

        oculta = "document.querySelector('#mk-pregunta').hidden"
        Falsa.rutas141, Falsa.estado = True, T141
        vibra = "navigator.vibrate = (p) => { (window.__vib = window.__vib || []).push(p); return true; };"
        async with async_playwright() as p:
            b, pg, errores = await self._abrir(p, vibra)
            # Sin pregunta: el interruptor sí (con «Sí» marcado), la tarjeta no. Los botones de la v1, como siempre.
            await self._hasta(pg, "!document.querySelector('#mk-ajustes').hidden")
            await pg.click("#mk-ajustes")
            await self._hasta(pg, "!document.querySelector('#mk-preguntas').hidden && document.querySelector('[data-preguntas=si]').classList.contains('on')")
            self.assertTrue(await pg.evaluate(oculta))
            # Milkilla t141 da la pastilla por abierta con 3 /estado en 5 s: se pide cada segundo.
            desde = time.time()
            await asyncio.sleep(5)
            self.assertGreaterEqual(len([t for t in Falsa.estados if t >= desde]), 4)
            # Llega una: tarjeta negra fija abajo (0.108), doble vibración, etiquetas, barra y «hace X s».
            Falsa.estado = {**T141, "pregunta": EFECTO}
            await self._hasta(pg, "!" + oculta, que="la tarjeta")
            self.assertEqual(await pg.evaluate("window.__vib"), [[70, 90, 70]])
            self.assertEqual(await pg.evaluate("document.querySelector('#mk-p-texto').textContent"), "¿Qué tal este efecto?")
            self.assertRegex(await pg.evaluate("document.querySelector('#mk-p-hace').textContent"), r"^hace \d+ s$")
            self.assertEqual(await pg.evaluate("[...document.querySelectorAll('#mk-p-etiquetas button')].map((b) => b.textContent)"), ETIQUETAS)
            self.assertEqual(await pg.evaluate("getComputedStyle(document.querySelector('#mk-pregunta')).backgroundColor"), "rgb(0, 0, 0)")
            self.assertTrue(await pg.evaluate("document.querySelector('#mk-pregunta').getBoundingClientRect().top >= document.querySelector('.mk-botones').getBoundingClientRect().bottom"))
            self.assertTrue(await pg.evaluate("document.querySelector('[data-estrella=\"3\"]').offsetHeight >= 60"))
            self.assertTrue(await pg.evaluate("document.querySelector('#mk-p-mood').hidden && document.querySelector('#mk-p-cambialo').hidden && document.querySelector('#mk-p-enviar').hidden"))
            ancho = await pg.evaluate("parseFloat(document.querySelector('#mk-p-queda').style.width)")
            self.assertTrue(80 < ancho <= 100, ancho)
            # 4 estrellas: no hay «Cámbialo». 2 estrellas: sí. Con una etiqueta, «Cámbialo» manda todo.
            await asyncio.sleep(0.8)  # 0.108: recién aparecida no hace caso a los toques
            await pg.click("[data-estrella='4']")
            self.assertTrue(await pg.evaluate("document.querySelector('#mk-p-cambialo').hidden && !document.querySelector('#mk-p-enviar').hidden"))
            await pg.click("[data-estrella='2']")
            self.assertFalse(await pg.evaluate("document.querySelector('#mk-p-cambialo').hidden"))
            await pg.click("#mk-p-etiquetas button:nth-child(2)")
            await pg.click("#mk-p-cambialo")
            await self._espera(lambda: len(self._resp()) == 1, que="la respuesta")
            r = self._resp()[0]
            self.assertTrue(0 <= r.pop("tarda") < 20000)
            self.assertEqual(r, {"id": "p-17", "estrellas": 2, "saltada": False, "etiquetas": ["mareante"], "mood": None, "cambialo": True})
            self.assertTrue(await pg.evaluate(oculta))
            await self._hasta(pg, "document.querySelector('#mk-dicho').textContent === 'gracias'", secs=2)
            # De canción: «¿Acertó el mood?». Se elige y se manda sola a los 4 s del último toque.
            Falsa.estado = {**T141, "pregunta": CANCION}
            await self._hasta(pg, "!" + oculta + " && !document.querySelector('#mk-p-mood').hidden")
            self.assertIn("oscura / enérgica", await pg.evaluate("document.querySelector('#mk-p-mood-texto').textContent"))
            await asyncio.sleep(0.8)  # 0.108: recién aparecida no hace caso a los toques
            await pg.click("[data-estrella='5']")
            await pg.click("[data-p-mood='reves']")
            t0 = time.time()
            await self._espera(lambda: len(self._resp()) == 2, que="el envío solo")
            self.assertTrue(2.5 < time.time() - t0 < 7)
            self.assertEqual({k: self._resp()[1][k] for k in ("id", "estrellas", "mood", "cambialo", "saltada")},
                             {"id": 23, "estrellas": 5, "mood": "reves", "cambialo": False, "saltada": False})
            # «Saltar».
            Falsa.estado = {**T141, "pregunta": {**EFECTO, "id": "p-18"}}
            await self._hasta(pg, "!" + oculta)
            await asyncio.sleep(0.8)  # 0.108: recién aparecida no hace caso a los toques
            await pg.click("#mk-p-saltar")
            await self._espera(lambda: len(self._resp()) == 3)
            self.assertEqual({k: v for k, v in self._resp()[2].items() if k != "tarda"},
                             {"id": "p-18", "estrellas": None, "saltada": True, "etiquetas": [], "mood": None, "cambialo": False})
            # Caduca sin contestar: se quita sola, no manda nada y no vuelve aunque Milkilla la siga diciendo.
            Falsa.estado = {**T141, "pregunta": {**EFECTO, "id": "p-19", "caduca": 3}}
            await self._hasta(pg, "!" + oculta)
            await self._hasta(pg, oculta, secs=6, que="que caduque")
            await asyncio.sleep(3)
            self.assertTrue(await pg.evaluate(oculta))
            self.assertEqual(len(self._resp()), 3)
            # Ya contestada (409) y caducada en Milkilla (404): la tarjeta se va y no sale ningún error.
            await self._hasta(pg, "document.querySelector('#mk-dicho').textContent === ''")
            Falsa.contestadas.add("p-20")
            Falsa.estado = {**T141, "pregunta": {**EFECTO, "id": "p-20"}}
            await self._hasta(pg, "!" + oculta)
            await asyncio.sleep(0.8)  # 0.108: recién aparecida no hace caso a los toques
            await pg.click("[data-estrella='3']")
            await pg.click("#mk-p-enviar")
            await self._espera(lambda: len(self._resp()) == 4)
            Falsa.estado = {**T141, "pregunta": {**EFECTO, "id": "p-21"}}
            await self._hasta(pg, "!" + oculta)
            Falsa.estado = {**T141, "pregunta": {**EFECTO, "id": "p-22"}}  # Milkilla ya va por otra
            # Los dos toques seguidos, sin una consulta en medio.
            await pg.evaluate("document.querySelector('[data-estrella=\"3\"]').click(); document.querySelector('#mk-p-enviar').click()")
            await self._espera(lambda: len(self._resp()) == 5)
            await asyncio.sleep(0.5)
            self.assertEqual(await pg.evaluate("document.querySelector('#mk-dicho').textContent"), "")
            # Interruptor: silencio 10 min. La tarjeta que había se va.
            await self._hasta(pg, "!" + oculta)
            await pg.click("[data-preguntas='silencio']")
            await self._espera(lambda: ("/preguntas", "1", {"modo": "silencio"}) in Falsa.visto)
            await self._hasta(pg, "document.querySelector('[data-preguntas=silencio]').textContent === 'Silencio · 10 min' && " + oculta)
            await pg.click("[data-preguntas='si']")
            await self._hasta(pg, "document.querySelector('[data-preguntas=si]').classList.contains('on') && !" + oculta)
            # Milkilla antigua a mitad: /respuesta contesta «no está». Ni tarjeta ni interruptor, y sin error.
            Falsa.rutas141 = False
            await asyncio.sleep(0.8)  # 0.108: recién aparecida no hace caso a los toques
            await pg.click("[data-estrella='3']")
            await pg.click("#mk-p-enviar")
            await self._hasta(pg, oculta + " && document.querySelector('#mk-preguntas').hidden && document.querySelector('#mk-ajustes').hidden")
            await asyncio.sleep(3)
            self.assertTrue(await pg.evaluate(oculta + " && document.querySelector('#mk-preguntas').hidden"))
            # Los votos siguen ahí. Pantalla encendida: por http en la Wi-Fi el navegador no da wakeLock.
            self.assertEqual(await pg.evaluate("[...document.querySelectorAll('[data-mk]')].filter((b) => !b.disabled && !b.hidden).length"), 9)
            self.assertEqual(await pg.evaluate("[window.isSecureContext, 'wakeLock' in navigator]"), [False, False])
            self.assertEqual(errores, [])
            await b.close()

    def test_pastilla_v2_en_el_movil(self):
        asyncio.run(self._v2())

    async def _v2(self, fotos: str = ""):
        from playwright.async_api import async_playwright

        txt = "document.querySelector('{}').textContent"
        Falsa.rutas141 = Falsa.rutas_v2 = True
        Falsa.estado = V2
        async with async_playwright() as p:
            b, pg, errores = await self._abrir(p)
            foto = (lambda nombre: pg.screenshot(path=f"{fotos}/{nombre}.png", full_page=False)) if fotos else (lambda nombre: asyncio.sleep(0))
            # En directo: cabecera, «Ahora suena», FIJADO y «Acaba de pasar» con los tres eventos que se pueden juzgar.
            await self._hasta(pg, "document.querySelectorAll('#mk-ev-lista .mk-ev').length === 3", que="los eventos")
            self.assertEqual(await pg.evaluate(txt.format("#mk-cab-texto")), "Grabando · t141 · 145 BPM")
            self.assertEqual(await pg.evaluate(txt.format("#mk-min")), "Ahora suena · 2:41")
            self.assertFalse(await pg.evaluate("document.querySelector('#mk-fijo').hidden || document.querySelector('#mk-rec').hidden"))
            self.assertEqual(await pg.evaluate(txt.format("#mk-ver-rutas")), "Ruta: bombo → caleido")
            self.assertEqual(await pg.evaluate("[...document.querySelectorAll('.mk-ev .mk-tipo')].map((e) => e.textContent)"), ["DROP", "PARTIR", "MOOD"])
            self.assertEqual(await pg.evaluate("[...document.querySelectorAll('.mk-ev-cuando')].map((e) => e.textContent)"), ["hace 8 s", "sonando", "hace 60 s"])
            if fotos:
                await pg.set_viewport_size({"width": 390, "height": 1500})
            await foto("1-en-directo")
            # Un toque en la 4.ª estrella del drop: se juzga y la tarjeta queda en gris con sus estrellas.
            await pg.click(".mk-ev:nth-child(1) [data-ev-estrella='4']")
            await self._espera(lambda: len(self._ev()) == 1)
            self.assertEqual({k: self._ev()[0][k] for k in ("id", "estrellas", "etiquetas", "cambialo")}, {"id": "e-8", "estrellas": 4, "etiquetas": [], "cambialo": False})
            await self._hasta(pg, "document.querySelector('.mk-ev:nth-child(1)').classList.contains('mk-juzgado') && document.querySelectorAll('.mk-ev:nth-child(1) [data-ev-estrella].on').length === 4")
            # El mood no lleva estrellas: «Acertó» / «Era al revés».
            self.assertEqual(await pg.evaluate("document.querySelectorAll('.mk-ev:nth-child(3) [data-ev-estrella]').length"), 0)
            await pg.click(".mk-ev:nth-child(3) .mk-ev-mood button:nth-child(2)")
            await self._espera(lambda: len(self._ev()) == 2)
            self.assertEqual({k: v for k, v in self._ev()[1].items() if k != "tarda"}, {"id": "e-6", "mood": "reves"})
            # El lápiz abre la hoja: pregunta, estrellas grandes, etiquetas, nota y «Cámbialo» con 1 o 2 estrellas.
            await pg.click(".mk-ev:nth-child(2) .mk-icono")
            await self._hasta(pg, "!document.querySelector('#mk-hoja').hidden && document.querySelector('#mk-directo').hidden")
            self.assertEqual(await pg.evaluate(txt.format("#mk-h-pregunta")), "¿Qué tal la pantalla partida 2×2?")
            self.assertTrue(await pg.evaluate("document.querySelector('#mk-h-cambialo').hidden && document.querySelector('#mk-h-enviar').disabled"))
            await pg.click("[data-h-estrella='2']")
            await pg.click("#mk-h-etiquetas button:nth-child(1)")
            await pg.fill("#mk-h-nota", "Salió en un tramo que todavía estaba creciendo.")
            self.assertFalse(await pg.evaluate("document.querySelector('#mk-h-cambialo').hidden"))
            if fotos:
                await pg.set_viewport_size({"width": 390, "height": 844})
            await foto("2-juzgar-un-evento")
            await pg.click("#mk-h-cambialo")
            await self._espera(lambda: len(self._ev()) == 3)
            self.assertEqual({k: v for k, v in self._ev()[2].items() if k != "tarda"},
                             {"id": "e-7", "estrellas": 2, "etiquetas": ["Mareante"], "nota": "Salió en un tramo que todavía estaba creciendo.", "cambialo": True})
            await self._hasta(pg, "!document.querySelector('#mk-directo').hidden && document.querySelector('#mk-hoja').hidden")
            # Nota para Claude: sobre el último evento, con un atajo. Llega a /nota y sale en la lista.
            await pg.click("#mk-ir-nota")
            await self._hasta(pg, "!document.querySelector('#mk-nota-pantalla').hidden")
            self.assertEqual(await pg.evaluate("[...document.querySelectorAll('[data-sobre] span')].map((e) => e.textContent)"),
                             ["ahora mismo", "DROP · hace 8 s", "Hallucinogen - Solstice", "desde las 17:26"])
            await pg.click("[data-sobre='evento']")
            await pg.click("[data-atajo='Es una prueba']")
            await pg.type("#mk-n-texto", " El drop llegó tarde.")
            self.assertEqual(await pg.evaluate(txt.format("#mk-n-cuenta")), "35 / 1000")
            self.assertEqual(await pg.evaluate("[document.querySelector('#mk-n-texto').getAttribute('autocorrect'), document.querySelector('#mk-n-texto').getAttribute('autocomplete'), document.querySelector('#mk-n-texto').spellcheck]"), [None, None, True])
            await pg.click("#mk-n-guardar")
            await self._espera(lambda: len(self._a("/nota")) == 1)
            n1 = self._a("/nota")[0]
            self.assertEqual((n1["texto"], n1["sobre"], n1["evento"], n1["atajos"]), ("Es una prueba. El drop llegó tarde.", "evento", "e-8", ["Es una prueba"]))
            await self._hasta(pg, "document.querySelectorAll('#mk-n-lista .mk-nota').length === 1 && !document.querySelector('.mk-pendiente')")
            # Milkilla se cierra: la nota no se pierde. Queda en el móvil como «pendiente»…
            real = milkilla.PUERTO
            milkilla.PUERTO = 9
            await self._hasta(pg, "document.querySelector('#mk-cab-texto').textContent === 'Cerrada'", secs=20)
            await pg.type("#mk-n-texto", "Esto me encanta, y Milkilla estaba cerrada.")
            await pg.evaluate("document.querySelector('#mk-nota-pantalla').scrollTop = 0")
            await foto("3-nota-para-claude")
            await pg.click("#mk-n-guardar")
            await self._hasta(pg, "document.querySelectorAll('#mk-n-lista .mk-pendiente').length === 1", secs=15, que="la nota pendiente")
            self.assertIn("pendiente", await pg.evaluate("document.querySelector('.mk-pendiente').textContent"))
            self.assertEqual(await pg.evaluate("JSON.parse(localStorage.getItem('lazo-mk-notas')).filter((n) => n.pendiente).length"), 1)
            self.assertEqual(len(self._a("/nota")), 1)
            await pg.reload()  # …aunque se cierre la página…
            await self._hasta(pg, "!document.querySelector('#app').hidden && document.querySelector('#status').dataset.link === 'on'")
            await pg.evaluate("openCube('milkilla')")
            # …y se reenvía sola, una vez, cuando Milkilla vuelve a responder.
            milkilla.PUERTO = real
            await self._espera(lambda: len(self._a("/nota")) == 2, secs=25, que="el reenvío")
            self.assertEqual(self._a("/nota")[1]["texto"], "Esto me encanta, y Milkilla estaba cerrada.")
            await asyncio.sleep(3)
            self.assertEqual(len(self._a("/nota")), 2)
            self.assertEqual(await pg.evaluate("JSON.parse(localStorage.getItem('lazo-mk-notas')).filter((n) => n.pendiente).length"), 0)
            # Reporte de sesión: el resumen de Milkilla, estrellas, lo mejor, lo que falló y los dos textos.
            await self._hasta(pg, "document.querySelectorAll('#mk-ev-lista .mk-ev').length === 3")
            await pg.click("#mk-ir-reporte")
            await self._hasta(pg, "document.querySelectorAll('#mk-r-resumen div').length === 6")
            self.assertEqual(await pg.evaluate("[...document.querySelectorAll('#mk-r-resumen b')].map((e) => e.textContent)"),
                             ["81 · 33", "19 / 20", "2 / 7", "25 / 28", "59", "3"])
            self.assertIn("17:26–19:03 · 1 h 37 min", await pg.evaluate(txt.format("#mk-r-fecha")))
            await pg.click("[data-r-estrella='4']")
            await pg.click("#mk-r-mejor [data-tema='Rutas']")
            await pg.click("#mk-r-mejor [data-tema='Mood']")
            await pg.click("#mk-r-peor [data-tema='Partir']")
            await pg.fill("#mk-r-probar", "Que «partir» espere a la segunda mitad del drop.")
            await pg.fill("#mk-r-nota", "Con techno oscuro el mood acertó casi siempre.")
            if fotos:
                await pg.set_viewport_size({"width": 390, "height": 1300})
            await foto("4-reporte-de-sesion")
            await pg.click("#mk-r-enviar")
            await self._espera(lambda: len(self._a("/reporte-sesion")) == 1)
            self.assertEqual({k: v for k, v in self._a("/reporte-sesion")[0].items() if k != "uid"},
                             {"estrellas": 4, "mejor": ["Rutas", "Mood"], "peor": ["Partir"], "probar": "Que «partir» espere a la segunda mitad del drop.",
                              "nota": "Con techno oscuro el mood acertó casi siempre."})
            # Milkilla actual (sin las rutas nuevas ni «eventos»): no hay «Acaba de pasar» y la nota va por /reporte.
            await pg.click("#mk-reporte-pantalla .mk-volver")
            Falsa.rutas141 = Falsa.rutas_v2 = False
            Falsa.estado = T140
            await self._hasta(pg, "document.querySelector('#mk-eventos').hidden && !document.querySelector('#mk-directo').hidden", secs=10)
            await pg.click("#mk-ir-nota")
            self.assertTrue(await pg.evaluate("document.querySelector('[data-sobre=evento]').disabled"))
            await pg.fill("#mk-n-texto", "Con la Milkilla de hoy.")
            await pg.click("#mk-n-guardar")
            await self._espera(lambda: [b["nota"] for b in self._a("/reporte") if b["que"] == "nota"] == ["[momento] Con la Milkilla de hoy."])
            await self._hasta(pg, "JSON.parse(localStorage.getItem('lazo-mk-notas')).filter((n) => n.pendiente).length === 0", secs=5)
            self.assertEqual(errores, [])
            await b.close()

    def _ev(self) -> list:
        return self._a("/evento")

    def _a(self, ruta: str) -> list:
        return [b for r, _marca, b in Falsa.visto if r == ruta]


if __name__ == "__main__":
    unittest.main()
