"""Pastilla de Milkilla VJ: votar y reportar lo que se ve desde el móvil, sin el mando.

Milkilla (t128 o posterior) escucha en 127.0.0.1:8791, solo para programas de este mismo PC. El móvil nunca
habla con ella: habla con LaZoo (sellado y aprobado, como todo) y LaZoo le pasa el reporte. Nada sale a internet.
"""
from __future__ import annotations

import json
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
            "oscura", "luminosa", "auto")  # 0.103: el mood (Milkilla t139 o posterior)
# 0.103: «Mood al revés». No se le manda a Milkilla: LaZoo lee el mood en /estado y manda oscura o luminosa.
MOOD_REVES = "mood_reves"

# Sin proxy del sistema: esto no puede salir del PC.
_abridor = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Cerrada(Exception):
    """Milkilla no está abierta (o es anterior a la t128)."""


def _pedir(ruta: str, cuerpo: dict[str, Any] | None = None) -> dict[str, Any]:
    datos = None if cuerpo is None else json.dumps(cuerpo, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(f"http://127.0.0.1:{PUERTO}{ruta}", data=datos,
                                 headers={"X-Milkilla": "1", "Content-Type": "application/json"})
    try:
        with _abridor.open(req, timeout=ESPERA) as res:
            out = json.loads(res.read(65536).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise ValueError("Milkilla no ha entendido el reporte" if exc.code < 500 else "Milkilla está ocupada, prueba otra vez") from exc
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
    return out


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


def hacer(body: dict[str, Any]) -> dict[str, Any]:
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
