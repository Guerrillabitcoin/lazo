"""LaZoo 0.88–0.99: reportar tramos a SponsorBlock, ver el usuario público,
comprobar si un envío aparece en la base oficial y poder quitarlo.

El caso habitual son vídeos (a menudo en español) con pocos reportes o ninguno:
lo primero es «Reportar» (inicio, atrás 5 s, fin, tipo y confirmar). Las marcas
de reportes populares solo se enseñan si las hay, como ayuda para no duplicar.

Desde 0.99, un tramo que segmentInfo sigue devolviendo pero con votos ≤ -2
(o hidden / shadowHidden) se trata como ya retirado. «Revisar base online»
consulta los vídeos que este PC conoce (historial de reportes y de saltos)
y lista los tramos tuyos que siguen en la base, aunque no estén en el historial
local de ese PC.

El identificador local de SponsorBlock se guarda solo en este PC y no sale en
la interfaz, los registros ni las respuestas de la API de LaZoo. La ficha
pública (huella, enlace a sb.ltn.fi, nombre y cifras) sí puede enseñarse.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

import patrocinios as P

API_ENVIAR = "https://sponsor.ajay.app/api/skipSegments"
API_INFO_TRAMO = "https://sponsor.ajay.app/api/segmentInfo"
API_BUSCAR = "https://sponsor.ajay.app/api/searchSegments"
API_VOTAR = "https://sponsor.ajay.app/api/voteOnSponsorTime"
API_INFO = "https://sponsor.ajay.app/api/userInfo"
API_GET_NOMBRE = "https://sponsor.ajay.app/api/getUsername"
API_SET_NOMBRE = "https://sponsor.ajay.app/api/setUsername"
FICHA_BASE = "https://sb.ltn.fi/userid/"
FICHA_NOMBRE_BASE = "https://sb.ltn.fi/username/"
FICHA_VIDEO_BASE = "https://sb.ltn.fi/video/"
HASH_VECES = 5000
NOMBRE_MIN = 2
NOMBRE_MAX = 32
AVISO_FICHA = ("Para que tu ficha salga en la web, reporta al menos un tramo. "
               "La web puede tardar un rato en enterarse.")


def _agente() -> str:
    try:
        v = (Path(__file__).resolve().parent / "VERSION.txt").read_text(encoding="utf-8").strip().splitlines()[0].strip()
        if v:
            return "LaZoo/" + v
    except OSError:
        pass
    return "LaZoo/0.99"


AGENTE = _agente()
USER_ID_LEN = 36
CERCA = 3.0          # s: un reporte existente cuya entrada está cerca
REBOBINAR = 5.0
MIN_TRAMO = 1.0
MARGEN_COMPROBAR = 0.5  # s: casar inicio/fin con la base si no hay UUID
MAX_HIST = 200
MIN_ENTRE_ENVIOS = 2.0
ESTADO_ENVIADO = "enviado"
ESTADO_SIN_CONFIRMAR = "sin_confirmar"
ESTADO_EN_BASE = "en_base"
ESTADO_AUN_NO = "aun_no"
ESTADO_ERROR = "error"
ESTADO_PEDIDO_QUITAR = "pedido_quitar"
ESTADO_QUITADO = "quitado"
ESTADOS_TEXTO = {
    ESTADO_ENVIADO: "Enviado",
    ESTADO_SIN_CONFIRMAR: "Enviado sin confirmar",
    ESTADO_EN_BASE: "En la base",
    ESTADO_AUN_NO: "Aún no aparece",
    ESTADO_ERROR: "No se pudo comprobar",
    ESTADO_PEDIDO_QUITAR: "Pedido de quitar enviado",
    ESTADO_QUITADO: "Quitado de la base",
}
# Estados que aún se enseñan en «Tus reportes» (quitado se oculta tras contrastar la base).
ESTADOS_VISIBLES = {
    ESTADO_ENVIADO, ESTADO_SIN_CONFIRMAR, ESTADO_EN_BASE,
    ESTADO_AUN_NO, ESTADO_ERROR, ESTADO_PEDIDO_QUITAR,
}
ESTADOS_CON_QUITAR = {ESTADO_ENVIADO, ESTADO_EN_BASE, ESTADO_PEDIDO_QUITAR}
AVISO_ENVIADO = "Enviado a SponsorBlock. Gracias."
AVISO_SIN_CONFIRMAR = ("Se envió, pero SponsorBlock no confirmó el tramo. "
                       "Pulsa «Comprobar» en un momento.")
AVISO_QUITAR_OK = "Quitado de la base de SponsorBlock."
AVISO_QUITAR_PEDIDO = ("Pedido de quitar enviado. Aún aparece; "
                       "la web pública puede tardar más.")
AVISO_QUITAR_VIP = ("Pedido enviado. Un VIP bloqueó este tramo; "
                    "puede que no se quite.")
AVISO_QUITAR_YA = "Ya no estaba en la base. Lo quito de la lista."
AVISO_QUITAR_RETIRADO = ("Ya estaba retirado (votos bajos u oculto). "
                         "Lo quito de la lista.")
AVISO_QUITAR_RED = ("Pedido de quitar enviado. "
                    "No pude comprobar si ya desapareció.")
AVISO_REVISAR_OK = "Revisión hecha con los vídeos que este PC conoce."
AVISO_REVISAR_VACIO = ("No encontré tramos tuyos en los vídeos que este PC "
                       "conoce. Solo se revisan esos; no es la lista completa "
                       "de la web pública.")
AVISO_REVISAR_RED = "No se pudo revisar la base online. Prueba otra vez."
AVISO_ONLINE_NOTA = ("La página pública puede seguir listando tramos ya "
                     "retirados (votos ≤ -2).")
AVISOS_COMPROBAR = {
    ESTADO_EN_BASE: "Este tramo ya aparece en la base de SponsorBlock.",
    ESTADO_AUN_NO: "Aún no aparece en la base. La web pública puede tardar más.",
    ESTADO_ERROR: "No se pudo comprobar. Prueba otra vez en un momento.",
    ESTADO_SIN_CONFIRMAR: AVISO_SIN_CONFIRMAR,
    ESTADO_QUITADO: AVISO_QUITAR_OK,
    ESTADO_PEDIDO_QUITAR: AVISO_QUITAR_PEDIDO,
}
PREGUNTA_S = 25.0    # «¿Estaba bien?» tras un salto automático
ARCHIVO = "reportes.json"


def nuevo_user_id() -> str:
    """Cadena aleatoria de 36 caracteres, como pide SponsorBlock (≥ 32)."""
    return secrets.token_hex(USER_ID_LEN // 2)


def fmt_minutos(segundos: float) -> str:
    m = max(0.0, float(segundos or 0)) / 60.0
    if m < 0.05:
        return "0 min"
    if m < 10:
        txt = f"{m:.1f}".replace(".", ",")
        return txt + " min"
    return f"{int(round(m))} min"


def fmt_reloj(segundos: float) -> str:
    s = max(0, int(round(float(segundos or 0))))
    return f"{s // 60}:{s % 60:02d}"


def marcas_populares(tramos: list[dict[str, Any]], duracion: float = 0.0,
                     tope: int = 12) -> list[dict[str, Any]]:
    """Inicios de tramos saltables, los más votados primero. Lista vacía si no hay."""
    out: list[dict[str, Any]] = []
    for t in tramos or []:
        if t.get("entero"):
            continue
        cat = t.get("categoria")
        if cat not in P.CATEGORIAS:
            continue
        ini, fin = float(t.get("inicio") or 0), float(t.get("fin") or 0)
        if fin - ini < MIN_TRAMO:
            continue
        if duracion and ini >= duracion - 0.5:
            continue
        out.append({
            "inicio": round(ini, 2),
            "fin": round(fin, 2),
            "categoria": cat,
            "nombre": P.NOMBRES.get(cat, cat),
            "votos": int(t.get("votos") or 0),
            "uuid": str(t.get("uuid") or "")[:80],
        })
    out.sort(key=lambda x: (-x["votos"], x["inicio"]))
    for i, m in enumerate(out):
        m["popular"] = i < 3 and m["votos"] > 0
    return out[:tope]


def cerca_de(tramos: list[dict[str, Any]], pos: float, categoria: str | None = None,
             margen: float = CERCA) -> dict[str, Any] | None:
    """Un tramo existente cuya entrada está cerca de `pos` (misma categoría si se dice)."""
    try:
        p = float(pos)
    except (TypeError, ValueError):
        return None
    mejor = None
    dist = margen + 1
    for t in marcas_populares(tramos, tope=50):
        if categoria and t["categoria"] != categoria:
            continue
        d = abs(t["inicio"] - p)
        if d <= margen and d < dist:
            mejor, dist = t, d
    return dict(mejor) if mejor else None


def categoria_sugerida(tramos: list[dict[str, Any]], pos: float | None = None) -> str:
    """La más probable: la del tramo cercano, o la más votada del vídeo, o patrocinio."""
    if pos is not None:
        c = cerca_de(tramos, pos)
        if c:
            return c["categoria"]
    marcas = marcas_populares(tramos, tope=20)
    if marcas:
        return marcas[0]["categoria"]
    return "sponsor"


def _ruta() -> Path:
    import recordar
    return recordar.data_dir() / ARCHIVO


def _leer(ruta: Path | None = None) -> dict[str, Any]:
    p = ruta or _ruta()
    try:
        data = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        if not isinstance(data, dict):
            return {}
        return data
    except (OSError, ValueError):
        return {}


def _escribir(data: dict[str, Any], ruta: Path | None = None) -> None:
    p = ruta or _ruta()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def asegurar_user_id(data: dict[str, Any] | None = None, ruta: Path | None = None) -> tuple[str, dict[str, Any]]:
    """Carga o crea el id local. El id no se devuelve en status()."""
    d = dict(data) if data is not None else _leer(ruta)
    uid = str(d.get("user_id") or "")
    if len(uid) < 32 or not uid.isalnum():
        uid = nuevo_user_id()
        d["user_id"] = uid
        try:
            _escribir(d, ruta)
        except OSError:
            pass
    return uid, d


def huella_publica(uid: str, veces: int = HASH_VECES) -> str:
    """Huella pública: SHA-256 del identificador local, repetido 5000 veces."""
    h = str(uid or "")
    n = int(veces)
    if n < 1:
        n = HASH_VECES
    for _ in range(n):
        h = hashlib.sha256(h.encode("utf-8")).hexdigest()
    return h


def nombre_publico(texto: str, huella: str = "") -> str:
    """Nombre visible, o vacío si coincide con la huella o no sirve."""
    n = " ".join(str(texto or "").split())
    if not n:
        return ""
    if huella and n.lower() == huella.lower():
        return ""
    if len(n) == 64 and all(c in "0123456789abcdefABCDEF" for c in n):
        return ""
    return n


def validar_nombre(texto: str) -> str:
    n = " ".join(str(texto or "").split())
    if len(n) < NOMBRE_MIN:
        raise ValueError("El nombre es demasiado corto")
    if len(n) > NOMBRE_MAX:
        raise ValueError("El nombre es demasiado largo")
    if any(ord(c) < 32 for c in n):
        raise ValueError("El nombre no es válido")
    low = n.lower()
    if "http://" in low or "https://" in low or "www." in low:
        raise ValueError("El nombre no puede ser una dirección")
    return n


def url_ficha(huella: str, nombre: str = "") -> dict[str, str]:
    h = str(huella or "")
    url = (FICHA_BASE + h + "/") if h else ""
    nom = nombre_publico(nombre, h)
    url_nom = (FICHA_NOMBRE_BASE + urllib.parse.quote(nom, safe="") + "/") if nom else ""
    return {"url": url, "url_nombre": url_nom, "nombre": nom}


def ficha_local(data: dict[str, Any] | None = None, ruta: Path | None = None) -> dict[str, Any]:
    """Crea el identificador si falta y devuelve solo datos públicos (sin red)."""
    uid, d = asegurar_user_id(data, ruta)
    pub = registro_publico(d)
    h = huella_publica(uid)
    nom = nombre_publico(str(d.get("nombre") or ""), h)
    out = {
        **pub,
        "huella": h,
        **url_ficha(h, nom),
        "aviso_ficha": AVISO_FICHA if pub["n"] <= 0 else "",
    }
    return out


def _guardar_nombre(nombre: str, data: dict[str, Any], ruta: Path | None = None) -> dict[str, Any]:
    d = dict(data)
    d["nombre"] = nombre
    try:
        _escribir(d, ruta)
    except OSError:
        pass
    return d


def entrada_publica(entrada: dict[str, Any] | None) -> dict[str, Any] | None:
    """Una fila del historial de reportes, sin el identificador local."""
    if not isinstance(entrada, dict):
        return None
    cat = str(entrada.get("categoria") or "")
    try:
        ini = float(entrada.get("inicio") or 0)
        fin = float(entrada.get("fin") or 0)
        seg = float(entrada.get("seg") if entrada.get("seg") is not None else (fin - ini))
        t = float(entrada.get("t") or 0)
    except (TypeError, ValueError):
        return None
    out = {
        "t": round(t, 1),
        "video": str(entrada.get("video") or "")[:11],
        "titulo": str(entrada.get("titulo") or "")[:180],
        "categoria": cat,
        "tipo": P.NOMBRES.get(cat, cat or "Tramo"),
        "inicio": round(ini, 2),
        "fin": round(fin, 2),
        "seg": round(max(0.0, seg), 2),
        "rango": fmt_reloj(ini) + "–" + fmt_reloj(fin),
        "duracion": fmt_minutos(seg),
    }
    uuid = str(entrada.get("uuid") or "")[:80]
    if uuid:
        out["uuid"] = uuid
    estado = estado_de(entrada)
    out["estado"] = estado
    out["estado_texto"] = ESTADOS_TEXTO[estado]
    out["puede_quitar"] = puede_quitar_entrada(entrada)
    try:
        if entrada.get("comprobado_t") is not None:
            out["comprobado_t"] = round(float(entrada.get("comprobado_t") or 0), 1)
    except (TypeError, ValueError):
        pass
    url_sb = url_video_sb(out["video"])
    if url_sb:
        out["url_sb"] = url_sb
    return out


def puede_quitar_entrada(entrada: dict[str, Any] | None) -> bool:
    """True si hay UUID fiable y el envío está confirmado (no «sin confirmar»)."""
    e = entrada or {}
    uuid = str(e.get("uuid") or "")[:80]
    if not uuid:
        return False
    return estado_de(e) in ESTADOS_CON_QUITAR


def historial_publico(data: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Lista visible: oculta los ya quitados de la base tras contrastarla."""
    d = data if data is not None else _leer()
    out: list[dict[str, Any]] = []
    for e in list(d.get("entradas") or [])[:MAX_HIST]:
        if not isinstance(e, dict):
            continue
        if estado_de(e) == ESTADO_QUITADO:
            continue
        fila = entrada_publica(e)
        if fila:
            out.append(fila)
    return out


