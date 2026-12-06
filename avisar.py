"""0.91: avisar a SponsorBlock, horas después, de que se ha saltado un tramo.

Solo se encola tras un salto real y completo, si la opción está encendida (apagada
de serie). El aviso lleva únicamente el identificador del corte, nunca el vídeo ni
el usuario. Se acumula en este PC y se envía agrupado al cabo de unas 2–4 horas.
"""
from __future__ import annotations

import json
import os
import random
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

import recordar
import sigues

API = "https://sponsor.ajay.app/api/viewedVideoSponsorTime"
CLAVE = "avisar_salto"  # en ajustes.json
ARCHIVO = "avisos-salto.json"
MIN_ESPERA = 2 * 3600
MAX_ESPERA = 4 * 3600
REINTENTO_MIN = 30 * 60
REINTENTO_MAX = 60 * 60
MAX_REINTENTOS = 5
MAX_COLA = 200
VISTAZO = 30.0
_UUID = re.compile(r"^[A-Za-z0-9_-]{8,80}$")


def _agente() -> str:
    try:
        v = (Path(__file__).resolve().parent / "VERSION.txt").read_text(encoding="utf-8").strip().splitlines()[0].strip()
        if v:
            return "LaZoo/" + v
    except OSError:
        pass
    return "LaZoo/0.97"


AGENTE = _agente()


def _uuid_ok(valor: Any) -> str:
    u = str(valor or "").strip()
    return u if _UUID.match(u) else ""


