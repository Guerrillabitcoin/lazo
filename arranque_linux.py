"""LaZoo 0.109: arrancar con la sesión en Linux, y que se sepa por qué si no arranca.

Lo llama ~/.config/autostart/lazoo.desktop («Iniciar con el sistema» en el menú del icono). Antes el
escritorio llamaba directamente a la bandeja, una sola vez: si en ese instante aún no había pantalla,
o si la bandeja se caía, LaZoo no estaba y nadie decía nada.

    1. Espera a que haya escritorio (hasta ESPERA_ESCRITORIO s); si hace falta, pregunta a systemd
       por DISPLAY y WAYLAND_DISPLAY.
    2. Si LaZoo ya está abierto en ese puerto, no abre otro.
    3. Abre la bandeja y, si se cae, la vuelve a abrir (hasta INTENTOS veces). Si la cierras tú, no.
    4. Apunta lo que pasó en ~/.cache/lazoo/arranque.log, y desde la 0.112 también lo que LaZoo
       escribiría en una consola (sin el PIN ni nada de lo que copias).

Solo biblioteca estándar. Nada sale a internet.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent
PUERTO = 8787
ESPERA_ESCRITORIO = 60.0
INTENTOS = 5
PAUSA = 4.0          # s entre intentos (crece: 4, 8, 12…)
TOPE_LOG = 100_000   # bytes: al pasar, el registro empieza de nuevo
ESTABLE = 120.0      # s abierto: ya no cuenta como fallo al arrancar
VARIABLES = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP",
             "DBUS_SESSION_BUS_ADDRESS")


def ruta_log(env: Any = None) -> Path:
    env = os.environ if env is None else env
    base = env.get("XDG_CACHE_HOME") or os.path.join(env.get("HOME") or str(Path.home()), ".cache")
    return Path(base) / "lazoo" / "arranque.log"


def apuntar(texto: str, ruta: Path | None = None, nuevo: bool = False) -> None:
    ruta = ruta or ruta_log()
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        if nuevo and ruta.exists() and ruta.stat().st_size > TOPE_LOG:
            ruta.unlink()
        with open(ruta, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {texto}\n")
        os.chmod(ruta, 0o600)
    except OSError:
        pass


def ultimo_arranque(ruta: Path | None = None) -> str:
    """La última línea del registro, para «Propiedades» ("" si nunca arrancó solo)."""
    try:
        lineas = [x for x in (ruta or ruta_log()).read_text(encoding="utf-8").splitlines() if x[:2] == "20"]
        return lineas[-1] if lineas else ""
    except OSError:
        return ""


def hay_escritorio(env: Any) -> bool:
    return bool(env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"))


def entorno_de_systemd(run: Callable[..., Any] = subprocess.run) -> dict[str, str]:
    """Las variables del escritorio que la sesión ha dejado en systemd --user."""
    try:
        r = run(["systemctl", "--user", "show-environment"], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return {}
    out: dict[str, str] = {}
    for linea in (r.stdout or "").splitlines():
        k, igual, v = linea.partition("=")
        if igual and k in VARIABLES and v and not v.startswith("$'"):
            out[k] = v
    return out


def esperar_escritorio(env: dict[str, str], tope: float = ESPERA_ESCRITORIO,
                       systemd: Callable[[], dict[str, str]] = entorno_de_systemd,
                       reloj: Callable[[], float] = time.monotonic, dormir: Callable[[float], None] = time.sleep) -> bool:
    fin = reloj() + tope
    while not hay_escritorio(env):
        for k, v in systemd().items():
            env.setdefault(k, v)
        if hay_escritorio(env):
            break
        if reloj() >= fin:
            return False
        dormir(1.0)
    return True


def ya_abierto(puerto: int = PUERTO) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", puerto), timeout=1):
            return True
    except OSError:
        return False


def orden(puerto: int = PUERTO) -> list[str]:
    return [sys.executable, str(ROOT / "bandeja_linux.py"), "--sin-ventana", "--port", str(puerto)]


def motivo(codigo: int) -> str:
    if codigo < 0:
        return f"se cayó (señal {-codigo})"
    return {1: "no pudo abrir el puerto o falló al empezar", 2: "no encontró GTK o la pantalla"}.get(
        codigo, f"terminó con código {codigo}")


def main(argv: list[str] | None = None, env: dict[str, str] | None = None,
         abrir: Callable[..., int] | None = None, abierto: Callable[[int], bool] = ya_abierto,
         esperar: Callable[[dict[str, str]], bool] = esperar_escritorio,
         reloj: Callable[[], float] = time.monotonic, dormir: Callable[[float], None] = time.sleep) -> int:
    env = dict(os.environ) if env is None else env
    log = ruta_log(env)
    apuntar(f"LaZoo arranca con la sesión ({ROOT})", log, nuevo=True)
    if not esperar(env):
        apuntar(f"No hay escritorio después de {ESPERA_ESCRITORIO:.0f} s: no arranca.", log)
        return 2
    env["PYTHONFAULTHANDLER"] = "1"  # si se cae, en el registro queda dónde
    # 0.112: lo que LaZoo iría escribiendo en una consola (quién conecta, qué PC controla este, qué
    # tardó) también se guarda, al momento y sin el PIN. Antes se tiraba y no había forma de saber
    # por qué el otro PC decía «no responde».
    env["PYTHONUNBUFFERED"] = "1"
    env["LAZO_SIN_PIN"] = "1"

    def lanzar(cmd: list[str], entorno: dict[str, str]) -> int:
        try:
            salida: Any = open(log, "a", encoding="utf-8")
        except OSError:
            salida = subprocess.DEVNULL
        errores = salida
        try:
            return subprocess.call(cmd, env=entorno, cwd=str(ROOT), stdout=salida, stderr=errores)
        finally:
            if errores is not subprocess.DEVNULL:
                errores.close()

    abrir = abrir or lanzar
    for n in range(1, INTENTOS + 1):
        if abierto(PUERTO):
            apuntar(f"El puerto {PUERTO} ya está en uso (LaZoo ya abierto): no se abre otro.", log)
            return 0
        apuntar(f"Abriendo LaZoo (intento {n} de {INTENTOS}).", log)
        t = reloj()
        codigo = abrir(orden(), env)
        if codigo in (0, -2, -15):  # cerrado desde el menú o al cerrar la sesión
            apuntar("LaZoo se cerró con normalidad.", log)
            return 0
        apuntar(f"LaZoo {motivo(codigo)} a los {reloj() - t:.0f} s.", log)
        if n < INTENTOS:
            dormir(PAUSA if reloj() - t > ESTABLE else PAUSA * n)
    apuntar("Demasiados intentos: ábrelo a mano desde el menú de aplicaciones.", log)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