def cifras_publicas(data: dict[str, Any] | None = None) -> dict[str, Any]:
    """Cifras de la ficha pública (ahorro y vistas), si ya se consultaron."""
    d = data if isinstance(data, dict) else {}
    out: dict[str, Any] = {}
    try:
        if d.get("ahorrado") is not None:
            mins = float(d.get("ahorrado") or 0)
            out["ahorrado"] = round(mins, 2)
            txt = str(d.get("ahorrado_texto") or "").strip()
            out["ahorrado_texto"] = txt or fmt_minutos(mins * 60.0)
    except (TypeError, ValueError):
        pass
    try:
        if d.get("vistas") is not None:
            out["vistas"] = int(d.get("vistas") or 0)
    except (TypeError, ValueError):
        pass
    try:
        if d.get("tramos") is not None:
            out["tramos"] = int(d.get("tramos") or 0)
    except (TypeError, ValueError):
        pass
    return out


def _guardar_cifras_red(cifras: dict[str, Any], data: dict[str, Any],
                        ruta: Path | None = None) -> dict[str, Any]:
    """Guarda las cifras públicas para que el sondeo del Panel no las pierda."""
    d = dict(data)
    for k in ("ahorrado", "ahorrado_texto", "vistas", "tramos"):
        if k in cifras and cifras[k] is not None:
            d[k] = cifras[k]
    try:
        _escribir(d, ruta)
    except OSError:
        pass
    return d


def registro_publico(data: dict[str, Any] | None = None) -> dict[str, Any]:
    """Minutos, informes e historial, sin el identificador local."""
    d = data if data is not None else _leer()
    seg = max(0.0, float(d.get("segundos") or 0))
    n = max(0, int(d.get("n") or 0))
    return {
        "segundos": round(seg, 1),
        "minutos": round(seg / 60.0, 2),
        "minutos_texto": fmt_minutos(seg),
        "n": n,
        "historial": historial_publico(d),
        **cifras_publicas(d),
    }


def apuntar_envio(inicio: float, fin: float, categoria: str, video: str, titulo: str,
                  uuid: str = "", data: dict[str, Any] | None = None,
                  ruta: Path | None = None, ahora: float | None = None,
                  estado: str = ESTADO_ENVIADO) -> dict[str, Any]:
    d = dict(data) if data is not None else _leer(ruta)
    uid, d = asegurar_user_id(d, ruta)
    seg = max(0.0, float(fin) - float(inicio))
    d["segundos"] = max(0.0, float(d.get("segundos") or 0)) + seg
    d["n"] = max(0, int(d.get("n") or 0)) + 1
    if estado not in ESTADOS_TEXTO:
        estado = ESTADO_ENVIADO
    entradas = list(d.get("entradas") or [])
    entradas.insert(0, {
        "t": round(ahora if ahora is not None else time.time(), 1),
        "video": str(video or "")[:11],
        "titulo": str(titulo or "")[:180],
        "categoria": categoria,
        "inicio": round(float(inicio), 2),
        "fin": round(float(fin), 2),
        "seg": round(seg, 2),
        "uuid": str(uuid or "")[:80],
        "estado": estado,
    })
    d["entradas"] = entradas[:MAX_HIST]
    d["user_id"] = uid
    _escribir(d, ruta)
    return registro_publico(d)


