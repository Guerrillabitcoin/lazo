"""Pastilla de Milkilla VJ: votar y reportar lo que se ve desde el móvil, sin el mando.

Milkilla (t128 o posterior) escucha en 127.0.0.1:8791, solo para programas de este mismo PC. El móvil nunca
habla con ella: habla con LaZoo (sellado y aprobado, como todo) y LaZoo le pasa el reporte. Nada sale a internet.

0.104: preguntas de Milkilla (t141 o posterior). /estado trae "pregunta" (null o una pregunta), "preguntas"
(si | no | silencio) y "silencioHasta"; el móvil contesta por LaZoo (POST /respuesta) y elige el modo
(POST /preguntas). Lo que viene de Milkilla y lo que manda el móvil se comprueba aquí antes de pasarlo.

0.107: preguntas con opciones (tipo «opcion», Milkilla t148 o posterior): de 2 a 4 respuestas, se elige una. La
cabecera X-Pastilla le dice a Milkilla que esta LaZoo las entiende; sin ella, solo manda las de estrellas.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any

PUERTO = 8791
ESPERA = 3.0          # s: lo que se espera a Milkilla
CADA = 8.0            # s: cada cuánto se mira si está abierta
NOTA_MAX = 500
HACE_MAX = 10000      # ms

TEXTO_MAX = 80        # mood y distorsión, tal como los enseña el móvil

REPORTES = ("gusta", "no", "no_pega", "otro", "mas_mov", "menos_mov", "menos_parpadeo", "mas_distorsion", "nota",
            "oscura", "luminosa", "auto",  # 0.103: el mood (Milkilla t139 o posterior)
            "sobra_efecto",                # 0.105: tiene botón en la pastilla v2
            "parar")                       # 0.107: lo mismo que MUTE en el Jam (Milkilla t145)
PUEDE = ("opcion", "parar")   # 0.107: lo que Milkilla dice que sabe hacer, en /estado
PASTILLA = "5"        # versión de la pastilla que se le dice a Milkilla (2 = preguntas con opciones, 0.107; 3 = con deslizador, 0.114; 4 = con miniaturas, 0.115; 5 = con previsualizaciones, 0.116)
# 0.103: «Mood al revés». No se le manda a Milkilla: LaZoo lee el mood en /estado y manda oscura o luminosa.
MOOD_REVES = "mood_reves"

CUERPO_MAX = 4096     # bytes: lo más que admite Milkilla en un cuerpo
SIN_RUTA = "no está"  # el «error» con que Milkilla contesta 404 a una ruta que no tiene (PuertaLocal, desde la t128)

# 0.104: preguntas
TIPOS = ("drop", "efecto", "visuales", "cancion", "opcion", "deslizador")
MODOS = ("si", "no", "silencio")
ID_MAX = 64
PREGUNTA_MAX = 200    # letras del texto de la pregunta
SOBRE_MAX = 120
ETIQUETA_MAX = 30
ETIQUETAS_MAX = 12    # las que se enseñan
ELEGIDAS_MAX = 5      # las que se pueden marcar
OPCION_MAX = 40       # 0.107
OPCIONES_MAX = 4
CADUCA_MAX = 3600     # s
HACE_S_MAX = 86400    # s
TARDA_MAX = 600000    # ms
RECUERDA = 8          # últimas preguntas vistas, para comprobar la respuesta contra su lista de etiquetas

# 0.105: pastilla v2 (eventos, nota para Claude y reporte de sesión)
TIPOS_EVENTO = ("drop", "partir", "ruta", "distorsion", "cambio", "mood", "efecto", "fijar", "carga", "emergencia")
SOBRE = ("momento", "evento", "cancion", "sesion")
TEMAS = ("Rutas", "Drops", "Mood", "Distorsión", "Partir", "Cambios de visual", "Fijar", "Cargas")
EVENTOS_MAX = 12
ETIQUETA_EVENTO = 40
NOTA_EVENTO = 500
NOTA_CLAUDE = 1000
PROBAR_MAX = 500
NOTA_REPORTE = 2000
UID_MAX = 40
ATAJOS_MAX = 6

# 0.106: efectos desde el móvil (Milkilla t143 o posterior). Un toque dura unos compases; con «fijar», se quedan.
EFECTOS = ("onda", "caleido", "infinito", "mosaico", "rebanadas",          # los de PLAY
           "remolino", "rasgado", "lente", "flor", "torsion", "derretir")  # las distorsiones

# 0.114: mando de reporte (Milkilla t155 o posterior): ejes de más y menos, faders y «Estoy probando».
PROBANDO = ("no", "tu", "solo")
EJES_MAX = 8
FADERS_MAX = 24
MANDO_MAX = 30        # letras de un id o de un nombre
FADER_TOPE = 127
PENDIENTES_MAX = 40   # preguntas que se pasaron y se contestan luego
# 0.115: miniaturas de los visuales en las preguntas (Milkilla t172 o posterior).
MINIS_MAX = 2
MINI_REF = re.compile(r"[0-9a-f]{40}-[0-9a-f]{1,16}")
MINI_BYTES = 45000    # en base64 cabe en los 64 KB que se leen de Milkilla
MUESTRA_REF = re.compile(r"[0-9a-f]{32}")
MUESTRA_BYTES = 180000
MUESTRAS_MAX = 3
EJE_MINIMO = 8        # menos que esto es un roce: no se manda

# Sin proxy del sistema: esto no puede salir del PC.
_abridor = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Cerrada(Exception):
    """Milkilla no está abierta (o es anterior a la t128)."""


class Rechazo(ValueError):
    """Milkilla contestó con un código de error. `error` es lo que dice su JSON, si dice algo."""

    def __init__(self, texto: str, code: int, error: str = "", motivo: str = "") -> None:
        super().__init__(texto)
        self.code = code
        self.error = error
        self.motivo = motivo


def _pedir(ruta: str, cuerpo: dict[str, Any] | None = None, leer: int = 65536) -> dict[str, Any]:
    datos = None if cuerpo is None else json.dumps(cuerpo, ensure_ascii=False).encode("utf-8")
    if datos is not None and len(datos) > CUERPO_MAX:
        raise ValueError("Es demasiado largo para Milkilla")
    req = urllib.request.Request(f"http://127.0.0.1:{PUERTO}{ruta}", data=datos,
                                 headers={"X-Milkilla": "1", "X-Pastilla": PASTILLA, "Content-Type": "application/json"})
    try:
        with _abridor.open(req, timeout=ESPERA) as res:
            out = json.loads(res.read(leer).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        error = motivo = ""
        try:
            dicho = json.loads(exc.read(CUERPO_MAX).decode("utf-8"))
            if isinstance(dicho, dict):
                error, motivo = _texto(dicho.get("error")), _texto(dicho.get("motivo"))
        except (OSError, ValueError):
            pass
        raise Rechazo("Milkilla no ha entendido el reporte" if exc.code < 500 else "Milkilla está ocupada, prueba otra vez",
                      exc.code, error, motivo) from exc
    except (OSError, ValueError) as exc:
        raise Cerrada("Milkilla no está abierta en el PC") from exc
    if not isinstance(out, dict):
        raise Cerrada("Milkilla no está abierta en el PC")
    return out


def _texto(valor: Any, largo: int = TEXTO_MAX) -> str:
    return " ".join(valor.split())[:largo] if isinstance(valor, str) else ""


def _limpiar(st: dict[str, Any]) -> dict[str, Any]:
    """0.103: mood, distorsión y «partir» llegan al móvil solo si Milkilla los manda y con la forma esperada
    (t139 y t140). Lo demás pasa como en la pastilla v1."""
    out = dict(st)
    for clave in ("mood", "moodFuente", "distorsion"):
        if clave in out:
            out[clave] = _texto(out[clave])
            if not out[clave]:
                del out[clave]
    if "partir" in out:
        partir = out["partir"]
        if isinstance(partir, bool) or not isinstance(partir, int) or not 0 <= partir <= 4:
            del out["partir"]
    # 0.104: preguntas. Si /estado no trae la clave "pregunta" (Milkilla anterior a la t141), el móvil no enseña
    # ni la tarjeta ni el interruptor: tampoco le llega nada de eso.
    if "pregunta" in out:
        out["pregunta"] = _pregunta(out["pregunta"])
        modo = out.get("preguntas")
        out["preguntas"] = modo if isinstance(modo, str) and modo in MODOS else None
        hasta = out.pop("silencioHasta", None)
        out["silencioQueda"] = _queda(hasta) if out["preguntas"] == "silencio" else 0
    else:
        for clave in ("preguntas", "silencioHasta", "silencioQueda"):
            out.pop(clave, None)
    # 0.105: lo que enseña la pastilla v2. Sin la clave "eventos" (Milkilla anterior a la t141) no hay «Acaba de pasar».
    if "eventos" in out:
        lista = out["eventos"] if isinstance(out["eventos"], list) else []
        out["eventos"] = [e for e in (_evento(c) for c in lista[:EVENTOS_MAX * 2]) if e][:EVENTOS_MAX]
    if "sesion" in out:
        ses = out["sesion"] if isinstance(out["sesion"], dict) else {}
        out["sesion"] = {"id": _texto(ses.get("id"), UID_MAX), "desde": _texto(ses.get("desde"), 20)}
    if "rutas" in out:
        rutas = out["rutas"] if isinstance(out["rutas"], list) else []
        out["rutas"] = [t for t in (_texto(r, 60) for r in rutas[:8]) if t]
    # 0.106: efectos que se pueden pedir y los que están fijos. Sin la clave "efectos" (Milkilla anterior a la t143)
    # el móvil no enseña la sección.
    if "efectos" in out:
        lista = out["efectos"] if isinstance(out["efectos"], list) else []
        out["efectos"] = [e for e in EFECTOS if e in lista]
        out["efectosFijos"] = _fijos(out.get("efectosFijos"), out["efectos"])
    else:
        out.pop("efectosFijos", None)
    if "puede" in out:
        out["puede"] = [p for p in PUEDE if isinstance(out["puede"], list) and p in out["puede"]]
    if "pendientes" in out:
        cuantas = out["pendientes"]
        if _entero(cuantas, 0, 10 ** 6):
            out["pendientes"] = min(cuantas, PENDIENTES_MAX)
        else:
            del out["pendientes"]
    if "mandos" in out:
        out["mandos"] = _mandos(out["mandos"])
        if out["mandos"] is None:
            del out["mandos"]
    for clave in ("grabando", "fijo", "fijoVisuales", "eco", "parado"):
        if clave in out and not isinstance(out[clave], bool):
            del out[clave]
    for clave in ("segundo", "bpm", "crossfade"):
        if clave in out and _numero(out[clave], 1e6) is None:
            del out[clave]
    for clave in ("cancion", "deck1", "deck2", "version", "fusion"):
        if clave in out:
            out[clave] = _texto(out[clave], 160)
    return out


def _mando_id(valor: Any) -> bool:
    return isinstance(valor, str) and len(valor) <= MANDO_MAX and _id_valido(valor)


def _fader_v(valor: Any) -> int | None:
    v = _numero(valor, FADER_TOPE)
    return None if v is None else round(v)


def _mandos(crudo: Any) -> dict[str, Any] | None:
    """0.114: los ejes y faders que ofrece Milkilla, en su orden y con sus textos. Sin nada útil, None: el móvil se
    queda con los botones de siempre."""
    if not isinstance(crudo, dict):
        return None
    ejes: list[dict[str, Any]] = []
    faders: list[dict[str, Any]] = []
    vistos: set[str] = set()
    lista = crudo.get("ejes")
    for e in lista if isinstance(lista, list) else []:
        if not isinstance(e, dict) or not _mando_id(e.get("id")) or e["id"] in vistos or len(ejes) >= EJES_MAX:
            continue
        textos = {c: _texto(e.get(c), MANDO_MAX) for c in ("nombre", "menos", "mas")}
        if all(textos.values()):
            vistos.add(e["id"])
            ejes.append({"id": e["id"], **textos})
    vistos = set()
    lista = crudo.get("faders")
    for f in lista if isinstance(lista, list) else []:
        if not isinstance(f, dict) or not _mando_id(f.get("id")) or f["id"] in vistos or len(faders) >= FADERS_MAX:
            continue
        nombre, v = _texto(f.get("nombre"), MANDO_MAX), _fader_v(f.get("v"))
        if nombre and v is not None:
            vistos.add(f["id"])
            faders.append({"id": f["id"], "grupo": _texto(f.get("grupo"), MANDO_MAX), "nombre": nombre, "v": v,
                           "neutro": _fader_v(f.get("neutro")), "vivo": f.get("vivo") is not False})
    if not ejes and not faders:
        return None
    probando = crudo.get("probando")
    return {"ejes": ejes, "faders": faders,
            "probando": probando if isinstance(probando, str) and probando in PROBANDO else "no"}


def _minis(cruda: Any) -> list[dict[str, Any]]:
    """0.115: los visuales por los que se pregunta: deck, nombre y la referencia de su miniatura (None = aún no hay)."""
    out: list[dict[str, Any]] = []
    for m in cruda if isinstance(cruda, list) else []:
        if not isinstance(m, dict) or not _entero(m.get("deck"), 1, 2) or any(o["deck"] == m["deck"] for o in out):
            continue
        ref = m.get("mini")
        out.append({"deck": m["deck"], "nombre": _texto(m.get("nombre")),
                    "mini": ref if isinstance(ref, str) and MINI_REF.fullmatch(ref) else None})
    return out[:MINIS_MAX]


def _muestras(cruda: Any) -> list[dict[str, Any]]:
    """0.116: previsualizaciones en movimiento: 16 imágenes de 256×144 en una tira de 4×4, a 160 ms. `antes` = cuántas de
    las primeras van sin el efecto. `ref` None = aún no está; con `falla`, no va a estar."""
    out: list[dict[str, Any]] = []
    for m in cruda if isinstance(cruda, list) else []:
        # la página solo sabe mover esta forma: con otra, mejor nada que una imagen descuadrada
        if not isinstance(m, dict) or (m.get("n"), m.get("col"), m.get("ms")) != (16, 4, 160) or not _texto(m.get("titulo")):
            continue
        ref = m.get("ref")
        out.append({"titulo": _texto(m.get("titulo"), OPCION_MAX), "ref": ref if isinstance(ref, str) and MUESTRA_REF.fullmatch(ref) else None,
                    "falla": m.get("falla") is True, "antes": 4 if m.get("antes") == 4 else 0})
    return out[:MUESTRAS_MAX]


def muestra(ref: Any) -> dict[str, Any]:
    """La tira de una previsualización, como `mini`."""
    return _imagen("/muestra/", MUESTRA_REF, ref, MUESTRA_BYTES)


def mini(ref: Any) -> dict[str, Any]:
    """La miniatura de un visual, en JPEG y base64. Sin ella (o con Milkilla cerrada) no es un error: {"jpg": None}."""
    return _imagen("/mini/", MINI_REF, ref, MINI_BYTES)


def _imagen(ruta: str, forma: re.Pattern[str], ref: Any, tope: int) -> dict[str, Any]:
    if not isinstance(ref, str) or not forma.fullmatch(ref):
        raise ValueError("No entiendo qué imagen")
    try:
        jpg = _pedir(ruta + ref, leer=tope * 4 // 3 + 4000).get("jpg")
        datos = base64.b64decode(jpg, validate=True) if isinstance(jpg, str) else b""
    except (Cerrada, Rechazo, binascii.Error, ValueError):
        return {"ok": True, "jpg": None}
    return {"ok": True, "jpg": jpg if datos[:3] == b"\xff\xd8\xff" and len(datos) <= tope else None}


_eventos: dict[str, dict[str, Any]] = {}   # id -> {"tipo", "etiquetas": {limpia: la de Milkilla}}; los últimos vistos


def _evento(crudo: Any) -> dict[str, Any] | None:
    """Un evento de /estado con la forma esperada, o None. Solo pasan los que se pueden juzgar."""
    if not isinstance(crudo, dict) or crudo.get("juzgable") is not True:
        return None
    eid, tipo = crudo.get("id"), crudo.get("tipo")
    if not isinstance(eid, str) or not _id_valido(eid) or not isinstance(tipo, str) or tipo not in TIPOS_EVENTO:
        return None
    etiquetas: dict[str, str] = {}
    lista = crudo.get("etiquetas")
    for etiqueta in lista if isinstance(lista, list) else []:
        limpia = _texto(etiqueta, ETIQUETA_EVENTO)
        if limpia and limpia not in etiquetas and len(etiquetas) < ETIQUETAS_MAX:
            etiquetas[limpia] = etiqueta
    juicio = crudo.get("juicio")
    if tipo == "mood":
        juicio = juicio if isinstance(juicio, str) and juicio in ("ok", "reves") else None
    else:
        juicio = juicio if isinstance(juicio, int) and not isinstance(juicio, bool) and 1 <= juicio <= 5 else None
    with _vistas_lock:
        _eventos.pop(eid, None)
        _eventos[eid] = {"tipo": tipo, "etiquetas": etiquetas}
        while len(_eventos) > EVENTOS_MAX * 4:
            del _eventos[next(iter(_eventos))]
    return {"id": eid, "tipo": tipo, "titulo": _texto(crudo.get("titulo"), 40) or tipo.upper(),
            "texto": _texto(crudo.get("texto"), PREGUNTA_MAX), "pregunta": _texto(crudo.get("pregunta"), PREGUNTA_MAX),
            "hace": int(_numero(crudo.get("hace"), HACE_S_MAX) or 0), "sonando": crudo.get("sonando") is True,
            "etiquetas": list(etiquetas), "juicio": juicio}


def _fijos(valor: Any, de: Any = EFECTOS) -> list[str]:
    """Los efectos fijos que dice Milkilla, solo los conocidos y en el orden de siempre."""
    return [e for e in de if isinstance(valor, list) and e in valor]


def _numero(valor: Any, tope: float) -> float | None:
    """Un número de 0 a `tope`, o None si no es un número (true/false y NaN no lo son)."""
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or valor != valor:
        return None
    return float(max(0.0, min(tope, valor)))


def _id_valido(pid: Any) -> bool:
    if isinstance(pid, bool):
        return False
    if isinstance(pid, int):
        return abs(pid) < 2 ** 53  # el móvil (JavaScript) no distingue enteros más grandes
    return isinstance(pid, str) and 0 < len(pid) <= ID_MAX and pid.isprintable() and pid == pid.strip()


def _queda(hasta: Any) -> int:
    """Segundos de silencio que quedan. Milkilla puede mandar lo que falta o la hora en que acaba (reloj de este PC)."""
    valor = _numero(hasta, 1e14)
    if valor is None:
        return 0
    if valor > 1e11:      # hora en milisegundos
        valor = valor / 1000 - time.time()
    elif valor > 1e8:     # hora en segundos
        valor = valor - time.time()
    return int(max(0, min(HACE_S_MAX, valor)))


_vistas: dict[str, dict[str, Any]] = {}   # clave del id -> {"pregunta": la limpia, "etiquetas": {limpia: la de Milkilla}}
_vistas_lock = threading.Lock()


def _clave(pid: Any) -> str:
    return json.dumps(pid, ensure_ascii=False)


_pendientes: dict[str, dict[str, Any]] = {}   # 0.114: como _vistas, para las que se contestan luego


def _pregunta(cruda: Any, luego: bool = False) -> dict[str, Any] | None:
    """La pregunta de /estado con la forma esperada, o None (y entonces el móvil no enseña tarjeta).
    Con `luego`, una de /pendientes: sin «caduca», con «cuando» y «cancion», y sin «cambialo»."""
    if not isinstance(cruda, dict):
        return None
    pid, tipo = cruda.get("id"), cruda.get("tipo")
    texto = _texto(cruda.get("texto"), PREGUNTA_MAX)
    caduca = _numero(cruda.get("caduca"), CADUCA_MAX)
    if not _id_valido(pid) or not isinstance(tipo, str) or tipo not in TIPOS or not texto or not (caduca or luego):
        return None
    etiquetas: dict[str, str] = {}
    lista = cruda.get("etiquetas")
    for etiqueta in lista if isinstance(lista, list) else []:
        limpia = _texto(etiqueta, ETIQUETA_MAX)
        if limpia and limpia not in etiquetas and len(etiquetas) < ETIQUETAS_MAX:
            etiquetas[limpia] = etiqueta
    out: dict[str, Any] = {"id": pid, "tipo": tipo, "texto": texto, "sobre": _texto(cruda.get("sobre"), SOBRE_MAX),
                           "hace": round(_numero(cruda.get("hace"), HACE_S_MAX) or 0, 1), "caduca": round(caduca or 0, 1),
                           "etiquetas": list(etiquetas), "cambialo": cruda.get("cambialo") is True}
    opciones: dict[str, str] = {}
    if tipo == "opcion":
        lista = cruda.get("opciones")
        for opcion in lista if isinstance(lista, list) else []:
            limpia = _texto(opcion, OPCION_MAX)
            if limpia and limpia not in opciones:
                opciones[limpia] = opcion
        if not 2 <= len(opciones) <= OPCIONES_MAX:
            return None
        out.update(opciones=list(opciones), etiquetas=[], cambialo=False)
        etiquetas = {}
    if tipo == "deslizador":
        f = cruda.get("fader")
        v = _fader_v(f.get("v")) if isinstance(f, dict) else None
        if v is None or not _mando_id(f.get("id")):
            return None
        out.update(etiquetas=[], cambialo=False,
                   fader={"id": f["id"], "menos": _texto(f.get("menos"), MANDO_MAX) or "Menos",
                          "mas": _texto(f.get("mas"), MANDO_MAX) or "Más", "v": v, "neutro": _fader_v(f.get("neutro"))})
        etiquetas = {}
    if tipo == "cancion" and _texto(cruda.get("mood")):
        out["mood"] = _texto(cruda.get("mood"))
    if _minis(cruda.get("minis")):
        out["minis"] = _minis(cruda.get("minis"))
    if _muestras(cruda.get("muestras")):
        out["muestras"] = _muestras(cruda.get("muestras"))
    if luego:
        out.update(cambialo=False, cuando=_texto(cruda.get("cuando"), 20), cancion=_texto(cruda.get("cancion"), 80))
        del out["caduca"], out["hace"]
    vistas, tope = (_pendientes, PENDIENTES_MAX * 2) if luego else (_vistas, RECUERDA)
    with _vistas_lock:
        vistas.pop(_clave(pid), None)
        vistas[_clave(pid)] = {"pregunta": out, "etiquetas": etiquetas, "opciones": opciones}
        while len(vistas) > tope:
            del vistas[next(iter(vistas))]
    return out


def _vista(pid: Any) -> dict[str, Any] | None:
    with _vistas_lock:
        return _vistas.get(_clave(pid)) or _pendientes.get(_clave(pid))


def estado() -> dict[str, Any]:
    """Qué suena y qué visuales hay. Con Milkilla cerrada no es un error: {"abierta": False}."""
    try:
        return {**_limpiar(_pedir("/estado")), "abierta": True}
    except (Cerrada, ValueError):
        return {"abierta": False}


def mood_contrario(mood: Any) -> str:
    """Lo que se le pide a Milkilla con «Mood al revés»: si el mood empieza por «oscura», luminosa; si no, oscura."""
    return "luminosa" if _texto(mood).lower().startswith("oscura") else "oscura"


def reportar(body: dict[str, Any]) -> dict[str, Any]:
    """{"que": uno de REPORTES, "hace": ms desde que se pulsó, "nota": texto}."""
    que = body.get("que")
    if que == MOOD_REVES:
        # Se lee ahora, no con lo que el móvil vio hace unos segundos: dos toques seguidos van y vuelven.
        try:
            ahora = _limpiar(_pedir("/estado"))
        except Cerrada as exc:
            raise ValueError(str(exc)) from exc
        if "mood" not in ahora:
            raise ValueError("Esta Milkilla no dice el mood (hace falta la t139 o posterior)")
        que = mood_contrario(ahora["mood"])
    if not isinstance(que, str) or que not in REPORTES:
        raise ValueError("No conozco ese reporte")
    hace = body.get("hace", 0)
    if isinstance(hace, bool) or not isinstance(hace, (int, float)) or hace != hace:
        hace = 0
    nota = body.get("nota", "")
    nota = " ".join(nota.split())[:NOTA_MAX] if isinstance(nota, str) else ""
    if que == "nota" and not nota:
        raise ValueError("Escribe algo en la nota")
    try:
        out = _pedir("/reporte", {"que": que, "hace": int(max(0, min(HACE_MAX, hace))), "nota": nota})
    except Cerrada as exc:
        raise ValueError(str(exc)) from exc
    return {"ok": True, "detail": str(out.get("dicho") or "Apuntado")[:200]}


def responder(r: Any) -> dict[str, Any]:
    """La respuesta del móvil a una pregunta: {id, estrellas, saltada, etiquetas, mood, tarda, cambialo}, o
    {id, opcion, saltada, tarda} si es de opciones, o {id, valor, saltada, tarda} si es de deslizador (0.114).

    Devuelve {"pregunta": "ok" | "caducada" | "contestada" | "sin_ruta"}: con las tres últimas el móvil quita
    la tarjeta sin dar error (y con «sin_ruta», Milkilla anterior a la t141, tampoco enseña el interruptor)."""
    if not isinstance(r, dict) or not _id_valido(r.get("id")):
        raise ValueError("No entiendo la respuesta")
    pid = r["id"]
    vista = _vista(pid)
    if vista is None:
        estado()  # LaZoo se acaba de abrir, o la pregunta es de hace mucho: se mira qué pregunta hay ahora
        vista = _vista(pid)
    if vista is None and r.get("luego") is True:
        pedir("pendientes")
        vista = _vista(pid)
    if vista is None:
        return {"ok": True, "pregunta": "caducada"}
    pregunta = vista["pregunta"]
    saltada, cambialo = r.get("saltada", False), r.get("cambialo", False)
    estrellas, mood, etiquetas = r.get("estrellas"), r.get("mood"), r.get("etiquetas", [])
    if not isinstance(saltada, bool) or not isinstance(cambialo, bool):
        raise ValueError("No entiendo la respuesta")
    if estrellas is not None and (isinstance(estrellas, bool) or not isinstance(estrellas, int) or not 1 <= estrellas <= 5):
        raise ValueError("Las estrellas van de 1 a 5")
    if not isinstance(etiquetas, list) or len(etiquetas) > ELEGIDAS_MAX:
        raise ValueError(f"Como mucho {ELEGIDAS_MAX} etiquetas")
    if len(set(map(str, etiquetas))) != len(etiquetas) or any(not isinstance(e, str) or e not in vista["etiquetas"] for e in etiquetas):
        raise ValueError("Esa etiqueta no es de esta pregunta")
    if mood is not None and (not isinstance(mood, str) or mood not in ("ok", "reves") or pregunta["tipo"] != "cancion"):
        raise ValueError("No entiendo lo del mood")
    opcion = r.get("opcion")
    if pregunta["tipo"] == "opcion":
        if estrellas is not None or etiquetas or mood is not None or cambialo:
            raise ValueError("Esta pregunta se contesta con una opción")
        if not saltada and (not isinstance(opcion, str) or opcion not in vista["opciones"]):
            raise ValueError("Elige una opción o pulsa «Saltar»")
    elif opcion is not None:
        raise ValueError("Esta pregunta no tiene opciones")
    valor = r.get("valor")
    if pregunta["tipo"] == "deslizador":
        if estrellas is not None or etiquetas or mood is not None or cambialo:
            raise ValueError("Esta pregunta se contesta con el deslizador")
        if not saltada and not _entero(valor, 0, FADER_TOPE):
            raise ValueError("Mueve el deslizador o pulsa «Saltar»")
    elif valor is not None:
        raise ValueError("Esta pregunta no tiene deslizador")
    if saltada:
        estrellas, etiquetas, mood, cambialo, opcion, valor = None, [], None, False, None, None
    elif opcion is not None or valor is not None:
        pass
    elif estrellas is None and not etiquetas and mood is None:
        raise ValueError("Elige algo o pulsa «Saltar»")
    if cambialo and not (pregunta["cambialo"] and estrellas in (1, 2)):
        raise ValueError("«Cámbialo» es solo para 1 o 2 estrellas, cuando Milkilla lo ofrece")
    tarda = _numero(r.get("tarda"), TARDA_MAX) or 0
    cuerpo = {"id": pid, "estrellas": estrellas, "saltada": saltada, "etiquetas": [vista["etiquetas"][e] for e in etiquetas],
              "mood": mood, "tarda": int(tarda), "cambialo": cambialo}
    if opcion is not None:
        cuerpo["opcion"] = vista["opciones"][opcion]
    if valor is not None:
        cuerpo["valor"] = valor
    try:
        out = _pedir("/respuesta", cuerpo)
    except Rechazo as exc:
        if exc.code == 409:
            return {"ok": True, "pregunta": "contestada"}
        if exc.code == 404:
            return {"ok": True, "pregunta": "sin_ruta" if exc.error == SIN_RUTA else "caducada"}
        raise
    except Cerrada as exc:
        raise ValueError(str(exc)) from exc
    return {"ok": True, "pregunta": "ok", "detail": str(out.get("dicho") or "Apuntado")[:200]}


def preguntas(modo: Any) -> dict[str, Any]:
    """El interruptor «Preguntas: sí / no / silencio 10 min»."""
    if not isinstance(modo, str) or modo not in MODOS:
        raise ValueError("No conozco ese modo de preguntas")
    try:
        out = _pedir("/preguntas", {"modo": modo})
    except Rechazo as exc:
        if exc.code == 404:
            return {"ok": True, "sin_ruta": True}  # Milkilla anterior a la t141
        raise
    except Cerrada as exc:
        raise ValueError(str(exc)) from exc
    dicho = {"si": "Milkilla te preguntará", "no": "Milkilla no preguntará", "silencio": "Preguntas en silencio 10 minutos"}[modo]
    return {"ok": True, "preguntas": modo, "detail": str(out.get("dicho") or dicho)[:200]}


# ---- 0.105: pastilla v2 ----

def _uid(valor: Any) -> str:
    if not isinstance(valor, str) or not 0 < len(valor) <= UID_MAX or not valor.isascii() or not valor.replace("-", "").isalnum():
        raise ValueError("No entiendo el identificador")
    return valor


def _largo(valor: Any, tope: int, que: str, vacio: bool = True) -> str:
    """Un texto de `tope` letras como mucho. No se recorta a escondidas: si se pasa, se dice."""
    if valor is None:
        valor = ""
    if not isinstance(valor, str):
        raise ValueError(f"{que}: no es un texto")
    valor = valor.strip()
    if len(valor) > tope:
        raise ValueError(f"{que}: {tope} caracteres como mucho")
    if not valor and not vacio:
        raise ValueError(f"{que}: escribe algo")
    return valor


def _pendiente(exc: Exception) -> bool:
    """¿Vale la pena guardarlo en el móvil y reintentar? Milkilla cerrada u ocupada: sí. Un «no lo entiendo»: no."""
    return isinstance(exc, Cerrada) or (isinstance(exc, Rechazo) and exc.code >= 500)


def juzgar(e: Any) -> dict[str, Any]:
    """El juicio de un evento de «Acaba de pasar». Devuelve {"evento": "ok" | "no_esta" | "sin_ruta"}."""
    if not isinstance(e, dict) or not isinstance(e.get("id"), str) or not _id_valido(e["id"]):
        raise ValueError("No entiendo el juicio")
    eid = e["id"]
    with _vistas_lock:
        visto = _eventos.get(eid)
    tarda = int(_numero(e.get("tarda"), TARDA_MAX) or 0)
    if "mood" in e and e["mood"] is not None:
        if not isinstance(e["mood"], str) or e["mood"] not in ("ok", "reves") or (visto and visto["tipo"] != "mood"):
            raise ValueError("No entiendo lo del mood")
        cuerpo: dict[str, Any] = {"id": eid, "mood": e["mood"], "tarda": tarda}
    else:
        estrellas, etiquetas, cambialo = e.get("estrellas"), e.get("etiquetas", []), e.get("cambialo", False)
        if isinstance(estrellas, bool) or not isinstance(estrellas, int) or not 1 <= estrellas <= 5:
            raise ValueError("Las estrellas van de 1 a 5")
        if not isinstance(cambialo, bool):
            raise ValueError("No entiendo el juicio")
        if not isinstance(etiquetas, list) or len(etiquetas) > ELEGIDAS_MAX or len(set(map(str, etiquetas))) != len(etiquetas):
            raise ValueError(f"Como mucho {ELEGIDAS_MAX} etiquetas")
        if any(not isinstance(t, str) or not t or len(t) > ETIQUETA_EVENTO for t in etiquetas):
            raise ValueError(f"Cada etiqueta, {ETIQUETA_EVENTO} caracteres como mucho")
        if visto and any(t not in visto["etiquetas"] for t in etiquetas):
            raise ValueError("Esa etiqueta no es de este evento")
        if visto and visto["tipo"] == "mood":
            raise ValueError("El mood se juzga con «Acertó» o «Era al revés»")
        if cambialo and estrellas > 2:
            raise ValueError("«Cámbialo» es solo para 1 o 2 estrellas")
        cuerpo = {"id": eid, "estrellas": estrellas,
                  "etiquetas": [visto["etiquetas"][t] if visto else t for t in etiquetas],
                  "nota": _largo(e.get("nota"), NOTA_EVENTO, "La nota"), "cambialo": cambialo, "tarda": tarda}
    try:
        out = _pedir("/evento", cuerpo)
    except Rechazo as exc:
        if exc.code == 404:
            return {"ok": True, "evento": "sin_ruta" if exc.error == SIN_RUTA else "no_esta"}
        raise
    except Cerrada as exc:
        raise ValueError(str(exc)) from exc
    return {"ok": True, "evento": "ok", "detail": str(out.get("dicho") or "Guardado")[:200]}


_por_reporte: dict[str, bool] = {}   # uids ya mandados por la alternativa (/reporte), para no duplicarlos


def _ya_por_reporte(uid: str) -> bool:
    with _vistas_lock:
        if uid in _por_reporte:
            return True
        _por_reporte[uid] = True
        while len(_por_reporte) > 400:
            del _por_reporte[next(iter(_por_reporte))]
        return False


def _olvidar_reporte(uid: str) -> None:
    with _vistas_lock:
        _por_reporte.pop(uid, None)


def _alternativa(uid: str, texto: str, hace: int) -> dict[str, Any]:
    """Milkilla anterior a la t141: la nota va por /reporte, cortada a 500. Un uid repetido no se manda dos veces."""
    if _ya_por_reporte(uid):
        return {"ok": True, "via": "reporte", "repetida": True}
    try:
        _pedir("/reporte", {"que": "nota", "hace": hace, "nota": texto[:NOTA_MAX]})
    except Exception:
        _olvidar_reporte(uid)
        raise
    return {"ok": True, "via": "reporte", "cortada": len(texto) > NOTA_MAX}


def nota_claude(n: Any) -> dict[str, Any]:
    """Nota para Claude. Con Milkilla cerrada u ocupada devuelve {"pendiente": True}: el móvil la guarda y reintenta."""
    if not isinstance(n, dict):
        raise ValueError("No entiendo la nota")
    uid = _uid(n.get("uid"))
    texto = _largo(n.get("texto"), NOTA_CLAUDE, "La nota", vacio=False)
    sobre, evento, atajos = n.get("sobre", "momento"), n.get("evento"), n.get("atajos", [])
    if not isinstance(sobre, str) or sobre not in SOBRE:
        raise ValueError("No sé sobre qué es la nota")
    if evento is not None and (not isinstance(evento, str) or not _id_valido(evento)):
        raise ValueError("No entiendo el evento de la nota")
    if not isinstance(atajos, list) or len(atajos) > ATAJOS_MAX or any(not isinstance(a, str) or not 0 < len(a) <= ETIQUETA_EVENTO for a in atajos):
        raise ValueError("No entiendo los atajos")
    hace = int(_numero(n.get("hace"), 7 * 86400 * 1000) or 0)
    try:
        try:
            out = _pedir("/nota", {"uid": uid, "texto": texto, "sobre": sobre, "evento": evento if sobre == "evento" else None,
                                   "atajos": atajos, "hace": hace})
        except Rechazo as exc:
            if exc.code != 404 or exc.error != SIN_RUTA:
                raise
            return _alternativa(uid, f"[{sobre}] {texto}", min(hace, HACE_MAX))
    except (Cerrada, Rechazo) as exc:
        if _pendiente(exc):
            return {"ok": False, "pendiente": True}
        raise ValueError(str(exc)) from exc
    cuantas = out.get("n")
    return {"ok": True, "via": "nota", "n": cuantas if isinstance(cuantas, int) and not isinstance(cuantas, bool) else None}


def reporte_sesion(r: Any) -> dict[str, Any]:
    """Reporte de la sesión. Se puede mandar varias veces: cuenta el último."""
    if not isinstance(r, dict):
        raise ValueError("No entiendo el reporte")
    uid, estrellas = _uid(r.get("uid")), r.get("estrellas")
    if isinstance(estrellas, bool) or not isinstance(estrellas, int) or not 1 <= estrellas <= 5:
        raise ValueError("Las estrellas van de 1 a 5")
    grupos = {}
    for clave in ("mejor", "peor"):
        lista = r.get(clave, [])
        if not isinstance(lista, list) or len(set(map(str, lista))) != len(lista) or any(t not in TEMAS for t in lista):
            raise ValueError("No conozco ese tema del reporte")
        grupos[clave] = lista
    probar = _largo(r.get("probar"), PROBAR_MAX, "«Para la próxima»")
    nota = _largo(r.get("nota"), NOTA_REPORTE, "La nota libre")
    try:
        try:
            _pedir("/reporte-sesion", {"uid": uid, "estrellas": estrellas, **grupos, "probar": probar, "nota": nota})
        except Rechazo as exc:
            if exc.code != 404 or exc.error != SIN_RUTA:
                raise
            _olvidar_reporte(uid)  # el reporte sí se puede repetir: cuenta el último
            partes = [f"{estrellas}★", "mejor: " + (", ".join(grupos["mejor"]) or "—"), "peor: " + (", ".join(grupos["peor"]) or "—"),
                      "probar: " + (probar or "—"), "nota: " + (nota or "—")]
            return _alternativa(uid, "[REPORTE] " + " · ".join(partes), 0)
    except (Cerrada, Rechazo) as exc:
        if _pendiente(exc):
            return {"ok": False, "pendiente": True}
        raise ValueError(str(exc)) from exc
    return {"ok": True, "via": "reporte-sesion"}


def _par(valor: Any, a: str, b: str) -> dict[str, int] | None:
    if not isinstance(valor, dict):
        return None
    x, y = _numero(valor.get(a), 1e6), _numero(valor.get(b), 1e6)
    return None if x is None or y is None else {a: int(x), b: int(y)}


def pedir(que: Any) -> dict[str, Any]:
    """Lo que la pastilla lee aparte de /estado: las notas de la sesión, el resumen y las preguntas pendientes. Sin esas rutas: {"sin_ruta": True}."""
    if que not in ("notas", "resumen", "pendientes"):
        raise ValueError("No sé qué me pides")
    try:
        out = _pedir("/" + que)
    except Rechazo as exc:
        if exc.code == 404:
            return {"ok": True, "sin_ruta": True}
        raise
    except Cerrada:
        return {"ok": False, "cerrada": True}
    if que == "pendientes":
        lista = out.get("pendientes") if isinstance(out.get("pendientes"), list) else []
        return {"ok": True, "pendientes": [p for p in (_pregunta(c, luego=True) for c in lista[:PENDIENTES_MAX]) if p]}
    if que == "notas":
        lista = out.get("notas") if isinstance(out.get("notas"), list) else []
        return {"ok": True, "notas": [{"uid": _texto(n.get("uid"), UID_MAX), "hora": _texto(n.get("hora"), 12),
                                       "sobre": _texto(n.get("sobre"), 12), "cancion": _texto(n.get("cancion"), 80),
                                       "texto": _texto(n.get("texto"), NOTA_CLAUDE)}
                                      for n in lista[-50:] if isinstance(n, dict) and _texto(n.get("texto"))]}
    res: dict[str, Any] = {"sesion": _texto(out.get("sesion"), UID_MAX), "desde": _texto(out.get("desde"), 20),
                           "hasta": _texto(out.get("hasta"), 20)}
    for clave in ("minutos", "emergencias", "notas", "canciones"):
        valor = _numero(out.get(clave), 1e6)
        if valor is not None:
            res[clave] = int(valor)
    for clave, a, b in (("votos", "si", "no"), ("rutas", "si", "total"), ("partir", "si", "total"), ("cargas", "tapadas", "total")):
        par = _par(out.get(clave), a, b)
        if par:
            res[clave] = par
    return {"ok": True, "resumen": res}


def efecto(e: Any) -> dict[str, Any]:
    """0.106: un efecto desde el móvil. {"fx": uno de EFECTOS, "fijar": bool} lo pone (un toque, o fijo);
    {"fx": …, "quita": True} quita uno fijo; {"fuera": True} quita todos los fijos."""
    if not isinstance(e, dict):
        raise ValueError("No entiendo el efecto")
    fuera, quita, fijar = e.get("fuera", False), e.get("quita", False), e.get("fijar", False)
    if not all(isinstance(x, bool) for x in (fuera, quita, fijar)):
        raise ValueError("No entiendo el efecto")
    if fuera:
        cuerpo: dict[str, Any] = {"que": "efectos_fuera"}
    else:
        fx = e.get("fx")
        if not isinstance(fx, str) or fx not in EFECTOS:
            raise ValueError("No conozco ese efecto")
        if quita and fijar:
            raise ValueError("O se fija o se quita, no las dos cosas")
        cuerpo = {"que": "efecto_quita" if quita else "efecto", "fx": fx, "fijar": fijar}
    try:
        out = _pedir("/reporte", cuerpo)
    except Cerrada as exc:
        raise ValueError(str(exc)) from exc
    dicho = _texto(out.get("dicho"), 200)
    if dicho.lower().startswith("no conozco"):  # una Milkilla anterior a la t143 contesta eso a un reporte que no tiene
        raise ValueError("Esta Milkilla no tiene efectos desde el móvil (hace falta la t143 o posterior)")
    return {"ok": True, "detail": dicho or "Hecho", "efectosFijos": _fijos(out.get("fijos"))}


def _entero(valor: Any, a: int, b: int) -> bool:
    return isinstance(valor, int) and not isinstance(valor, bool) and a <= valor <= b


def _mandar(ruta: str, cuerpo: dict[str, Any]) -> dict[str, Any]:
    """Una orden del mando de reporte. Una Milkilla que no tiene la ruta lo dice claro."""
    try:
        return _pedir(ruta, cuerpo)
    except Rechazo as exc:
        if exc.code == 404 and exc.error == SIN_RUTA:
            raise ValueError("Esta Milkilla no tiene el mando del móvil (hace falta la t155 o posterior)") from exc
        raise
    except Cerrada as exc:
        raise ValueError(str(exc)) from exc


def eje(e: Any) -> dict[str, Any]:
    """0.114: «más» o «menos» de algo: {id, v de -100 a 100, hace ms}. Se manda una vez, al soltar."""
    if not isinstance(e, dict) or not _mando_id(e.get("id")):
        raise ValueError("No conozco ese mando")
    v = e.get("v")
    if not _entero(v, -100, 100) or abs(v) < EJE_MINIMO:
        raise ValueError("Desliza un poco más")
    out = _mandar("/eje", {"id": e["id"], "v": v, "hace": int(_numero(e.get("hace"), HACE_MAX) or 0)})
    return {"ok": True, "detail": _texto(out.get("dicho"), 200) or "Apuntado"}


def fader(f: Any) -> dict[str, Any]:
    """0.114: mueve un fader de Milkilla: {id, v de 0 a 127, fin}. {"fader": "no", "motivo"} si ahora no se puede."""
    if not isinstance(f, dict) or not _mando_id(f.get("id")) or not _entero(f.get("v"), 0, FADER_TOPE) \
            or not isinstance(f.get("fin", False), bool):
        raise ValueError("No entiendo ese fader")
    try:
        _mandar("/fader", {"id": f["id"], "v": f["v"], "fin": f.get("fin", False)})
    except Rechazo as exc:
        if exc.code == 409:
            return {"ok": True, "fader": "no", "motivo": exc.motivo or "Ahora no se puede mover"}
        raise
    return {"ok": True, "fader": "ok"}


def probando(si: Any) -> dict[str, Any]:
    """0.114: «Estoy probando»: lo que cambie no cuenta como rechazo. Milkilla lo apaga sola a los 10 minutos."""
    if not isinstance(si, bool):
        raise ValueError("Es sí o no")
    modo = _mandar("/probando", {"si": si}).get("probando")
    return {"ok": True, "probando": modo if isinstance(modo, str) and modo in PROBANDO else ("tu" if si else "no")}


def hacer(body: dict[str, Any]) -> dict[str, Any]:
    if "eje" in body:
        return eje(body["eje"])
    if "fader" in body:
        return fader(body["fader"])
    if "probando" in body:
        return probando(body["probando"])
    if "efecto" in body:
        return efecto(body["efecto"])
    if "evento" in body:
        return juzgar(body["evento"])
    if "nota_claude" in body:
        return nota_claude(body["nota_claude"])
    if "reporte_sesion" in body:
        return reporte_sesion(body["reporte_sesion"])
    if "mini" in body:
        return mini(body["mini"])
    if "muestra" in body:
        return muestra(body["muestra"])
    if "pide" in body:
        return pedir(body["pide"])
    if "respuesta" in body:
        return responder(body["respuesta"])
    if "preguntas" in body:
        return preguntas(body["preguntas"])
    return reportar(body) if "que" in body else estado()


class _Vigia:
    """¿Está Milkilla abierta? En Windows, llamar a un puerto cerrado tarda unos 2 s: se mira en un hilo aparte
    y /api/status nunca espera."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._viva = False
        self._at = 0.0
        self._mirando = False

    def viva(self) -> bool:
        with self._lock:
            if not self._mirando and time.monotonic() - self._at > CADA:
                self._mirando = True
                threading.Thread(target=self._mirar, name="lazo-milkilla", daemon=True).start()
            return self._viva

    def _mirar(self) -> None:
        viva = False
        try:
            viva = bool(estado().get("abierta"))
        finally:
            with self._lock:
                self._viva, self._at, self._mirando = viva, time.monotonic(), False


VIGIA = _Vigia()
