"""LaZoo 0.80: pausar YouTube y la música al recibir una llamada.

Si te llaman al móvil o al PC (Telegram, WhatsApp u otras), se pausa YouTube
y el resto de la música; al colgar, vuelve como estaba. No se abre ninguna
ventana ni se mueve el ratón. El volumen general del PC no se toca, para no
silenciar la propia llamada.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

import sigues

AJUSTE = "silencio_llamada"
PHONE_TTL = 20.0
TICK = 0.45
HOLD_PC = 0.6  # la señal del PC debe mantenerse un instante (evita un blip)

# Programas de llamada (nativos). No se pausan sus propias sesiones.
APPS_LLAMADA = (
    "telegram", "whatsapp", "discord", "teams", "skype", "zoom", "signal",
    "slack", "element", "wire", "threema", "viber", "line", "facetime",
    "msteams", "ms-teams",
)

NAVEGADORES = (
    "chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "chromium",
    "edge", "googlechrome", "chrome.exe", "msedgewebview2",
)

# Títulos de una llamada (español, inglés y algunos más). No coinciden con
# «grabar un audio» ni con el chat normal.
PALABRAS_LLAMADA = (
    "incoming call", "outgoing call", "voice call", "video call", "group call",
    "ongoing call", "in a call", "is calling", "calling you",
    "whatsapp call", "telegram call", "voice connected", "in voice chat",
    "llamada entrante", "llamada saliente", "llamada de voz", "llamada de vídeo",
    "llamada de video", "videollamada", "llamada en curso", "en llamada",
    "te está llamando", "está llamando", "llamada de whatsapp", "llamada de telegram",
    "appel entrant", "appel vidéo", "appel video", "eingehender anruf", "videoanruf",
    "chiamata in arrivo", "videochiamata",
)

# En una pestaña del navegador hace falta algo más concreto que «WhatsApp».
PESTANAS_LLAMADA = (
    "meet.google", "google meet", "meet –", "meet -", "meet —",
    "zoom meeting", "jitsi meet", "teams meeting", "teams |", " | microsoft teams",
)

# AudioManager de Android (los mismos números del sistema).
MODO_NORMAL = 0
MODO_RINGTONE = 1
MODO_IN_CALL = 2
MODO_IN_COMMUNICATION = 3
# AudioSource: voz en una llamada frente a un recado de voz (micrófono / reconocimiento).
FUENTE_MIC = 1
FUENTE_VOZ_RECONOCIMIENTO = 6
FUENTE_VOZ_COMUNICACION = 7


def _clave(nombre: str) -> str:
    n = (nombre or "").lower()
    n = n.replace(".exe", "").replace(" ", "").replace("-", "").replace("_", "")
    if n.endswith("desktop"):
        n = n[:-7]
    return n


def es_app_de_llamada(nombre: str) -> bool:
    n = _clave(nombre)
    if not n or n in ("lineage",):
        return False
    for a in APPS_LLAMADA:
        a2 = _clave(a)
        if not a2 or len(a2) < 4 and n != a2:
            continue
        if n == a2 or n.startswith(a2) or (len(a2) >= 5 and a2.startswith(n)):
            return True
    return False


def es_navegador(nombre: str) -> bool:
    n = _clave(nombre)
    return any(n == _clave(b) or n.startswith(_clave(b)) for b in NAVEGADORES)


def es_youtube_sesion(app: str, titulo: str) -> bool:
    t = (titulo or "").lower()
    a = (app or "").lower()
    if "youtube music" in t:
        return False
    return "youtube" in t or "youtube" in a


def es_modo_llamada(modo: int) -> bool:
    """True si el móvil está sonando o en una llamada (AudioManager.getMode)."""
    try:
        m = int(modo)
    except (TypeError, ValueError):
        return False
    return m in (MODO_RINGTONE, MODO_IN_CALL, MODO_IN_COMMUNICATION)


def es_nota_de_voz(modo: int, fuente: int | None = None) -> bool:
    """Un recado de voz suele quedarse en MODE_NORMAL y usar el micrófono, no VOICE_COMMUNICATION."""
    if es_modo_llamada(modo):
        return False
    if fuente in (FUENTE_MIC, FUENTE_VOZ_RECONOCIMIENTO) and int(modo or 0) == MODO_NORMAL:
        return True
    return False


def es_llamada_ventana(app: str, titulo: str) -> bool:
    """True solo si el título habla de una llamada, no de un chat o un recado."""
    tit = " ".join((titulo or "").lower().split())
    if not tit:
        return False
    palabra = any(p in tit for p in PALABRAS_LLAMADA)
    if not palabra:
        if es_navegador(app) and any(p in tit for p in PESTANAS_LLAMADA):
            return True
        return False
    if es_app_de_llamada(app) or es_navegador(app):
        return True
    # El nombre de la app va en el título («WhatsApp Call», «Llamada de Telegram»).
    if any(_clave(a) and _clave(a) in _clave(tit) for a in APPS_LLAMADA if len(_clave(a)) >= 5):
        return True
    return False


def hay_llamada_audio(captura: list[str], reproduccion: list[str],
                      roles: list[str] | None = None) -> bool:
    """Llamada nativa: el mismo programa captura y reproduce (tú hablas y escuchas).

    Un recado de voz casi siempre es solo captura. En un navegador no basta el
    audio a dos bandas (WhatsApp Web al grabar un audio también abre el micrófono):
    ahí hace falta el título.
    """
    for r in roles or []:
        if str(r).lower().strip() in ("phone", "communication", "comm"):
            return True
    cap = {_clave(x) for x in captura if _clave(x)}
    rec = {_clave(x) for x in reproduccion if _clave(x)}
    for a in cap & rec:
        # Reconstruir un nombre mínimo para el filtro (la clave ya está normalizada).
        if es_app_de_llamada(a) and not es_navegador(a):
            return True
    return False


def hay_llamada_en(ventanas: list[dict[str, Any] | tuple[str, str]] | None,
                   captura: list[str] | None = None,
                   reproduccion: list[str] | None = None,
                   roles: list[str] | None = None) -> bool:
    if hay_llamada_audio(captura or [], reproduccion or [], roles):
        return True
    for item in ventanas or []:
        if isinstance(item, dict):
            app, titulo = str(item.get("app") or item.get("proceso") or ""), str(item.get("titulo") or item.get("title") or "")
        else:
            app, titulo = str(item[0] if item else ""), str(item[1] if item and len(item) > 1 else "")
        if es_llamada_ventana(app, titulo):
            return True
    return False


# --- ajustes (como despierto.py) ------------------------------------------------

def _ajustes_ruta() -> Path | None:
    try:
        return sigues._ajustes_file()
    except Exception:
        return None


def _ajustes() -> dict[str, Any]:
    ruta = _ajustes_ruta()
    try:
        if ruta and ruta.is_file():
            return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    return {}


def _guardar(data: dict[str, Any]) -> None:
    ruta = _ajustes_ruta()
    if not ruta:
        return
    with sigues._SAVE_LOCK:
        actual = _ajustes()
        actual.update(data)
        tmp = ruta.with_name(ruta.name + ".tmp")
        try:
            ruta.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(actual, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(ruta)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass


# --- pausar / reanudar sin robar el foco ----------------------------------------

def _sesiones() -> list[dict[str, Any]]:
    try:
        import medios
        filas = medios.sesiones_ya()
        if filas:
            return list(filas)
        got = medios.WATCH.get()
        return list(got or [])
    except Exception:
        return []


def _pausar_una(item: dict[str, Any]) -> bool:
    """Pausa una sesión por los controles multimedia, sin foco ni ratón."""
    app = str(item.get("app") or "")
    titulo = str(item.get("title") or "")
    if platform.system() == "Windows":
        try:
            import mando
            if titulo.strip() and mando.Mando().smtc(titulo, "pause"):
                return True
        except Exception:
            return False
        return False
    if platform.system() == "Linux" and shutil.which("playerctl") and app:
        try:
            r = subprocess.run(["playerctl", "-p", app, "pause"],
                               capture_output=True, timeout=3)
            return r.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False
    return False


def _reanudar_una(item: dict[str, Any]) -> bool:
    app = str(item.get("app") or "")
    titulo = str(item.get("title") or "")
    if platform.system() == "Windows":
        try:
            import mando
            if titulo.strip() and mando.Mando().smtc(titulo, "play"):
                return True
        except Exception:
            return False
        return False
    if platform.system() == "Linux" and shutil.which("playerctl") and app:
        try:
            r = subprocess.run(["playerctl", "-p", app, "play"],
                               capture_output=True, timeout=3)
            return r.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False
    return False


def snapshot_y_pausar(sesiones: list[dict[str, Any]] | None = None,
                      pausar: Callable[[dict[str, Any]], bool] | None = None) -> list[dict[str, Any]]:
    """Guarda las sesiones que estaban en play y las pausa. Si ya estaban en pausa, no se tocan."""
    pausar = pausar or _pausar_una
    snap: list[dict[str, Any]] = []
    for row in sesiones if sesiones is not None else _sesiones():
        if str(row.get("status") or "").lower() != "playing":
            continue
        app = str(row.get("app") or "")
        titulo = str(row.get("title") or "")
        if es_app_de_llamada(app) and not es_navegador(app):
            continue
        item = {"app": app, "title": titulo, "youtube": es_youtube_sesion(app, titulo)}
        if pausar(item):
            snap.append(item)
    return snap


def reanudar_snapshot(snap: list[dict[str, Any]],
                      reanudar: Callable[[dict[str, Any]], bool] | None = None) -> None:
    reanudar = reanudar or _reanudar_una
    for item in list(snap or []):
        try:
            reanudar(item)
        except Exception:
            pass


# --- detector del PC -------------------------------------------------------------

SCRIPT = Path(__file__).resolve().parent / "llamada.ps1"


def _linux_ventanas() -> list[dict[str, str]]:
    filas: list[dict[str, str]] = []
    if shutil.which("wmctrl"):
        try:
            out = subprocess.run(["wmctrl", "-lx"], capture_output=True, text=True, timeout=2)
            for line in out.stdout.splitlines():
                # id desktop class host title
                parts = line.split(None, 4)
                if len(parts) < 5:
                    continue
                clase = parts[2].split(".")[-1]
                filas.append({"app": clase, "titulo": parts[4]})
        except (OSError, subprocess.SubprocessError):
            pass
    return filas


def _pactl_bloques(kind: str) -> list[dict[str, str]]:
    if not shutil.which("pactl"):
        return []
    try:
        out = subprocess.run(["pactl", "list", kind], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return []
    bloques: list[dict[str, str]] = []
    cur: dict[str, str] = {}
    for line in (out.stdout or "").splitlines():
        if re.match(r"^(Source Output|Sink Input) #", line):
            if cur:
                bloques.append(cur)
            cur = {}
            continue
        m = re.search(r"application\.process\.binary\s*=\s*\"([^\"]+)\"", line)
        if m:
            cur["binary"] = m.group(1)
            continue
        m = re.search(r"application\.name\s*=\s*\"([^\"]+)\"", line)
        if m:
            cur.setdefault("name", m.group(1))
            continue
        m = re.search(r"media\.role\s*=\s*\"([^\"]+)\"", line)
        if m:
            cur["role"] = m.group(1)
    if cur:
        bloques.append(cur)
    return bloques


def _linux_sonda() -> dict[str, Any]:
    caps, recs, roles = [], [], []
    for b in _pactl_bloques("source-outputs"):
        caps.append(b.get("binary") or b.get("name") or "")
        if b.get("role"):
            roles.append(b["role"])
    for b in _pactl_bloques("sink-inputs"):
        recs.append(b.get("binary") or b.get("name") or "")
        if b.get("role"):
            roles.append(b["role"])
    return {"ventanas": _linux_ventanas(), "captura": caps, "reproduccion": recs, "roles": roles}


class _SondaWindows:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.proc: subprocess.Popen | None = None
        self.data: dict[str, Any] = {"ventanas": [], "captura": [], "reproduccion": []}
        self.at = 0.0
        self.broken = False

    def leer(self) -> dict[str, Any] | None:
        if self.broken or platform.system() != "Windows" or not SCRIPT.is_file():
            return None
        with self.lock:
            if not self.proc or self.proc.poll() is not None:
                try:
                    self.proc = subprocess.Popen(
                        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                         "-File", str(SCRIPT), "-Parent", str(os.getpid())],
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                        text=True, encoding="utf-8", errors="replace",
                    )
                except OSError:
                    self.broken = True
                    return None
                threading.Thread(target=self._read, args=(self.proc,), daemon=True, name="lazo-llamada").start()
        end = time.time() + 2.0
        while not self.at and time.time() < end and not self.broken:
            time.sleep(0.05)
        if time.time() - self.at > 8:
            return None
        return dict(self.data)

    def _read(self, proc: subprocess.Popen) -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if not isinstance(data, dict):
                continue
            with self.lock:
                self.data = {
                    "ventanas": list(data.get("ventanas") or []),
                    "captura": list(data.get("captura") or []),
                    "reproduccion": list(data.get("reproduccion") or []),
                }
                self.at = time.time()


_SONDA_WIN = _SondaWindows()


def sonda_pc() -> dict[str, Any] | None:
    """Lectura del PC (ventanas + audio). None si en este sistema no se puede."""
    if platform.system() == "Windows":
        return _SONDA_WIN.leer()
    if platform.system() == "Linux":
        return _linux_sonda()
    return None


# --- estado ----------------------------------------------------------------------

class Silencio:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.disabled = False
        self._on = True
        self._loaded = False
        self._movil: dict[str, float] = {}  # who -> caduca (monotonic)
        self._pc = False
        self._pc_desde = 0.0
        self._activo = False
        self._snap: list[dict[str, Any]] = []
        self._sonda: Callable[[], dict[str, Any] | None] = sonda_pc
        self._pausar = _pausar_una
        self._reanudar = _reanudar_una
        self._ahora = time.monotonic
        self._sesiones = _sesiones

    def _cargar(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        v = _ajustes().get(AJUSTE)
        if v is None:
            self._on = True
        else:
            self._on = bool(v)

    def set_on(self, on: Any = None) -> dict[str, Any]:
        self._cargar()
        if on is not None:
            self._on = bool(on)
            _guardar({AJUSTE: self._on})
            if not self._on:
                self._soltar(forzar=True)
        return self.status()

    def status(self) -> dict[str, Any]:
        self._cargar()
        with self.lock:
            movil = any(exp > self._ahora() for exp in self._movil.values())
            return {
                "on": False if self.disabled else self._on,
                "activo": self._activo,
                "movil": movil,
                "pc": self._pc,
            }

    def aviso_movil(self, who: str, on: Any) -> dict[str, Any]:
        """El móvil avisa de una llamada (o manda un latido mientras sigue)."""
        self._cargar()
        who = str(who or "")[:40]
        with self.lock:
            if on:
                self._movil[who] = self._ahora() + PHONE_TTL
            else:
                self._movil.pop(who, None)
        self.tick()
        return self.status()

    def aviso_desconexion(self, who: str = "") -> None:
        """Si el móvil se va a mitad de una llamada, no dejar el PC en silencio para siempre."""
        with self.lock:
            if who:
                self._movil.pop(str(who)[:40], None)
            else:
                self._movil.clear()
        self.tick()

    def _hay_movil(self) -> bool:
        now = self._ahora()
        muertos = [w for w, exp in self._movil.items() if exp <= now]
        for w in muertos:
            self._movil.pop(w, None)
        return any(exp > now for exp in self._movil.values())

    def _hay_pc(self) -> bool:
        try:
            data = self._sonda() if self._sonda else None
        except Exception:
            data = None
        if not data:
            hay = False
        else:
            hay = hay_llamada_en(
                data.get("ventanas"),
                data.get("captura") or [],
                data.get("reproduccion") or [],
                data.get("roles") or [],
            )
        now = self._ahora()
        if hay:
            if not self._pc_desde:
                self._pc_desde = now
            self._pc = (now - self._pc_desde) >= HOLD_PC
        else:
            self._pc_desde = 0.0
            self._pc = False
        return self._pc

    def _aplicar(self) -> None:
        filas = []
        try:
            filas = list(self._sesiones() or [])
        except Exception:
            filas = []
        self._snap = snapshot_y_pausar(filas, self._pausar)
        self._activo = True

    def _soltar(self, forzar: bool = False) -> None:
        if not self._activo and not forzar:
            self._snap = []
            return
        snap, self._snap = self._snap, []
        self._activo = False
        reanudar_snapshot(snap, self._reanudar)

    def tick(self) -> dict[str, Any]:
        self._cargar()
        if self.disabled or not self._on:
            with self.lock:
                if self._activo:
                    self._soltar(forzar=True)
            return self.status()
        # La sonda del PC puede tardar: fuera del candado de estado.
        try:
            pc = self._hay_pc()
        except Exception:
            pc = False
        with self.lock:
            hay = self._hay_movil() or pc
            if hay and not self._activo:
                self._aplicar()
            elif hay and self._activo and not self._snap:
                # El lector de sesiones aún no estaba listo: reintenta pausar.
                self._aplicar()
            elif not hay and self._activo:
                self._soltar()
        return self.status()


SILENCIO = Silencio()
_watch_started = False


def watch() -> None:
    """Hilo que mira el PC y caduca el aviso del móvil."""
    global _watch_started
    if os.environ.get("LAZO_SIN_LLAMADA") == "1":
        SILENCIO.disabled = True
        return
    if "unittest" in sys.modules or "pytest" in sys.modules:
        return
    if _watch_started:
        return
    _watch_started = True

    def loop() -> None:
        while True:
            try:
                SILENCIO.tick()
            except Exception:
                pass
            time.sleep(TICK)

    threading.Thread(target=loop, name="lazo-silencio-llamada", daemon=True).start()