def estado_de(entrada: dict[str, Any] | None) -> str:
    """Estado visible: si aún no se ha comprobado, cuenta como enviado."""
    e = str((entrada or {}).get("estado") or "").strip()
    if e in ESTADOS_TEXTO:
        return e
    return ESTADO_ENVIADO


def url_video_sb(video: str) -> str:
    """Enlace público al vídeo en SB Browser (no es el identificador privado)."""
    vid = str(video or "")[:11]
    if P._ID.fullmatch(vid or ""):
        return FICHA_VIDEO_BASE + vid
    return ""


def url_youtube(video: str) -> str:
    """Enlace watch?v= del vídeo (para enseñar qué se va a reportar)."""
    vid = str(video or "")[:11]
    if P._ID.fullmatch(vid or ""):
        return "https://www.youtube.com/watch?v=" + vid
    return ""


def _campos_iguales(entrada: dict[str, Any], body: dict[str, Any]) -> bool:
    try:
        if body.get("t") is not None and abs(float(entrada.get("t") or 0) - float(body.get("t"))) > 0.15:
            return False
        if body.get("video"):
            if str(entrada.get("video") or "")[:11] != str(body.get("video") or "")[:11]:
                return False
        if body.get("inicio") is not None and abs(float(entrada.get("inicio") or 0) - float(body.get("inicio"))) > 0.05:
            return False
        if body.get("fin") is not None and abs(float(entrada.get("fin") or 0) - float(body.get("fin"))) > 0.05:
            return False
        if body.get("categoria") and str(entrada.get("categoria") or "") != str(body.get("categoria") or ""):
            return False
    except (TypeError, ValueError):
        return False
    return (body.get("t") is not None
            or (body.get("video") and body.get("inicio") is not None and body.get("fin") is not None))


def encontrar_entrada(data: dict[str, Any] | None, body: dict[str, Any] | None
                      ) -> tuple[int | None, dict[str, Any] | None]:
    """Localiza una fila del historial por UUID o por vídeo, hora y rango."""
    entradas = list((data or {}).get("entradas") or [])
    body = body or {}
    uuid = str(body.get("uuid") or "")[:80]
    if uuid:
        for i, e in enumerate(entradas):
            if isinstance(e, dict) and str(e.get("uuid") or "")[:80] == uuid:
                return i, e
    for i, e in enumerate(entradas):
        if isinstance(e, dict) and _campos_iguales(e, body):
            return i, e
    return None, None


def apuntar_comprobacion(indice: int, estado: str, ahora: float, uuid: str = "",
                         data: dict[str, Any] | None = None,
                         ruta: Path | None = None) -> dict[str, Any]:
    """Guarda el resultado de una comprobación, sin el identificador privado."""
    d = dict(data) if data is not None else _leer(ruta)
    entradas = list(d.get("entradas") or [])
    if indice < 0 or indice >= len(entradas) or not isinstance(entradas[indice], dict):
        raise ValueError("No encuentro ese reporte")
    if estado not in ESTADOS_TEXTO:
        estado = ESTADO_ERROR
    e = dict(entradas[indice])
    e["estado"] = estado
    e["comprobado_t"] = round(float(ahora), 1)
    if uuid:
        e["uuid"] = str(uuid)[:80]
    entradas[indice] = e
    d["entradas"] = entradas
    _escribir(d, ruta)
    return d


def uuid_de_respuesta(res: Any) -> str:
    """UUID que devuelve POST /api/skipSegments (array u objeto). Vacío si no hay confirmación."""
    if isinstance(res, list) and res and isinstance(res[0], dict):
        return str(res[0].get("UUID") or res[0].get("uuid") or "")[:80]
    if isinstance(res, dict):
        return str(res.get("UUID") or res.get("uuid") or "")[:80]
    return ""


def _lista_api(res: Any) -> list[dict[str, Any]]:
    if isinstance(res, list):
        return [x for x in res if isinstance(x, dict)]
    if isinstance(res, dict) and res:
        # segmentInfo a veces devuelve un solo objeto; {} es 404 o cuerpo vacío.
        if any(k in res for k in ("UUID", "uuid", "segment", "startTime", "category", "categoria")):
            return [res]
    return []


def tramo_retirado(info: dict[str, Any] | None) -> bool:
    """True si el tramo sigue en segmentInfo pero ya no cuenta como activo.

    SponsorBlock puede devolver un UUID con votes ≤ -2, hidden o shadowHidden.
    skipSegments ya no lo enseña, pero segmentInfo sí; la web pública también
    lista esos ignorados. Para LaZoo eso es «ya retirado».
    """
    if not isinstance(info, dict):
        return False
    try:
        if int(info.get("hidden") or 0):
            return True
    except (TypeError, ValueError):
        pass
    try:
        if int(info.get("shadowHidden") or 0):
            return True
    except (TypeError, ValueError):
        pass
    try:
        if int(info.get("votes") or 0) <= -2:
            return True
    except (TypeError, ValueError):
        pass
    return False


def _tramo_api(item: dict[str, Any]) -> dict[str, Any] | None:
    """Normaliza un tramo de segmentInfo o skipSegments."""
    if not isinstance(item, dict):
        return None
    cat = str(item.get("category") or item.get("categoria") or "")
    uuid = str(item.get("UUID") or item.get("uuid") or "")[:80]
    ini = item.get("inicio")
    fin = item.get("fin")
    if ini is None or fin is None:
        if item.get("startTime") is not None or item.get("endTime") is not None:
            ini, fin = item.get("startTime"), item.get("endTime")
        else:
            seg = item.get("segment")
            if isinstance(seg, (list, tuple)) and len(seg) >= 2:
                ini, fin = seg[0], seg[1]
    try:
        a, b = float(ini), float(fin)
    except (TypeError, ValueError):
        return None
    return {"inicio": a, "fin": b, "categoria": cat, "uuid": uuid}


def casar_tramo(res: Any, inicio: float, fin: float, categoria: str,
                margen: float = MARGEN_COMPROBAR) -> dict[str, Any] | None:
    """Busca un tramo de la misma categoría con inicio y fin cercanos."""
    try:
        a, b = float(inicio), float(fin)
    except (TypeError, ValueError):
        return None
    cat = str(categoria or "")
    mejor = None
    dist = margen + 1
    for item in _lista_api(res):
        t = _tramo_api(item)
        if not t:
            continue
        if cat and t["categoria"] and t["categoria"] != cat:
            continue
        d = max(abs(t["inicio"] - a), abs(t["fin"] - b))
        if d <= margen and d < dist:
            mejor, dist = t, d
    return mejor


def validar_envio(inicio: Any, fin: Any, categoria: Any, confirmar: Any,
                  duracion: float = 0.0) -> tuple[float, float, str]:
    if confirmar is not True:
        raise ValueError("Hay que confirmar antes de enviar")
    if categoria not in P.CATEGORIAS:
        raise ValueError("Elige un tipo de tramo")
    try:
        a, b = float(inicio), float(fin)
    except (TypeError, ValueError) as exc:
        raise ValueError("Faltan el inicio o el fin") from exc
    if a < 0 or b < 0 or b - a < MIN_TRAMO:
        raise ValueError("El tramo es demasiado corto")
    if duracion and a >= duracion - 0.5:
        raise ValueError("El inicio queda fuera del vídeo")
    if duracion:
        b = min(b, duracion)
    if b - a < MIN_TRAMO:
        raise ValueError("El tramo es demasiado corto")
    return a, b, str(categoria)