class Avisos:
    def __init__(self, ajustes: Path | None = None, cola: Path | None = None,
                 clock: Callable[[], float] = time.time,
                 azar: Callable[[float, float], float] | None = None,
                 post: Callable[[str], Any] | None = None) -> None:
        self.ajustes = ajustes
        self.cola = cola
        self.clock = clock
        self.azar = azar or random.uniform
        self.post = post
        self.lock = threading.Lock()
        self._ya: set[str] = set()
        self._hilo: threading.Thread | None = None
        self._parar = threading.Event()

    def _ajustes_path(self) -> Path:
        return self.ajustes if self.ajustes is not None else (recordar.data_dir() / "ajustes.json")

    def _cola_path(self) -> Path:
        return self.cola if self.cola is not None else (recordar.data_dir() / ARCHIVO)

    def encendido(self) -> bool:
        p = self._ajustes_path()
        try:
            data = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
            return bool(data.get(CLAVE, False))
        except (OSError, ValueError):
            return False

    def status(self) -> dict[str, Any]:
        """Solo el interruptor. Sin cola, sin identificadores."""
        return {"avisar": self.encendido()}

    def set_on(self, on: object) -> dict[str, Any]:
        activo = bool(on)
        p = self._ajustes_path()
        with sigues._SAVE_LOCK:
            try:
                p.parent.mkdir(parents=True, exist_ok=True)
                data: dict[str, Any] = {}
                if p.is_file():
                    try:
                        data = json.loads(p.read_text(encoding="utf-8"))
                    except ValueError:
                        data = {}
                data[CLAVE] = activo
                tmp = p.with_name(f"{p.name}.{os.getpid()}.a.tmp")
                tmp.write_text(json.dumps(data), encoding="utf-8")
                os.replace(tmp, p)
            except OSError:
                pass
        if not activo:
            self._vaciar()
        return self.status()

    def apuntar(self, uuid: str, ahora: float | None = None) -> bool:
        """Encola el corte si la opción está on, el salto fue real y no se había apuntado."""
        u = _uuid_ok(uuid)
        if not u or not self.encendido():
            return False
        now = self.clock() if ahora is None else ahora
        with self.lock:
            if u in self._ya:
                return False
            data = self._leer()
            items = list(data.get("items") or [])
            if any(str(it.get("u") or "") == u for it in items):
                self._ya.add(u)
                return False
            if len(items) >= MAX_COLA:
                return False
            if not items:
                espera = float(self.azar(MIN_ESPERA, MAX_ESPERA))
                data["enviar_a"] = now + max(MIN_ESPERA, espera)
            items.append({"u": u, "t": round(now, 1)})
            data["items"] = items
            self._escribir(data)
            self._ya.add(u)
        return True

    def enviar_pendientes(self, ahora: float | None = None) -> int:
        """Si ya pasó el plazo, envía los avisos (solo el UUID). No hace nada si está apagado."""
        if not self.encendido():
            return 0
        now = self.clock() if ahora is None else ahora
        with self.lock:
            data = self._leer()
            items = list(data.get("items") or [])
            try:
                cuando = float(data.get("enviar_a") or 0)
            except (TypeError, ValueError):
                cuando = 0.0
            if not items or cuando > now:
                return 0
            pendientes = list(items)
            enviar_a = cuando
        enviados = 0
        hechos: set[str] = set()
        fallos: dict[str, int] = {}
        for it in pendientes:
            u = _uuid_ok(it.get("u"))
            if not u:
                continue
            try:
                self._mandar(u)
            except Exception:
                n = int(it.get("n") or 0) + 1
                if n < MAX_REINTENTOS:
                    fallos[u] = n
                else:
                    hechos.add(u)
                continue
            enviados += 1
            hechos.add(u)
            self._ya.add(u)
        with self.lock:
            data = self._leer()
            quedan: list[dict[str, Any]] = []
            for it in list(data.get("items") or []):
                u = _uuid_ok(it.get("u"))
                if not u or u in hechos:
                    continue
                if u in fallos:
                    fila = dict(it)
                    fila["n"] = fallos[u]
                    quedan.append(fila)
                else:
                    quedan.append(it)
            if quedan:
                data["items"] = quedan
                if fallos:
                    data["enviar_a"] = now + float(self.azar(REINTENTO_MIN, REINTENTO_MAX))
                self._escribir(data)
            else:
                self._vaciar_locked()
        return enviados

    def vigilar(self) -> None:
        """Hilo que, de vez en cuando, envía la cola si ya toca. No arranca al importar."""
        if self._hilo and self._hilo.is_alive():
            return
        self._parar.clear()

        def _bucle() -> None:
            while not self._parar.wait(VISTAZO):
                try:
                    self.enviar_pendientes()
                except Exception:
                    pass

        self._hilo = threading.Thread(target=_bucle, name="lazo-avisar-salto", daemon=True)
        self._hilo.start()

    def _mandar(self, uuid: str) -> None:
        if self.post:
            self.post(uuid)
            return
        destino = API + "?" + urllib.parse.urlencode({"UUID": uuid})
        headers = {"User-Agent": AGENTE, "Accept": "application/json"}
        req = urllib.request.Request(destino, data=b"", headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=8) as res:
                res.read(2000)
                if res.status and int(res.status) >= 400:
                    raise ValueError("no se pudo avisar")
        except urllib.error.HTTPError as exc:
            # 404: el corte ya no está; no se reintenta. El resto se deja para más tarde.
            if exc.code == 404:
                return
            raise ValueError("no se pudo avisar") from None

    def _leer(self) -> dict[str, Any]:
        p = self._cola_path()
        try:
            data = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _escribir(self, data: dict[str, Any]) -> None:
        p = self._cola_path()
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, p)
            try:
                if os.name != "nt":
                    os.chmod(p, 0o600)
            except OSError:
                pass
        except OSError:
            pass

    def _vaciar(self) -> None:
        with self.lock:
            self._vaciar_locked()

    def _vaciar_locked(self) -> None:
        self._ya.clear()
        p = self._cola_path()
        try:
            if p.is_file():
                p.unlink()
        except OSError:
            pass


AVISOS = Avisos()


def encendido() -> bool:
    return AVISOS.encendido()


def status() -> dict[str, Any]:
    return AVISOS.status()


def set_on(on: object) -> dict[str, Any]:
    return AVISOS.set_on(on)


def apuntar(uuid: str, ahora: float | None = None) -> bool:
    return AVISOS.apuntar(uuid, ahora=ahora)


def enviar_pendientes(ahora: float | None = None) -> int:
    return AVISOS.enviar_pendientes(ahora=ahora)


def vigilar() -> None:
    AVISOS.vigilar()