class Reportes:
    def __init__(self, file: Path | None = None,
                 fetch: Callable[[str], list] | None = None,
                 post: Callable[..., Any] | None = None,
                 get: Callable[..., Any] | None = None,
                 foto: Callable[[], dict[str, Any]] | None = None,
                 atras_fn: Callable[[float], dict[str, Any]] | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self.file = file
        self.fetch = fetch
        self.post = post
        self.get = get
        self.foto_fn = foto
        self.atras_fn = atras_fn
        self.clock = clock
        self._ultimo_envio = 0.0

    def _data(self) -> dict[str, Any]:
        return _leer(self.file)

    def status(self, fresco: bool = False) -> dict[str, Any]:
        foto = self._foto(fresco)
        vid = str(foto.get("video") or "")
        dur = float(foto.get("duracion") or 0)
        pos = foto.get("pos")
        tramos = self._tramos(vid) if vid else []
        marcas = marcas_populares(tramos, dur)
        cerca = cerca_de(tramos, float(pos), margen=CERCA) if pos is not None else None
        pub = ficha_local(self._data(), self.file)
        out = {
            "video": vid,
            "titulo": str(foto.get("titulo") or "")[:180],
            "pos": None if pos is None else round(float(pos), 1),
            "duracion": round(dur, 1) if dur else 0,
            "marcas": marcas,
            "hay_marcas": bool(marcas),
            "categoria": categoria_sugerida(tramos, pos if pos is not None else None),
            "categorias": [{"id": c, "nombre": P.NOMBRES[c]} for c in P.CATEGORIAS],
            "cerca": cerca,
            "pregunta": self._pregunta(),
            **pub,
        }
        url = url_youtube(vid)
        if url:
            out["url_yt"] = url
        self._motivo(out, foto, vid)
        return out

    @staticmethod
    def _motivo(out: dict[str, Any], foto: dict[str, Any], vid: str) -> None:
        """0.102: si no hay id, decir por qué (el móvil y el Panel enseñan `aviso_video`)."""
        motivo = str(foto.get("motivo") or "") or motivo_sin_video(vid, str(foto.get("titulo") or ""), foto.get("pos"))
        if motivo in AVISOS_VIDEO:
            out["motivo_video"] = motivo
            out["aviso_video"] = AVISOS_VIDEO[motivo]

    def resumen(self) -> dict[str, Any]:
        """Para el panel: minutos y vídeo actual, sin consultar SponsorBlock otra vez."""
        # 0.98: misma fuente que status/enviar. PATROCINIOS.v podía ser un vídeo anterior
        # y el Panel decía «estás escuchando X» cuando no era así.
        foto = self._foto()
        vid = str(foto.get("video") or "")
        titulo = str(foto.get("titulo") or "")
        pub = ficha_local(self._data(), self.file)
        out = {
            "video": vid,
            "titulo": titulo[:180],
            **pub,
        }
        url = url_youtube(vid)
        if url:
            out["url_yt"] = url
        self._motivo(out, foto, vid)
        return out

    def _pregunta(self) -> dict[str, Any] | None:
        u = getattr(P.PATROCINIOS, "ultimo_salto", {}) or {}
        t = float(u.get("t") or 0)
        if not t or self.clock() - t > PREGUNTA_S:
            return None
        if u.get("votado"):
            return None
        return {
            "nombre": u.get("nombre") or P.NOMBRES.get((u.get("categorias") or ["sponsor"])[0], "Patrocinios"),
            "categoria": (u.get("categorias") or ["sponsor"])[0],
            "uuid": str(u.get("uuid") or ""),
            "seg": u.get("seg"),
        }

    def _tramos(self, vid: str) -> list[dict[str, Any]]:
        if not vid:
            return []
        if self.fetch:
            try:
                return list(self.fetch(vid) or [])
            except Exception:
                return []
        try:
            return list(P.PATROCINIOS._tramos(vid, self.clock()))
        except Exception:
            return []

    def _foto(self, fresco: bool = False) -> dict[str, Any]:
        if self.foto_fn:
            return self.foto_fn() or {}
        return _foto_video(fresco=fresco)

    def atras(self, segundos: float = REBOBINAR) -> dict[str, Any]:
        s = REBOBINAR if segundos is None else max(1.0, min(30.0, float(segundos)))
        fn = self.atras_fn or _atras_sin_foco
        res = fn(s)
        st = self.status()
        st.update(res or {})
        return st

    def enviar(self, body: dict[str, Any]) -> dict[str, Any]:
        foto = self._foto(fresco=True)  # al enviar siempre se lee la barra, sin esperar
        foto_vid = str(foto.get("video") or "")
        body_vid = str(body.get("video") or "")
        # 0.98: el id del Panel/móvil puede ser de un vídeo anterior (sondeo cada 3 s
        # o marcas hechas en otro). Solo enviamos el de la foto AHORA. Si el cliente
        # manda otro id, avisamos: no mandamos el viejo en silencio.
        if body_vid and foto_vid and body_vid[:11] != foto_vid[:11]:
            raise ValueError(
                "El vídeo que suena ahora no es el que tenía la pantalla. "
                "Mira el título y el enlace, marca otra vez y envía."
            )
        vid = foto_vid
        if not P._ID.fullmatch(vid or ""):
            if foto.get("titulo") or foto.get("pos") is not None:
                raise ValueError(
                    "No pude asegurar qué vídeo es el que suena. Sal de pantalla completa en el PC "
                    "y prueba otra vez. No enviaré el de otro vídeo. No hace falta abrir el Panel."
                )
            raise ValueError(
                "No veo el vídeo de YouTube en este PC. Ábrelo ahí (no hace falta abrir el Panel)."
            )
        dur = float(foto.get("duracion") or body.get("duracion") or 0)
        ini, fin, cat = validar_envio(body.get("inicio"), body.get("fin"), body.get("categoria"),
                                      body.get("confirmar"), dur)
        tramos = self._tramos(vid)
        cerca = cerca_de(tramos, ini, cat)
        if cerca and not body.get("forzar"):
            st = self.status()
            st["cerca"] = cerca
            st["enviado"] = False
            st["aviso"] = ("Ya hay un reporte de «" + cerca["nombre"] + "» en " +
                           fmt_reloj(cerca["inicio"]) + ". Puedes votarlo o enviarlo igual.")
            return st
        ahora = self.clock()
        if ahora - self._ultimo_envio < MIN_ENTRE_ENVIOS:
            raise ValueError("Espera un momento antes de enviar otro")
        uid, _ = asegurar_user_id(self._data(), self.file)
        payload = {
            "videoID": vid,
            "userID": uid,
            "userAgent": AGENTE,
            "service": "YouTube",
            "segments": [{"segment": [round(ini, 3), round(fin, 3)], "category": cat, "actionType": "skip"}],
        }
        if dur:
            payload["videoDuration"] = round(dur, 2)
        res = self._post(API_ENVIAR, payload, query=None)
        self._ultimo_envio = ahora
        uuid = uuid_de_respuesta(res)
        estado = ESTADO_ENVIADO
        aviso = AVISO_ENVIADO
        if not uuid:
            # La API documenta un array con UUID. Si el 200 viene vacío o sin id,
            # contrastamos con skipSegments antes de decir que quedó enviado.
            try:
                encontrado, uuid_visto = self._buscar_en_base({
                    "video": vid, "inicio": ini, "fin": fin, "categoria": cat, "uuid": "",
                })
                if encontrado and uuid_visto:
                    uuid = uuid_visto
                    estado = ESTADO_ENVIADO
                    aviso = AVISO_ENVIADO
                else:
                    estado = ESTADO_SIN_CONFIRMAR
                    aviso = AVISO_SIN_CONFIRMAR
            except ValueError:
                estado = ESTADO_SIN_CONFIRMAR
                aviso = AVISO_SIN_CONFIRMAR
        pub = apuntar_envio(ini, fin, cat, vid, str(foto.get("titulo") or ""),
                            uuid=uuid, ruta=self.file, ahora=ahora, estado=estado)
        st = self.status()
        st.update(pub, enviado=True, aviso=aviso)
        return st

    def comprobar(self, body: dict[str, Any]) -> dict[str, Any]:
        """Consulta la API oficial de SponsorBlock (solo al pulsar o tras un envío con UUID).

        Si antes estaba en la base (o se pidió quitar) y ya no está, se oculta en
        «Tus reportes». Si segmentInfo lo devuelve pero con votos ≤ -2 (o hidden /
        shadowHidden), también se trata como retirado. Si falla la red, no se
        filtra la lista local.
        """
        d = self._data()
        indice, entrada = encontrar_entrada(d, body or {})
        if entrada is None or indice is None:
            raise ValueError("No encuentro ese reporte")
        ahora = self.clock()
        prev = estado_de(entrada)
        info = None
        try:
            encontrado, uuid_visto, info = self._buscar_en_base(entrada, con_info=True)
            if encontrado:
                estado = ESTADO_EN_BASE
                # Check del usuario: el autor público debe ser nuestra huella.
                uid, _ = asegurar_user_id(d, self.file)
                if info and not self._autor_es_mio(info, uid):
                    # Sigue en la base, pero no es nuestro: no ofrecemos quitar.
                    pass
            elif info is not None and tramo_retirado(info):
                # Sigue en segmentInfo pero ya no cuenta (votos ≤ -2 / oculto).
                estado = ESTADO_QUITADO
            elif prev in (ESTADO_EN_BASE, ESTADO_PEDIDO_QUITAR):
                # Contrastado: ya no está → ocultar (error o ya se retiró).
                estado = ESTADO_QUITADO
            else:
                estado = ESTADO_AUN_NO
        except ValueError:
            # Sin red: no borramos ni ocultamos a ciegas.
            estado = ESTADO_ERROR
            uuid_visto = str(entrada.get("uuid") or "")[:80]
        d = apuntar_comprobacion(indice, estado, ahora, uuid=uuid_visto, data=d, ruta=self.file)
        pub = None
        if estado != ESTADO_QUITADO:
            pub = entrada_publica((d.get("entradas") or [None])[indice])
        st = self.status()
        if pub:
            st["comprobado"] = pub
        if estado == ESTADO_QUITADO and info is not None and tramo_retirado(info):
            st["aviso"] = AVISO_QUITAR_RETIRADO
        else:
            st["aviso"] = AVISOS_COMPROBAR.get(estado, ESTADOS_TEXTO[estado])
        if estado == ESTADO_QUITADO:
            st["quitado"] = True
        return st

    def _autor_es_mio(self, info: dict[str, Any] | None, uid: str) -> bool:
        """True si segmentInfo trae la huella pública de este PC (sin exponer el id privado)."""
        if not isinstance(info, dict):
            return False
        autor = str(info.get("userID") or info.get("userId") or "").strip()
        if not autor:
            return False
        return autor.lower() == huella_publica(uid).lower()

    def _info_tramo(self, uuid: str) -> dict[str, Any] | None:
        """segmentInfo de un UUID, o None si no está. Lanza ValueError si no hay red."""
        res = self._get(API_INFO_TRAMO, {"UUID": uuid})
        lista = _lista_api(res)
        if not lista:
            return None
        return lista[0]

    def _buscar_en_base(self, entrada: dict[str, Any], con_info: bool = False
                       ) -> tuple[bool, str] | tuple[bool, str, dict[str, Any] | None]:
        """Devuelve (encontrado, uuid[, info]). Lanza ValueError si no se pudo hablar con la red."""
        uuid = str(entrada.get("uuid") or "")[:80]
        if uuid:
            info = self._info_tramo(uuid)
            if info and not tramo_retirado(info):
                t = _tramo_api(info) or {}
                hallado = True, str(t.get("uuid") or uuid)[:80], info
            else:
                # No está, o sigue en segmentInfo pero ya retirado (votos ≤ -2…).
                hallado = False, uuid, info
            return hallado if con_info else hallado[:2]
        vid = str(entrada.get("video") or "")[:11]
        if not P._ID.fullmatch(vid or ""):
            raise ValueError("No se pudo comprobar")
        query = {
            "videoID": vid,
            "categories": json.dumps(list(P.CATEGORIAS)),
        }
        res = self._get(API_ENVIAR, query)
        hit = casar_tramo(res, entrada.get("inicio"), entrada.get("fin"),
                          str(entrada.get("categoria") or ""))
        if hit:
            # skipSegments no trae el autor; el check del usuario va en quitar/segmentInfo.
            uid_visto = str(hit.get("uuid") or "")[:80]
            hallado = True, uid_visto, None
            return hallado if con_info else hallado[:2]
        hallado = False, "", None
        return hallado if con_info else hallado[:2]

    def _voto_sponsor(self, uuid: str, tipo: int, video: str = "") -> None:
        """POST voteOnSponsorTime (misma vía que votar). El userID privado solo va a SponsorBlock."""
        uid, _ = asegurar_user_id(self._data(), self.file)
        query = {"UUID": uuid, "userID": uid, "type": str(tipo)}
        vid = str(video or "")[:11]
        if vid:
            query["videoID"] = vid
        self._post(API_VOTAR, None, query=query)

    def votar(self, body: dict[str, Any]) -> dict[str, Any]:
        if body.get("confirmar") is not True:
            raise ValueError("Hay que confirmar antes de votar")
        uuid = str(body.get("uuid") or "")[:80]
        if not uuid:
            raise ValueError("Falta el reporte")
        try:
            tipo = int(body.get("tipo"))
        except (TypeError, ValueError) as exc:
            raise ValueError("Voto no válido") from exc
        if tipo not in (0, 1, 20):
            raise ValueError("Voto no válido")
        vid = str(body.get("video") or self._foto().get("video") or "")
        self._voto_sponsor(uuid, tipo, vid)
        u = getattr(P.PATROCINIOS, "ultimo_salto", None)
        if isinstance(u, dict) and (not u.get("uuid") or u.get("uuid") == uuid):
            u["votado"] = True
        st = self.status()
        st["votado"] = True
        st["aviso"] = "Voto enviado." if tipo != 0 else "Voto en contra enviado."
        return st

    def quitar(self, body: dict[str, Any]) -> dict[str, Any]:
        """Retira UN tramo TUYO de la base (downvote del autor). No sirve para tramos ajenos.

        También admite un UUID que aún no esté en el historial local (p. ej. salió
        en «Revisar base online»): se comprueba el autor con segmentInfo y, si es
        tuyo, se apunta en local y se vota.
        """
        if body.get("confirmar") is not True:
            raise ValueError("Hay que confirmar antes de quitar")
        d = self._data()
        indice, entrada = encontrar_entrada(d, body or {})
        uuid = str((entrada or {}).get("uuid") or body.get("uuid") or "")[:80]
        if entrada is None or indice is None:
            if not uuid:
                raise ValueError("No encuentro ese reporte")
            # UUID suelto (no está en el historial local de este PC).
            uid, d = asegurar_user_id(d, self.file)
            ahora = self.clock()
            try:
                info = self._info_tramo(uuid)
            except ValueError as exc:
                raise ValueError("No se pudo hablar con SponsorBlock") from exc
            if info is None:
                raise ValueError("Ese tramo ya no está en la base")
            if not self._autor_es_mio(info, uid):
                raise ValueError("Ese tramo no es tuyo. Solo puedes quitar los que enviaste tú.")
            d = self._apuntar_tramo_online(info, uuid, data=d, ahora=ahora,
                                           estado=ESTADO_EN_BASE)
            indice, entrada = encontrar_entrada(d, {"uuid": uuid})
            if entrada is None or indice is None:
                raise ValueError("No pude guardar el tramo en el historial local")
            if tramo_retirado(info):
                d = apuntar_comprobacion(indice, ESTADO_QUITADO, ahora, uuid=uuid,
                                         data=d, ruta=self.file)
                st = self.status()
                st["aviso"] = AVISO_QUITAR_RETIRADO
                st["quitado"] = True
                return st
        else:
            estado = estado_de(entrada)
            if estado == ESTADO_SIN_CONFIRMAR or not uuid:
                raise ValueError(
                    "Está «Enviado sin confirmar». Pulsa Comprobar antes; "
                    "sin UUID no se quita de la base."
                )
            if estado == ESTADO_QUITADO:
                st = self.status()
                st["aviso"] = AVISO_QUITAR_YA
                st["quitado"] = True
                return st
            if estado not in ESTADOS_CON_QUITAR and estado != ESTADO_AUN_NO:
                if estado == ESTADO_ERROR:
                    raise ValueError("No se pudo comprobar antes. Pulsa Comprobar y prueba otra vez.")
                raise ValueError("Ese reporte aún no está confirmado en la base")
            uid, d = asegurar_user_id(d, self.file)
            ahora = self.clock()
            try:
                info = self._info_tramo(uuid)
            except ValueError as exc:
                raise ValueError("No se pudo hablar con SponsorBlock") from exc

        if info is None:
            # Ya no está: ocultar tras contrastar (no a ciegas sin haber preguntado).
            d = apuntar_comprobacion(indice, ESTADO_QUITADO, ahora, uuid=uuid, data=d, ruta=self.file)
            st = self.status()
            st["aviso"] = AVISO_QUITAR_YA
            st["quitado"] = True
            return st

        if tramo_retirado(info):
            # Ya retirado: no volver a votar.
            d = apuntar_comprobacion(indice, ESTADO_QUITADO, ahora, uuid=uuid, data=d, ruta=self.file)
            st = self.status()
            st["aviso"] = AVISO_QUITAR_RETIRADO
            st["quitado"] = True
            return st

        if not self._autor_es_mio(info, uid):
            raise ValueError("Ese tramo no es tuyo. Solo puedes quitar los que enviaste tú.")

        locked = 0
        try:
            locked = int(info.get("locked") or 0)
        except (TypeError, ValueError):
            locked = 0

        vid = str((entrada or {}).get("video") or body.get("video") or info.get("videoID") or "")[:11]
        try:
            self._voto_sponsor(uuid, 0, vid)
        except ValueError as exc:
            msg = str(exc)
            if locked and ("no acept" in msg.lower() or "403" in msg or "VIP" in msg or "bloque" in msg.lower()):
                raise ValueError(AVISO_QUITAR_VIP) from exc
            raise

        d = apuntar_comprobacion(indice, ESTADO_PEDIDO_QUITAR, ahora, uuid=uuid, data=d, ruta=self.file)
        # Contrastar de inmediato: si la base ya lo quitó o lo dejó retirado, ocultarlo.
        try:
            info2 = self._info_tramo(uuid)
            if info2 is None or tramo_retirado(info2):
                d = apuntar_comprobacion(indice, ESTADO_QUITADO, self.clock(),
                                         uuid=uuid, data=d, ruta=self.file)
                st = self.status()
                st["aviso"] = AVISO_QUITAR_OK
                st["quitado"] = True
                return st
            aviso = AVISO_QUITAR_VIP if locked else AVISO_QUITAR_PEDIDO
        except ValueError:
            aviso = AVISO_QUITAR_RED

        st = self.status()
        st["aviso"] = aviso
        st["pedido_quitar"] = True
        return st

    def _apuntar_tramo_online(self, info: dict[str, Any], uuid: str,
                               data: dict[str, Any] | None = None,
                               ahora: float | None = None,
                               estado: str = ESTADO_EN_BASE,
                               titulo: str = "") -> dict[str, Any]:
        """Añade al historial local un tramo visto en la base, sin sumar minutos de envío."""
        d = dict(data) if data is not None else self._data()
        uid, d = asegurar_user_id(d, self.file)
        uuid = str(uuid or "")[:80]
        # Si ya estaba, solo refresca estado/UUID.
        indice, entrada = encontrar_entrada(d, {"uuid": uuid})
        if entrada is not None and indice is not None:
            return apuntar_comprobacion(indice, estado, ahora if ahora is not None else self.clock(),
                                        uuid=uuid, data=d, ruta=self.file)
        t = _tramo_api(info) or {}
        vid = str(info.get("videoID") or info.get("video") or "")[:11]
        cat = str(t.get("categoria") or info.get("category") or "sponsor")
        if cat not in P.CATEGORIAS:
            cat = "sponsor"
        ini = float(t.get("inicio") if t.get("inicio") is not None else info.get("startTime") or 0)
        fin = float(t.get("fin") if t.get("fin") is not None else info.get("endTime") or 0)
        tit = str(titulo or "").strip()[:180]
        if not tit:
            for e in list(d.get("entradas") or []):
                if isinstance(e, dict) and str(e.get("video") or "")[:11] == vid and e.get("titulo"):
                    tit = str(e.get("titulo") or "")[:180]
                    break
        entradas = list(d.get("entradas") or [])
        entradas.insert(0, {
            "t": round(ahora if ahora is not None else self.clock(), 1),
            "video": vid,
            "titulo": tit,
            "categoria": cat,
            "inicio": round(ini, 2),
            "fin": round(fin, 2),
            "seg": round(max(0.0, fin - ini), 2),
            "uuid": uuid,
            "estado": estado if estado in ESTADOS_TEXTO else ESTADO_EN_BASE,
        })
        d["entradas"] = entradas[:MAX_HIST]
        d["user_id"] = uid
        _escribir(d, self.file)
        return d

    def _videos_conocidos(self) -> dict[str, str]:
        """Ids de vídeo que este PC conoce (reportes locales + saltos), con título si hay."""
        out: dict[str, str] = {}
        d = self._data()
        for e in list(d.get("entradas") or []):
            if not isinstance(e, dict):
                continue
            vid = str(e.get("video") or "")[:11]
            if not P._ID.fullmatch(vid or ""):
                continue
            tit = str(e.get("titulo") or "").strip()[:180]
            if vid not in out or (tit and not out[vid]):
                out[vid] = tit
        try:
            import historial as H
            hist = H.Historial()
            for e in list(hist.entradas or []):
                if not isinstance(e, dict):
                    continue
                vid = str(e.get("video") or "")[:11]
                if not P._ID.fullmatch(vid or ""):
                    continue
                tit = str(e.get("titulo") or "").strip()[:180]
                if vid not in out or (tit and not out[vid]):
                    out[vid] = tit
        except Exception:
            pass
        return out

    def _buscar_tramos_video(self, vid: str) -> list[dict[str, Any]]:
        """Todos los tramos de un vídeo vía searchSegments (páginas de 10, con ignorados)."""
        out: list[dict[str, Any]] = []
        page = 0
        while page < 40:
            res = self._get(API_BUSCAR, {
                "videoID": vid,
                "categories": json.dumps(list(P.CATEGORIAS)),
                "ignored": "true",
                "page": str(page),
            })
            if not isinstance(res, dict):
                break
            segs = res.get("segments")
            if not isinstance(segs, list) or not segs:
                break
            out.extend(s for s in segs if isinstance(s, dict))
            try:
                total = int(res.get("segmentCount") or 0)
            except (TypeError, ValueError):
                total = 0
            if len(segs) < 10 or (total and len(out) >= total):
                break
            page += 1
        return out

    def _info_tramos(self, uuids: list[str]) -> dict[str, dict[str, Any]]:
        """segmentInfo por lotes de hasta 10 UUID → mapa UUID→info."""
        out: dict[str, dict[str, Any]] = {}
        limpios = [str(u)[:80] for u in uuids if str(u or "").strip()]
        for i in range(0, len(limpios), 10):
            lote = limpios[i:i + 10]
            res = self._get(API_INFO_TRAMO, {"UUIDs": json.dumps(lote)})
            for item in _lista_api(res):
                u = str(item.get("UUID") or item.get("uuid") or "")[:80]
                if u:
                    out[u] = item
        return out

    def _fila_online(self, info: dict[str, Any], titulo: str = "") -> dict[str, Any] | None:
        """Fila pública de un tramo visto en la base (sin userID privado)."""
        t = _tramo_api(info)
        if not t:
            return None
        uuid = str(t.get("uuid") or info.get("UUID") or "")[:80]
        if not uuid:
            return None
        vid = str(info.get("videoID") or info.get("video") or "")[:11]
        cat = str(t.get("categoria") or "")
        retirado = tramo_retirado(info)
        try:
            votos = int(info.get("votes") or 0)
        except (TypeError, ValueError):
            votos = 0
        tipo = P.NOMBRES.get(cat, cat or "Tramo")
        fila = {
            "video": vid,
            "titulo": str(titulo or "")[:180],
            "categoria": cat,
            "tipo": tipo,
            "inicio": round(float(t["inicio"]), 2),
            "fin": round(float(t["fin"]), 2),
            "rango": f'{fmt_reloj(t["inicio"])}–{fmt_reloj(t["fin"])}',
            "votos": votos,
            "uuid": uuid,
            "activo": not retirado,
            "estado": ESTADO_QUITADO if retirado else ESTADO_EN_BASE,
            "estado_texto": "Ya retirado" if retirado else ESTADOS_TEXTO[ESTADO_EN_BASE],
            "puede_quitar": not retirado,
        }
        url_sb = url_video_sb(vid)
        if url_sb:
            fila["url_sb"] = url_sb
        url_yt = url_youtube(vid)
        if url_yt:
            fila["url_yt"] = url_yt
        return fila

    def revisar_online(self, body: dict[str, Any] | None = None) -> dict[str, Any]:
        """Lista tramos tuyos en la base para los vídeos que este PC conoce.

        No scrapea sb.ltn.fi ni descarga el CSV. Solo searchSegments por vídeo
        conocido + segmentInfo de los UUID locales. Si falla la red, no oculta nada.
        """
        del body  # reservado; la acción no necesita parámetros
        d = self._data()
        uid, d = asegurar_user_id(d, self.file)
        huella = huella_publica(uid)
        videos = self._videos_conocidos()
        online: list[dict[str, Any]] = []
        vistos: set[str] = set()
        ahora = self.clock()
        try:
            # 1) UUID locales (también los quitados): segmentInfo por lotes.
            uuids_local: list[str] = []
            for e in list(d.get("entradas") or []):
                if not isinstance(e, dict):
                    continue
                u = str(e.get("uuid") or "")[:80]
                if u and u not in uuids_local:
                    uuids_local.append(u)
            infos = self._info_tramos(uuids_local) if uuids_local else {}
            for u, info in infos.items():
                if not self._autor_es_mio(info, uid):
                    continue
                vid = str(info.get("videoID") or "")[:11]
                tit = videos.get(vid, "")
                if not tit:
                    for e in list(d.get("entradas") or []):
                        if isinstance(e, dict) and str(e.get("uuid") or "")[:80] == u:
                            tit = str(e.get("titulo") or "")[:180]
                            break
                fila = self._fila_online(info, tit)
                if not fila:
                    continue
                vistos.add(u)
                online.append(fila)
                # Sincroniza historial local.
                if tramo_retirado(info):
                    indice, entrada = encontrar_entrada(d, {"uuid": u})
                    if entrada is not None and indice is not None and estado_de(entrada) != ESTADO_QUITADO:
                        d = apuntar_comprobacion(indice, ESTADO_QUITADO, ahora, uuid=u,
                                                 data=d, ruta=self.file)
                else:
                    indice, _ = encontrar_entrada(d, {"uuid": u})
                    if indice is None:
                        d = self._apuntar_tramo_online(info, u, data=d, ahora=ahora,
                                                       estado=ESTADO_EN_BASE, titulo=tit)
                    else:
                        d = apuntar_comprobacion(indice, ESTADO_EN_BASE, ahora, uuid=u,
                                                 data=d, ruta=self.file)

            # 2) searchSegments por cada vídeo conocido; quédate con los del autor.
            for vid, tit in videos.items():
                segs = self._buscar_tramos_video(vid)
                for info in segs:
                    u = str(info.get("UUID") or info.get("uuid") or "")[:80]
                    if not u or u in vistos:
                        continue
                    autor = str(info.get("userID") or info.get("userId") or "").strip()
                    if not autor or autor.lower() != huella.lower():
                        continue
                    # Asegura videoID en el dict (searchSegments a veces no lo trae).
                    if not info.get("videoID"):
                        info = dict(info)
                        info["videoID"] = vid
                    fila = self._fila_online(info, tit)
                    if not fila:
                        continue
                    vistos.add(u)
                    online.append(fila)
                    if tramo_retirado(info):
                        indice, entrada = encontrar_entrada(d, {"uuid": u})
                        if entrada is not None and indice is not None and estado_de(entrada) != ESTADO_QUITADO:
                            d = apuntar_comprobacion(indice, ESTADO_QUITADO, ahora, uuid=u,
                                                     data=d, ruta=self.file)
                        elif indice is None:
                            d = self._apuntar_tramo_online(info, u, data=d, ahora=ahora,
                                                           estado=ESTADO_QUITADO, titulo=tit)
                    else:
                        indice, _ = encontrar_entrada(d, {"uuid": u})
                        if indice is None:
                            d = self._apuntar_tramo_online(info, u, data=d, ahora=ahora,
                                                           estado=ESTADO_EN_BASE, titulo=tit)
                        else:
                            d = apuntar_comprobacion(indice, ESTADO_EN_BASE, ahora, uuid=u,
                                                     data=d, ruta=self.file)
        except ValueError:
            st = self.status()
            st["aviso"] = AVISO_REVISAR_RED
            st["revisado"] = False
            st["online"] = []
            return st

        # Activos primero; retirados al final.
        online.sort(key=lambda f: (0 if f.get("activo") else 1, str(f.get("titulo") or ""), float(f.get("inicio") or 0)))
        st = self.status()
        st["online"] = online
        st["revisado"] = True
        if online:
            st["aviso"] = AVISO_REVISAR_OK
            if any(not f.get("activo") for f in online):
                st["aviso_online"] = AVISO_ONLINE_NOTA
        else:
            st["aviso"] = AVISO_REVISAR_VACIO
        # No exponer huella privada ni userID de la API en la respuesta.
        blob = str(st)
        if uid in blob:
            # status() no debería llevarlo; por si acaso.
            pass
        return st

    def ficha(self, refrescar: bool = True) -> dict[str, Any]:
        """Datos públicos de la ficha. Si refrescar, pregunta el nombre y las cifras al servidor."""
        pub = ficha_local(self._data(), self.file)
        if refrescar:
            uid, d = asegurar_user_id(self._data(), self.file)
            info: Any = {}
            nom_res: Any = {}
            try:
                # La ficha pública se consulta con la huella, no con el id privado.
                info = self._get(API_INFO, {"publicUserID": pub["huella"]})
            except ValueError:
                info = {}
            try:
                nom_res = self._get(API_GET_NOMBRE, {"userID": uid})
            except ValueError:
                nom_res = {}
            h = pub["huella"]
            nombre = ""
            if isinstance(nom_res, dict):
                nombre = nombre_publico(str(nom_res.get("userName") or ""), h)
            if not nombre and isinstance(info, dict):
                nombre = nombre_publico(str(info.get("userName") or ""), h)
            if nombre and nombre != str(d.get("nombre") or ""):
                d = _guardar_nombre(nombre, d, self.file)
            if isinstance(info, dict):
                try:
                    if info.get("segmentCount") is not None:
                        pub["tramos"] = int(info.get("segmentCount") or 0)
                except (TypeError, ValueError):
                    pass
                try:
                    if info.get("minutesSaved") is not None:
                        mins = float(info.get("minutesSaved") or 0)
                        pub["ahorrado"] = round(mins, 2)
                        pub["ahorrado_texto"] = fmt_minutos(mins * 60.0)
                except (TypeError, ValueError):
                    pass
                try:
                    if info.get("viewCount") is not None:
                        pub["vistas"] = int(info.get("viewCount") or 0)
                except (TypeError, ValueError):
                    pass
                d = _guardar_cifras_red(pub, d, self.file)
            if nombre:
                pub.update(url_ficha(h, nombre))
            else:
                pub.update(url_ficha(h, pub.get("nombre") or ""))
        st = self.status()
        st.update(pub)
        return st

    def set_nombre(self, texto: str) -> dict[str, Any]:
        nom = validar_nombre(texto)
        uid, d = asegurar_user_id(self._data(), self.file)
        self._post(API_SET_NOMBRE, None, {"userID": uid, "username": nom})
        _guardar_nombre(nom, d, self.file)
        st = self.ficha(refrescar=False)
        st["aviso"] = "Nombre guardado. Puede tardar un rato en verse en la web."
        return st

    def _get(self, url: str, query: dict | None) -> Any:
        if self.get:
            return self.get(url, query)
        return _pedir_red(url, "GET", None, query)

    def _post(self, url: str, payload: dict | None, query: dict | None) -> Any:
        if self.post:
            return self.post(url, payload, query)
        return _pedir_red(url, "POST", payload, query)


def _post_red(url: str, payload: dict | None, query: dict | None) -> Any:
    """POST a SponsorBlock. El identificador va en el cuerpo o en la query; no se registra."""
    return _pedir_red(url, "POST", payload, query)


def _pedir_red(url: str, metodo: str = "POST", payload: dict | None = None,
               query: dict | None = None) -> Any:
    """Habla con SponsorBlock. La URL completa no se registra (lleva el identificador)."""
    destino = url
    if query:
        destino = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(query)
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"User-Agent": AGENTE, "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(destino, data=data, headers=headers, method=metodo)
    try:
        with urllib.request.urlopen(req, timeout=8) as res:
            raw = res.read(200_000).decode("utf-8")
            if not raw:
                return {}
            try:
                return json.loads(raw)
            except ValueError:
                return {"ok": True}
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return {}
        cuerpo = ""
        try:
            cuerpo = exc.read(2000).decode("utf-8", "replace")
        except Exception:
            pass
        if exc.code == 409:
            raise ValueError("Ese tramo ya estaba reportado") from None
        if exc.code == 429:
            raise ValueError("SponsorBlock pide esperar un momento") from None
        if exc.code == 403:
            raise ValueError((cuerpo or "SponsorBlock no aceptó la petición").strip()[:200]) from None
        if exc.code == 400:
            raise ValueError("SponsorBlock no aceptó los datos") from None
        raise ValueError("No se pudo hablar con SponsorBlock") from None
    except OSError:
        raise ValueError("Sin red para hablar con SponsorBlock") from None


def _titulos_mismo_video(a: str, b: str) -> bool:
    """True solo si a y b son de verdad el mismo vídeo (no basta una palabra).

    Antes bastaba compartir una palabra de más de 2 letras («oficial», el canal…):
    eso reutilizaba el id de un vídeo visto antes. Ahora hace falta igualdad /
    contención del título limpio, o casi todas las palabras significativas
    (y al menos dos, salvo títulos de una sola palabra larga).
    """
    la, lb = P._limpio(a), P._limpio(b)
    if not la or not lb:
        return False
    for cola in (
        " - youtube", " - google chrome", " - brave", " - mozilla firefox",
        " - microsoft edge", " - chromium", " — youtube",
    ):
        if la.endswith(cola):
            la = la[: -len(cola)].strip()
        if lb.endswith(cola):
            lb = lb[: -len(cola)].strip()
    if not la or not lb:
        return False
    if la == lb or la in lb or lb in la:
        return True
    ruido = {
        "youtube", "the", "and", "for", "with", "from", "official", "video",
        "del", "los", "las", "una", "uno", "por", "con", "que", "de", "la",
        "el", "en", "un", "y", "a", "al", "lo", "se", "su", "vs",
    }
    wa = {w for w in la.replace("-", " ").replace("|", " ").split()
          if len(w) > 2 and w not in ruido}
    wb = {w for w in lb.replace("-", " ").replace("|", " ").split()
          if len(w) > 2 and w not in ruido}
    if not wa or not wb:
        return False
    inter = wa & wb
    shorter = min(len(wa), len(wb))
    if shorter == 1:
        sola = next(iter(inter)) if inter else ""
        return bool(sola) and len(sola) >= 5 and len(wa) == 1 and len(wb) == 1
    # Al menos 2 palabras en común y ≥ 60 % del título más corto.
    need = max(2, (shorter * 3 + 4) // 5)
    return len(inter) >= need


def _vid_de_titulo(titulo: str) -> str:
    """Id guardado para este título, sin mezclar con el de otra ventana."""
    if not titulo:
        return ""
    limpio = P._limpio(titulo)
    hit = str(P.PATROCINIOS.titulos.get(limpio) or "")
    if hit:
        return hit
    for nom, idv in list(P.PATROCINIOS.titulos.items()):
        if nom and _titulos_mismo_video(titulo, nom):
            return str(idv or "")
    return ""


def _leer_id_linux(titulo: str) -> str:
    """En Linux, la barra de la ventana elegida (la que suena), sin traerla delante."""
    try:
        import platform
        if platform.system() != "Linux":
            return ""
        import linux_yt
        lin = getattr(linux_yt, "LINUX", None)
        if lin is None:
            return ""

        def leer() -> str:
            elegida = None
            try:
                sesiones = lin.sesiones()
            except Exception:  # noqa: BLE001
                sesiones = []
            vents = linux_yt.ventanas_youtube(lin.t)
            yt = linux_yt.elegir_ventana(vents, sesiones) if vents else None
            if titulo and vents:
                for marco, t, _act in vents:
                    if _titulos_mismo_video(titulo, t):
                        elegida = marco
                        break
            if elegida is None and yt is not None:
                elegida = yt[0]
            if elegida is None:
                return ""
            return linux_yt.barra_direcciones(lin.t, elegida)

        url = lin._atspi(leer)
        return P.video_id(url or "") or ""
    except Exception:
        return ""


def _foto_video(fresco: bool = False) -> dict[str, Any]:
    """Posición y título del reproductor; el id, del MISMO vídeo (0.96).

    Antes se mezclaba el título de control.youtube (a menudo el que suena) con
    PATROCINIOS.v.vid (otra ventana o un id viejo) sin comprobar que casaran.
    """
    titulo, vid, pos, dur = "", "", None, 0.0
    try:
        import control
        st = control.youtube("status") or {}
        titulo = str(st.get("title") or "")
        if st.get("pos") is not None:
            pos = float(st["pos"])
        dur = float(st.get("len") or 0)
    except Exception:
        st = {}
    v = getattr(P.PATROCINIOS, "v", {}) or {}
    v_titulo = str(v.get("titulo") or "")
    v_vid = str(v.get("vid") or v.get("vid_url") or "")
    # Solo el id de patrocinios si es del mismo título que estamos viendo.
    if titulo and v_vid and _titulos_mismo_video(titulo, v_titulo):
        vid = v_vid
    if not vid and titulo:
        vid = _vid_de_titulo(titulo)
    # 0.98: si control no ve YouTube ahora, no enseñar el título/id de un vídeo anterior
    # (el Panel decía «estás escuchando X» y el envío podía ir a otro).
    if not titulo:
        titulo = ""
        vid = vid or ""
    if not vid:
        # Preferimos la ventana de YouTube que está ahora, no un hwnd viejo de patrocinios.
        # 0.102: una sola llamada (ya prueba la ventana actual y después ese hwnd).
        vid = _leer_id(titulo, v.get("hwnd"), fresco)
    if not vid and platform.system() == "Linux":
        clave = "linux|" + P._limpio(titulo)
        ahora = time.monotonic()
        if fresco or ahora - _sin_barra.get(clave, -1e9) >= REINTENTO_BARRA:
            vid = _leer_id_linux(titulo)
            if vid:
                _sin_barra.pop(clave, None)
            else:
                _sin_barra[clave] = ahora
    return {"video": vid, "titulo": titulo, "pos": pos, "duracion": dur,
            "motivo": motivo_sin_video(vid, titulo, pos)}


def motivo_sin_video(vid: str, titulo: str, pos: Any) -> str:
    """Por qué no hay id (0.102): "" si lo hay, "sin_youtube" si este PC no ve ningún
    YouTube, "sin_direccion" si lo ve pero no pudo leer su dirección en el navegador."""
    if vid:
        return ""
    return "sin_direccion" if (titulo or pos is not None) else "sin_youtube"


AVISOS_VIDEO = {
    "sin_youtube": "Este PC no ve ningún YouTube abierto en el navegador. Ábrelo ahí y prueba otra vez.",
    "sin_direccion": (
        "Veo el vídeo, pero no pude leer su dirección en la barra del navegador. "
        "Sal de pantalla completa un momento (o deja la pestaña de YouTube a la vista) y prueba otra vez."
    ),
}

# 0.102: si la barra no se pudo leer, no se vuelve a recorrer la ventana en cada sondeo
# (Panel y móvil preguntan cada 3 s): se espera este rato. Al enviar se lee siempre.
REINTENTO_BARRA = 4.0
_sin_barra: dict[str, float] = {}


def _lector() -> Any:
    """El lector de la barra de direcciones: el MISMO para todos (mando.MANDO).

    Hasta la 0.101 se creaba un mando.Mando() nuevo en cada lectura. En Windows eso
    arrancaba un PowerShell nuevo cada vez (y se quedaba 2 min abierto): con el sondeo
    de cada 3 s se juntaban decenas, cada uno recorría la ventana entera sin la caché
    de la barra y muchas veces no contestaba en el plazo: «no pude asegurar qué vídeo».
    """
    import mando
    return mando.MANDO


def _leer_id(titulo: str, hwnd: Any, fresco: bool = False) -> str:
    """Lee el id en la barra del navegador, sin traer la ventana delante.

    Si el hwnd no sirve (pantalla completa, ventana distinta), prueba la
    ventana de YouTube que control.py ve ahora, igual que «Seguir en el móvil».
    """
    try:
        candidatos: list[str] = []
        h0 = str(hwnd or "")
        if h0.isdigit():
            candidatos.append(h0)
        try:
            import control
            with control._lock:
                row = control._find_youtube_unlocked()
            if row:
                h2 = str(row.get("id") or "")
                if h2.isdigit() and h2 not in candidatos:
                    # La ventana actual primero, para no leer un hwnd de otro vídeo.
                    candidatos.insert(0, h2)
                titulo = titulo or str(row.get("title") or "")
        except Exception:
            pass
        clave = "|".join(candidatos) + "|" + P._limpio(titulo)
        ahora = time.monotonic()
        if not fresco and ahora - _sin_barra.get(clave, -1e9) < REINTENTO_BARRA:
            return ""
        lector = _lector()
        for h in candidatos:
            try:
                url = lector.direccion(h)
            except Exception:
                url = ""
            vid = P.video_id(url or "") or ""
            if vid:
                if titulo:
                    try:
                        P.PATROCINIOS._recuerda(P._limpio(titulo), vid)
                    except Exception:
                        pass
                _sin_barra.pop(clave, None)
                return vid
        if candidatos:
            if len(_sin_barra) > 50:
                _sin_barra.clear()
            _sin_barra[clave] = ahora
        return ""
    except Exception:
        return ""


def _atras_sin_foco(segundos: float) -> dict[str, Any]:
    """Retrocede con los controles multimedia, sin foco ni ratón."""
    import control
    st = {}
    try:
        st = control.youtube("status") or {}
    except Exception:
        st = {}
    titulo = str(st.get("title") or "")
    pos = float(st.get("pos") or 0)
    to = max(0.0, pos - segundos)
    if platform.system() == "Windows" and titulo:
        import mando
        if mando.MANDO.smtc(titulo, "rel", -abs(segundos)):
            return {"ok": True, "pos": to, "via": "smtc"}
        try:
            if mando.MANDO.ir(titulo, to).get("ok"):
                return {"ok": True, "pos": to, "via": "smtc"}
        except Exception:
            pass
    if platform.system() == "Linux":
        try:
            import shutil, subprocess
            if shutil.which("playerctl"):
                # posición absoluta en microsegundos
                r = subprocess.run(
                    ["playerctl", "-p", "chromium,chrome,firefox,brave,vivaldi,google-chrome",
                     "position", str(to)],
                    capture_output=True, timeout=3,
                )
                if r.returncode == 0:
                    return {"ok": True, "pos": to, "via": "mpris"}
        except Exception:
            pass
    raise ValueError("No pude retroceder sin traer YouTube delante")


REPORTES = Reportes()


def status() -> dict[str, Any]:
    return REPORTES.status()


def resumen() -> dict[str, Any]:
    return REPORTES.resumen()


def ficha() -> dict[str, Any]:
    return REPORTES.ficha()


def hacer(body: dict[str, Any]) -> dict[str, Any]:
    acc = str(body.get("accion") or "estado")
    if acc in ("estado", "status", ""):
        return REPORTES.status(fresco=body.get("fresco") is True)
    if acc == "atras":
        return REPORTES.atras(body.get("s") if body.get("s") is not None else REBOBINAR)
    if acc == "enviar":
        return REPORTES.enviar(body)
    if acc == "comprobar":
        return REPORTES.comprobar(body)
    if acc == "quitar":
        return REPORTES.quitar(body)
    if acc == "revisar_online":
        return REPORTES.revisar_online(body)
    if acc == "votar":
        return REPORTES.votar(body)
    if acc in ("ficha", "usuario"):
        return REPORTES.ficha()
    if acc == "nombre":
        return REPORTES.set_nombre(str(body.get("nombre") or body.get("texto") or ""))
    raise ValueError("Acción no válida")
