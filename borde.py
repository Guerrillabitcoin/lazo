"""LaZoo 0.79: cambiar de PC llevando el ratón al borde del conjunto de pantallas.

No se salta entre las pantallas de un mismo PC, solo al salir de todo el conjunto,
hacia el PC que hayas colocado en el esquema de Dispositivos. El portapapeles
(texto e imágenes) va y vuelve, igual que con Ctrl+Alt+L.

El esquema se edita en el Panel (Dispositivos). La opción está apagada hasta que
colocas el otro PC a un lado. Se puede apagar después sin perder la colocación.

0.101: el vigilante solo salta a ids que siguen en «otros PCs». Ids viejos de
re-emparejes en el mapa hacían que el salto fallara siempre (pedía un id inexistente).
"""

from __future__ import annotations

import os
import sys
import threading
import time
from typing import Any, Callable

LADOS = ("izquierda", "derecha", "arriba", "abajo")
OPUESTO = {"izquierda": "derecha", "derecha": "izquierda", "arriba": "abajo", "abajo": "arriba"}
CODIGO_LADO = {"izquierda": 0, "derecha": 1, "arriba": 2, "abajo": 3}
LADO_DE = {v: k for k, v in CODIGO_LADO.items()}
# Un momento en el borde, o unos movimientos seguidos ahí (el ratón «empuja» aunque no avance).
ESPERA_S = 0.28
EMPUJES = 4
ESQUINA = 12  # px: en las esquinas no se cambia (así no choca con la barra de tareas)
FRANJA = 8    # px: el borde no es un solo píxel (en Ubuntu el dock de la izquierda tapa x=0)
# Al entrar, el puntero tiene que quedar más adentro que FRANJA y, a ser posible, más
# adentro que un dock típico de Ubuntu (48–64 px), para que se vea y no quede en la
# franja. Si XFlush no espera y QueryPointer lee aún la posición vieja (en medio de la
# pantalla), la histéresis de vuelta se armaba y, al ver luego el borde, se mandaba
# EN_BORDE: Windows cerraba la sesión («cerrado») a los 0,28–0,7 s. Ctrl+Alt+L sí iba
# (no manda ENTRAR). confirmar_entrada sincroniza y, si sigue en la franja, entra más.
ENTRADA_DENTRO = 64
TOPE_DENTRO = 80
CERCANIA = 64  # px: cerca del borde exterior, el vigilante mira más a menudo
TICK_CERCA = 0.016
TICK_LEJOS = 0.12  # 0.85: lejos del borde (o con el borde apagado) se consulta menos el servidor X
MARGEN = 40   # px hacia adentro antes de poder volver (si no, rebotaría al entrar)


def caja(pantallas: list[dict[str, Any]]) -> dict[str, int] | None:
    """El rectángulo que envuelve todas las pantallas de un PC (el «set»)."""
    filas = [p for p in pantallas or [] if _ok_pantalla(p)]
    if not filas:
        return None
    x1 = min(int(p["x"]) for p in filas)
    y1 = min(int(p["y"]) for p in filas)
    x2 = max(int(p["x"]) + int(p["w"]) for p in filas)
    y2 = max(int(p["y"]) + int(p["h"]) for p in filas)
    return {"x": x1, "y": y1, "w": x2 - x1, "h": y2 - y1}


def _ok_pantalla(p: Any) -> bool:
    if not isinstance(p, dict):
        return False
    try:
        w, h = int(p["w"]), int(p["h"])
    except (KeyError, TypeError, ValueError):
        return False
    return w > 0 and h > 0 and abs(int(p.get("x", 0))) < 100_000 and abs(int(p.get("y", 0))) < 100_000


def limpiar_pantallas(raw: Any) -> list[dict[str, Any]]:
    """Solo x,y,w,h,n,primary: para guardar o mandar a otro PC (sin rutas ni nombres)."""
    out: list[dict[str, Any]] = []
    for p in raw or []:
        if not _ok_pantalla(p):
            continue
        fila = {"x": int(p["x"]), "y": int(p["y"]), "w": int(p["w"]), "h": int(p["h"]),
                "primary": bool(p.get("primary"))}
        if p.get("n"):
            try:
                fila["n"] = int(p["n"])
            except (TypeError, ValueError):
                pass
        out.append(fila)
        if len(out) >= 6:
            break
    return out


def lado_ok(lado: Any) -> str:
    t = str(lado or "").strip().lower()
    if t not in LADOS:
        raise ValueError("lado no válido")
    return t


def invertir(lado: str) -> str:
    return OPUESTO[lado_ok(lado)]


def largo(c: dict[str, int], lado: str) -> int:
    lado = lado_ok(lado)
    return int(c["h"] if lado in ("izquierda", "derecha") else c["w"])


def along_de(c: dict[str, int], lado: str, x: int, y: int) -> int:
    """Posición a lo largo del borde (0 = arriba en un borde vertical, 0 = izquierda en uno horizontal)."""
    lado = lado_ok(lado)
    if lado in ("izquierda", "derecha"):
        return int(y) - int(c["y"])
    return int(x) - int(c["x"])


def proyectar(along: int, origen: int, destino: int) -> int:
    """0.79: el punto del borde se reparte en proporción (arriba con arriba, abajo con abajo),
    aunque las pantallas no midan lo mismo."""
    o = max(1, int(origen) - 1)
    d = max(1, int(destino) - 1)
    a = max(0, min(int(along), o))
    return int(round(a * d / o))


def punto_en_borde(x: int, y: int, c: dict[str, int], lado: str, esquina: int = ESQUINA,
                   franja: int = FRANJA) -> bool:
    """True si (x,y) está en el borde exterior de ese lado, no en una esquina.

    franja: no hace falta el último píxel (el dock de Ubuntu suele ocupar la
    franja izquierda y el puntero se queda a unos px de x=0). No es el ancho
    entero del dock: si lo fuera, pulsar un icono cambiaría de PC.
    """
    if c is None:
        return False
    lado = lado_ok(lado)
    x, y = int(x), int(y)
    x1, y1, x2, y2 = c["x"], c["y"], c["x"] + c["w"] - 1, c["y"] + c["h"] - 1
    if x < x1 or x > x2 or y < y1 or y > y2:
        return False
    m = max(0, int(esquina))
    f = max(0, int(franja))
    if lado in ("izquierda", "derecha"):
        if y < y1 + m or y > y2 - m:
            return False
        return x <= x1 + f if lado == "izquierda" else x >= x2 - f
    if x < x1 + m or x > x2 - m:
        return False
    return y <= y1 + f if lado == "arriba" else y >= y2 - f



def cerca_del_contorno(x: int, y: int, c: dict[str, int] | None, margen: int = CERCANIA) -> bool:
    """True si el puntero está cerca de algún borde exterior del conjunto de pantallas."""
    if not c:
        return False
    x, y = int(x), int(y)
    x1, y1 = int(c["x"]), int(c["y"])
    x2, y2 = x1 + int(c["w"]) - 1, y1 + int(c["h"]) - 1
    m = max(0, int(margen))
    return x <= x1 + m or x >= x2 - m or y <= y1 + m or y >= y2 - m



def punto_de(c: dict[str, int], lado: str, along: int, dentro: int | None = None) -> tuple[int, int]:
    """Un punto en ese borde, más adentro que la franja, para que no rebote al entrar."""
    lado = lado_ok(lado)
    if dentro is None:
        dentro = ENTRADA_DENTRO
    d = max(0, min(int(dentro), TOPE_DENTRO))
    if lado in ("izquierda", "derecha"):
        y = int(c["y"]) + max(0, min(int(along), max(0, int(c["h"]) - 1)))
        x = int(c["x"]) + d if lado == "izquierda" else int(c["x"]) + int(c["w"]) - 1 - d
        return x, y
    x = int(c["x"]) + max(0, min(int(along), max(0, int(c["w"]) - 1)))
    y = int(c["y"]) + d if lado == "arriba" else int(c["y"]) + int(c["h"]) - 1 - d
    return x, y


def confirmar_entrada(x: int, y: int, c: dict[str, int], lado: str,
                      colocar: Callable[..., Any] | None = None,
                      leer: Callable[[], tuple[int, int] | None] | None = None) -> tuple[int, int]:
    """Tras colocar el puntero al entrar, comprueba dónde está de verdad.

    Si sigue en la franja (el warp no llegó, o el dock lo dejó en el borde), lo
    mete más adentro. Devuelve la posición confirmada (o la última que se pidió).
    """
    colocar = colocar or poner_cursor
    leer = leer or leer_cursor

    def _cerca(p: tuple[int, int] | None, tx: int, ty: int, holgura: int = 16) -> bool:
        return p is not None and abs(p[0] - tx) <= holgura and abs(p[1] - ty) <= holgura

    pos = leer()
    if _cerca(pos, x, y) and not punto_en_borde(pos[0], pos[1], c, lado):
        return pos
    try:
        colocar(x, y)
    except Exception:  # noqa: BLE001
        pass
    pos = leer()
    if pos is not None and not punto_en_borde(pos[0], pos[1], c, lado):
        return pos
    along = along_de(c, lado, x, y)
    x2, y2 = punto_de(c, lado, along, dentro=TOPE_DENTRO)
    try:
        colocar(x2, y2)
    except Exception:  # noqa: BLE001
        pass
    pos = leer()
    return pos or (x2, y2)


def costura(c: dict[str, int], lado: str) -> dict[str, Any]:
    """El segmento del set por el que se cambia (para pintarlo en el esquema)."""
    lado = lado_ok(lado)
    x, y, w, h = int(c["x"]), int(c["y"]), int(c["w"]), int(c["h"])
    if lado == "derecha":
        return {"lado": lado, "x1": x + w, "y1": y, "x2": x + w, "y2": y + h}
    if lado == "izquierda":
        return {"lado": lado, "x1": x, "y1": y, "x2": x, "y2": y + h}
    if lado == "arriba":
        return {"lado": lado, "x1": x, "y1": y, "x2": x + w, "y2": y}
    return {"lado": lado, "x1": x, "y1": y + h, "x2": x + w, "y2": y + h}


def colocar_grupo(este: dict[str, int], pantallas: list[dict[str, Any]], lado: str) -> list[dict[str, Any]]:
    """Las pantallas del otro PC, pegadas a este set por ese lado (arriba de los dos cajas alineados)."""
    lado = lado_ok(lado)
    otro = caja(pantallas)
    if otro is None:
        return []
    if lado == "derecha":
        dx, dy = este["x"] + este["w"] - otro["x"], este["y"] - otro["y"]
    elif lado == "izquierda":
        dx, dy = este["x"] - (otro["x"] + otro["w"]), este["y"] - otro["y"]
    elif lado == "arriba":
        dx, dy = este["x"] - otro["x"], este["y"] - (otro["y"] + otro["h"])
    else:
        dx, dy = este["x"] - otro["x"], este["y"] + este["h"] - otro["y"]
    out = []
    for p in limpiar_pantallas(pantallas):
        q = dict(p)
        q["x"] = int(p["x"]) + dx
        q["y"] = int(p["y"]) + dy
        out.append(q)
    return out


def cruzar(este: dict[str, int], otro: dict[str, int], lado: str, x: int, y: int) -> dict[str, Any]:
    """Al salir de `este` por `lado` en (x,y): dónde aparece en `otro` (borde contrario, en proporción)."""
    lado = lado_ok(lado)
    dest = invertir(lado)
    along = proyectar(along_de(este, lado, x, y), largo(este, lado), largo(otro, dest))
    px, py = punto_de(otro, dest, along)
    return {"lado": dest, "along": along, "x": px, "y": py}


def mapa_vacio() -> dict[str, Any]:
    return {"pcs": {}}


def limpiar_mapa(raw: Any) -> dict[str, Any]:
    """{pcs: {id: {lado, pantallas}}} sin basura. ids de como mucho 40 caracteres."""
    out: dict[str, Any] = {"pcs": {}}
    pcs = raw.get("pcs") if isinstance(raw, dict) else None
    if not isinstance(pcs, dict):
        return out
    for pid, fila in list(pcs.items())[:20]:
        ident = str(pid)[:40]
        if not ident or not isinstance(fila, dict):
            continue
        try:
            lado = lado_ok(fila.get("lado"))
        except ValueError:
            continue
        out["pcs"][ident] = {"lado": lado, "pantallas": limpiar_pantallas(fila.get("pantallas"))}
    return out


def podar_mapa(mapa: Any, conocidos: Any) -> dict[str, Any]:
    """0.101: quita del esquema los ids que ya no están en «otros PCs» (emparejes viejos).

    Si la lista de conocidos viene vacía (aún no hay otros PCs, o pruebas), no se toca
    el mapa: vaciarlo borraría colocaciones válidas en tests y al emparejar el primero.
    """
    limpio = limpiar_mapa(mapa)
    if not conocidos:
        return limpio
    ids = {str(x) for x in conocidos}
    return {"pcs": {pid: fila for pid, fila in limpio["pcs"].items() if pid in ids}}


def ids_de_pcs(lista: Any) -> set[str]:
    """Ids de la lista de PCs controlables (otros-pcs.json)."""
    out: set[str] = set()
    for p in lista or []:
        if isinstance(p, dict) and p.get("id"):
            out.add(str(p["id"])[:40])
        elif isinstance(p, str) and p:
            out.add(str(p)[:40])
    return out


class Empuje:
    """Cuenta el rato en el borde y los movimientos que no avanzan (el «empujón»)."""

    def __init__(self, espera: float = ESPERA_S, empujes: int = EMPUJES) -> None:
        self.espera = float(espera)
        self.empujes = max(1, int(empujes))
        self.reset()

    def reset(self) -> None:
        self._desde = 0.0
        self._n = 0
        self._lado = ""

    def tocar(self, en_borde: bool, t: float, lado: str = "", movio: bool = True) -> bool:
        """True cuando ya toca cambiar. Si se sale del borde, se reinicia."""
        if not en_borde:
            self.reset()
            return False
        if lado and self._lado and lado != self._lado:
            self.reset()
        self._lado = lado or self._lado
        if self._desde == 0.0:
            self._desde = t
            self._n = 1 if movio else 0
            return False
        if movio:
            self._n += 1
        # Un rato + unos movimientos, o mantenerlo un poco más sin mover (por si el sistema no
        # avisa de un empujón que no desplaza el puntero).
        return ((t - self._desde) >= self.espera and self._n >= self.empujes) or (t - self._desde) >= self.espera * 2.5


class Histeresis:
    """Al entrar por un borde, hay que alejarse un poco antes de poder volver por el mismo."""

    def __init__(self, margen: int = MARGEN) -> None:
        self.margen = max(1, int(margen))
        self.dentro = False

    def reset(self) -> None:
        self.dentro = False

    def listo(self, x: int, y: int, c: dict[str, int], lado: str) -> bool:
        if c is None:
            return False
        if self.dentro:
            return True
        # «Dentro» = ya no está en la franja del borde de entrada.
        if not _cerca_del_borde(x, y, c, lado, self.margen):
            self.dentro = True
            return True
        return False


def _cerca_del_borde(x: int, y: int, c: dict[str, int], lado: str, margen: int) -> bool:
    lado = lado_ok(lado)
    x1, y1, x2, y2 = c["x"], c["y"], c["x"] + c["w"] - 1, c["y"] + c["h"] - 1
    if x < x1 or x > x2 or y < y1 or y > y2:
        return False
    if lado == "izquierda":
        return x <= x1 + margen
    if lado == "derecha":
        return x >= x2 - margen
    if lado == "arriba":
        return y <= y1 + margen
    return y >= y2 - margen


# --- Pantallas de este PC (y, con suerte, de un Linux con Wayland) ---------------------------

PANTALLAS_VALEN = 20.0  # s que se recuerdan en Linux (0.112)
_pant_lock = threading.Lock()
_pant: list[Any] = [None, 0.0]


def pantallas_de_este(fresco: bool = False) -> list[dict[str, Any]]:
    """Las pantallas de este PC. 0.112: en Linux se recuerdan PANTALLAS_VALEN s. Preguntarlo es
    lanzar `xrandr` (o hablar con XWayland, que en una sesión Wayland puede tener que arrancar): se
    hacía en cada sincronización con otro PC (cada 5 s), cada vez que se colocaba el puntero y,
    lo peor, antes de contestar al PC que empieza a controlar este."""
    recordar = sys.platform.startswith("linux") and "unittest" not in sys.modules
    if recordar and not fresco:
        filas, cuando = _pant
        if filas is not None and time.monotonic() - cuando < (PANTALLAS_VALEN if filas else 3.0):
            return [dict(f) for f in filas]
    with _pant_lock:
        if recordar and not fresco:  # otro hilo acaba de preguntarlo
            filas, cuando = _pant
            if filas is not None and time.monotonic() - cuando < (PANTALLAS_VALEN if filas else 3.0):
                return [dict(f) for f in filas]
        filas = _pantallas_ahora()
        if recordar:
            _pant[:] = [[dict(f) for f in filas], time.monotonic()]
    return filas


def _pantallas_ahora() -> list[dict[str, Any]]:
    try:
        import control

        rows = control.list_screens()
        if rows:
            return limpiar_pantallas(rows)
    except Exception:  # noqa: BLE001
        pass
    if sys.platform.startswith("linux"):
        return _linux_pantallas()
    return []


def _linux_pantallas() -> list[dict[str, Any]]:
    """Si xrandr no está (Wayland puro), se prueba wlr-randr o kscreen-doctor."""
    import shutil
    import subprocess

    def run(cmd: list[str]) -> str:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=2,
                               env={**os.environ, "LC_ALL": "C"})
            return r.stdout if r.returncode == 0 else ""
        except (OSError, subprocess.TimeoutExpired):
            return ""

    if shutil.which("wlr-randr"):
        rows = parse_wlr_randr(run(["wlr-randr"]))
        if rows:
            return rows
    if shutil.which("kscreen-doctor"):
        rows = parse_kscreen_doctor(run(["kscreen-doctor", "-o"]))
        if rows:
            return rows
    return _x_pantallas()


def _x_pantallas() -> list[dict[str, Any]]:
    """0.109: sin el programa xrandr, las pantallas se preguntan a X (o XWayland) directamente."""
    if not os.environ.get("DISPLAY"):
        return []
    try:
        import ctypes as C

        x11, d = _x_display()
        if not d:
            return []
        xr = C.CDLL("libXrandr.so.2")

        class Monitor(C.Structure):
            _fields_ = [("name", C.c_ulong), ("primary", C.c_int), ("automatic", C.c_int), ("noutput", C.c_int),
                        ("x", C.c_int), ("y", C.c_int), ("w", C.c_int), ("h", C.c_int), ("mw", C.c_int),
                        ("mh", C.c_int), ("outputs", C.c_void_p)]

        xr.XRRGetMonitors.restype = C.POINTER(Monitor)
        xr.XRRGetMonitors.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.POINTER(C.c_int)]
        xr.XRRFreeMonitors.argtypes = [C.c_void_p]
        with _x_lock:
            if _x_cerrado or _x_disp is not d:
                return []
            n = C.c_int(0)
            ms = xr.XRRGetMonitors(d, x11.XDefaultRootWindow(d), 1, C.byref(n))
            if not ms:
                return []
            rows = [{"n": i + 1, "x": ms[i].x, "y": ms[i].y, "w": ms[i].w, "h": ms[i].h,
                     "primary": bool(ms[i].primary)} for i in range(max(0, n.value))]
            xr.XRRFreeMonitors(ms)
        return limpiar_pantallas(rows)
    except (OSError, AttributeError):
        return []


def parse_wlr_randr(text: str) -> list[dict[str, Any]]:
    """Un bloque por pantalla: el nombre, luego una línea '  current WxH px, pos x y' o 'Position'."""
    rows: list[dict[str, Any]] = []
    nombre, primary = "", False
    for line in (text or "").splitlines():
        if line and not line.startswith(" ") and not line.startswith("\t"):
            nombre, primary = line.split()[0] if line.split() else "", False
            continue
        low = line.strip().lower()
        if "made primary" in low or low == "primary: yes":
            primary = True
        # «current 1920x1080 px, position 0,0» (wlr-randr 0.4) o «  1920x1080 px, pos 0 0»
        if "px" in low and ("pos" in low or "current" in low or "position" in low):
            geo = _geo_wlr(line)
            if geo:
                geo["primary"] = primary or not rows
                geo["name"] = nombre
                rows.append(geo)
    return limpiar_pantallas(rows)


def _geo_wlr(line: str) -> dict[str, int] | None:
    import re

    m = re.search(r"(\d{2,5})x(\d{2,5}).*?(?:pos(?:ition)?)[ ,]+(-?\d+)[ ,x]+(-?\d+)", line, re.I)
    if not m:
        return None
    return {"w": int(m.group(1)), "h": int(m.group(2)), "x": int(m.group(3)), "y": int(m.group(4))}


def parse_kscreen_doctor(text: str) -> list[dict[str, Any]]:
    """Líneas 'Output: 1 ...' y 'Geometry: 0,0 1920x1080'."""
    import re

    rows: list[dict[str, Any]] = []
    primary = False
    for line in (text or "").splitlines():
        low = line.strip().lower()
        if low.startswith("output:"):
            primary = "primary" in low
        m = re.search(r"geometry:\s*(-?\d+)\s*,\s*(-?\d+)\s+(\d+)x(\d+)", low)
        if m:
            rows.append({"x": int(m.group(1)), "y": int(m.group(2)), "w": int(m.group(3)),
                         "h": int(m.group(4)), "primary": primary or not rows})
    return limpiar_pantallas(rows)


# --- Cursor de este PC -----------------------------------------------------------------------

def _dpi_windows() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        u = ctypes.WinDLL("user32")
        u.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        u.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        if not u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4)):
            u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-3))
    except (AttributeError, OSError):
        pass


def leer_cursor() -> tuple[int, int] | None:
    """Posición actual del puntero, en las mismas coordenadas que las pantallas. None si no se puede."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes as wt

            _dpi_windows()
            u = ctypes.WinDLL("user32")
            u.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
            p = wt.POINT()
            if u.GetCursorPos(ctypes.byref(p)):
                return int(p.x), int(p.y)
        except (OSError, AttributeError):
            return None
        return None
    if sys.platform.startswith("linux"):
        if _wayland():  # 0.109: XWayland contesta con una posición vieja; solo valen las franjas
            import borde_wayland

            return borde_wayland.FRANJAS.leer()
        return _linux_cursor()
    return None


def _wayland() -> bool:
    try:
        import borde_wayland

        return borde_wayland.es_wayland()
    except Exception:  # noqa: BLE001
        return False


def _franjas(quien: str, lados: Any) -> None:
    """0.109: en Wayland, las franjas que avisan de que el puntero está en el borde."""
    if _wayland():
        import borde_wayland

        borde_wayland.FRANJAS.quiere(quien, lados)


def poner_cursor(x: int, y: int) -> bool:
    """Coloca el puntero. Tras volver de otro PC, en el borde por el que se salió."""
    x, y = int(x), int(y)
    if sys.platform == "win32":
        try:
            import ctypes

            _dpi_windows()
            u = ctypes.WinDLL("user32")
            u.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
            return bool(u.SetCursorPos(x, y))
        except (OSError, AttributeError):
            return False
    if sys.platform.startswith("linux"):
        if _wayland():  # 0.109: XWarpPointer en XWayland decía que sí y no movía nada
            import linux_kvm

            return linux_kvm.ABSOLUTO.ir(x, y, caja(pantallas_de_este())) or _ydotool_ir_a(x, y)
        return _linux_ir_a(x, y)
    return False


# Una sola conexión X para leer y colocar el puntero. Abrir y cerrar en cada
# tick (~60/s) cargaba el servidor X (el escritorio parpadeaba) y, al arrancar
# el control en otro hilo, XCloseDisplay podía morir con SIGSEGV (Python 3.14
# lo deja en el aviso: «sigsev in xclosedisplay»).
_x_lock = threading.RLock()
_x_lib: Any = None
_x_disp: Any = None
_x_hilos = False
_x_cerrado = False
_x_atexit = False


def asegurar_hilos_x11(x11: Any = None) -> None:
    """XInitThreads una sola vez, antes de cualquier XOpenDisplay en otro hilo."""
    global _x_hilos
    if _x_hilos:
        return
    import ctypes

    with _x_lock:
        if _x_hilos:
            return
        lib = x11
        if lib is None:
            lib = ctypes.CDLL("libX11.so.6")
        lib.XInitThreads.restype = ctypes.c_int
        try:
            lib.XInitThreads()
        except Exception:  # noqa: BLE001
            pass
        _x_hilos = True


def _x_preparar(x11: Any) -> None:
    import ctypes

    v = ctypes.c_void_p
    ul, i, ui = ctypes.c_ulong, ctypes.c_int, ctypes.c_uint
    x11.XOpenDisplay.restype = v
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XCloseDisplay.restype = i
    x11.XCloseDisplay.argtypes = [v]
    x11.XDefaultRootWindow.restype = ul
    x11.XDefaultRootWindow.argtypes = [v]
    x11.XQueryPointer.restype = i
    x11.XQueryPointer.argtypes = [v, ul, ctypes.POINTER(ul), ctypes.POINTER(ul),
                                  ctypes.POINTER(i), ctypes.POINTER(i), ctypes.POINTER(i),
                                  ctypes.POINTER(i), ctypes.POINTER(ui)]
    x11.XWarpPointer.argtypes = [v, ul, ul, i, i, ui, ui, i, i]
    x11.XFlush.restype = i
    x11.XFlush.argtypes = [v]
    x11.XSync.restype = i
    x11.XSync.argtypes = [v, i]


def _x_display() -> tuple[Any, Any]:
    """Reutiliza la conexión. No se cierra al leer el puntero."""
    global _x_lib, _x_disp, _x_atexit, _x_cerrado
    import atexit
    import ctypes

    with _x_lock:
        if _x_disp and not _x_cerrado:
            return _x_lib, _x_disp
        x11 = ctypes.CDLL("libX11.so.6")
        asegurar_hilos_x11(x11)
        _x_preparar(x11)
        d = x11.XOpenDisplay(None)
        if not d:
            return x11, None
        _x_lib, _x_disp, _x_cerrado = x11, d, False
        if not _x_atexit:
            atexit.register(_x_cerrar)
            _x_atexit = True
        return x11, d


def _x_cerrar() -> None:
    """Cierra la conexión una sola vez, en un solo hilo. Un segundo cierre es no-op."""
    global _x_disp, _x_cerrado
    import ctypes

    with _x_lock:
        if _x_cerrado or not _x_disp or _x_lib is None:
            _x_disp = None
            _x_cerrado = True
            return
        d = _x_disp
        _x_disp = None
        _x_cerrado = True
        try:
            _x_lib.XCloseDisplay(ctypes.c_void_p(d))
        except Exception:  # noqa: BLE001
            pass


def _reset_x11_para_pruebas() -> None:
    """Solo para tests: suelta la conexión de mentira sin tocar un Display real."""
    global _x_lib, _x_disp, _x_hilos, _x_cerrado
    with _x_lock:
        _x_lib = None
        _x_disp = None
        _x_hilos = False
        _x_cerrado = False


def _linux_cursor() -> tuple[int, int] | None:
    try:
        x11, d = _x_display()
        if not d:
            return None
        with _x_lock:
            if _x_cerrado or _x_disp is not d:
                return None
            return _xquery(x11, d)
    except (OSError, AttributeError):
        return None


def _xquery(x11: Any, d: Any) -> tuple[int, int] | None:
    import ctypes

    ul, i, ui = ctypes.c_ulong, ctypes.c_int, ctypes.c_uint
    rx, ry, cx, cy = i(), i(), i(), i()
    r, c, mask = ul(), ul(), ui()
    if not x11.XQueryPointer(d, x11.XDefaultRootWindow(d), ctypes.byref(r), ctypes.byref(c),
                             ctypes.byref(rx), ctypes.byref(ry), ctypes.byref(cx), ctypes.byref(cy),
                             ctypes.byref(mask)):
        return None
    return int(rx.value), int(ry.value)


def _linux_ir_a(x: int, y: int) -> bool:
    try:
        x11, d = _x_display()
        if not d:
            return _ydotool_ir_a(x, y)
        with _x_lock:
            if _x_cerrado or _x_disp is not d:
                return _ydotool_ir_a(x, y)
            x11.XWarpPointer(d, 0, x11.XDefaultRootWindow(d), 0, 0, 0, 0, int(x), int(y))
            try:
                x11.XSync(d, 0)  # XFlush no espera: QueryPointer podía leer la posición anterior
            except Exception:  # noqa: BLE001
                x11.XFlush(d)
            return True
    except (OSError, AttributeError):
        return _ydotool_ir_a(x, y)


def _ydotool_ir_a(x: int, y: int) -> bool:
    """Wayland, último recurso: ydotool 1.x `mousemove --absolute`. No siempre está."""
    import shutil
    import subprocess

    exe = shutil.which("ydotool")
    if not exe:
        return False
    try:
        r = subprocess.run([exe, "mousemove", "--absolute", "-x", str(int(x)), "-y", str(int(y))],
                           capture_output=True, timeout=1)
        return r.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


# --- Ajustes y esquema del Panel -------------------------------------------------------------

def ver(ajustes: Any = None, pcs: list[dict[str, Any]] | None = None,
        pantallas: list[dict[str, Any]] | None = None, nombre_este: str = "") -> dict[str, Any]:
    """Lo que pinta el Panel: este PC, los demás, las costuras y si se puede encender."""
    import pcapc

    aj = ajustes if ajustes is not None else pcapc.AJUSTES
    local = limpiar_pantallas(pantallas if pantallas is not None else pantallas_de_este())
    este = caja(local)
    mapa = limpiar_mapa(getattr(aj, "mapa", None) or mapa_vacio())
    lista = pcs if pcs is not None else pcapc.PCS.listar()
    conocidos = {str(p["id"]): p for p in lista}
    colocados: list[dict[str, Any]] = []
    costuras: list[dict[str, Any]] = []
    for pid, fila in mapa["pcs"].items():
        pc = conocidos.get(pid)
        if pc is None:
            continue
        panta = fila.get("pantallas") or []
        grupo = colocar_grupo(este, panta, fila["lado"]) if este and panta else []
        item = {"id": pid, "nombre": pc.get("nombre") or pc.get("host") or pid, "lado": fila["lado"],
                "pantallas": grupo or panta, "sin_medida": not bool(panta)}
        colocados.append(item)
        if este:
            s = costura(este, fila["lado"])
            s["id"] = pid
            s["nombre"] = item["nombre"]
            costuras.append(s)
    sueltos = [{"id": p["id"], "nombre": p.get("nombre") or p.get("host") or p["id"]}
               for p in lista if p["id"] not in mapa["pcs"]]
    aviso_linux = aviso_wayland(bool(getattr(aj, "borde", False)) and bool(colocados))
    return {
        "on": bool(getattr(aj, "borde", False)),
        "puede": bool(colocados),
        "este": {"nombre": nombre_este or (aj.nombre_propio() if hasattr(aj, "nombre_propio") else "") or "Este PC",
                 "pantallas": local},
        "pcs": colocados,
        "sueltos": sueltos,
        "costuras": costuras,
        "aviso": ("Mantén el ratón un momento en el borde naranja, o empújalo un poco, para pasar "
                  "al otro PC. El portapapeles (texto e imágenes) va contigo, igual que con "
                  f"{getattr(aj, 'tecla', 'Ctrl+Alt+L')}. Entre las pantallas de este PC no se cambia."
                  + (f" {aviso_linux}" if aviso_linux else "")),
    }


def aviso_wayland(encendido: bool, puede: Callable[[], tuple[bool, str]] | None = None, franjas: Any = None) -> str:
    """0.109: en un Linux con Wayland, por qué no se podría salir de este PC por el borde ("" = todo bien)."""
    if not encendido or not _wayland():
        return ""
    try:
        import borde_wayland
        import linux_kvm

        ok, motivo = (puede or linux_kvm.puede_capturar)()
        if not ok:
            return f"OJO, en este Linux falta un permiso para salir hacia el otro PC: {motivo}"
        error = (franjas or borde_wayland.FRANJAS).error
        if error:
            return f"OJO, en este Linux no puedo vigilar el borde ({error}): usa la tecla rápida."
    except Exception:  # noqa: BLE001
        pass
    return ""


def aplicar_suyo(aj: Any, de_quien: str, data: Any) -> None:
    """El otro PC nos manda sus pantallas y, si nos ha colocado, el lado invertido (él a la derecha → nosotros a la izquierda)."""
    if not de_quien or not isinstance(data, dict):
        return
    pantallas = limpiar_pantallas(data.get("pantallas"))
    mapa = limpiar_mapa(getattr(aj, "mapa", None) or mapa_vacio())
    fila = mapa["pcs"].get(de_quien) or {}
    cambiado = False
    # 0.101: no crear entradas nuevas con un id que no esté en otros-pcs (re-emparejes).
    conocidos = None
    try:
        import pcapc
        conocidos = ids_de_pcs(pcapc.PCS.listar())
    except Exception:  # noqa: BLE001
        conocidos = None

    def _puede_alta() -> bool:
        return not conocidos or de_quien in conocidos

    if pantallas and fila.get("pantallas") != pantallas:
        if de_quien not in mapa["pcs"] and not data.get("lado"):
            # Solo pantallas: se recuerdan para cuando lo coloquen.
            pass
        else:
            if de_quien not in mapa["pcs"] and data.get("lado") and _puede_alta():
                try:
                    mapa["pcs"][de_quien] = {"lado": invertir(str(data.get("lado"))), "pantallas": pantallas}
                    cambiado = True
                except ValueError:
                    pass
            elif de_quien in mapa["pcs"]:
                mapa["pcs"][de_quien]["pantallas"] = pantallas
                cambiado = True
    if data.get("lado") and de_quien not in mapa["pcs"] and _puede_alta():
        try:
            mapa["pcs"][de_quien] = {"lado": invertir(str(data["lado"])), "pantallas": pantallas}
            cambiado = True
        except ValueError:
            pass
    # Si ya lo teníamos colocado, no le cambiamos el lado: el dueño de ESTE PC manda aquí.
    if not cambiado and pantallas and de_quien in mapa["pcs"] and mapa["pcs"][de_quien].get("pantallas") != pantallas:
        mapa["pcs"][de_quien]["pantallas"] = pantallas
        cambiado = True
    if cambiado:
        aj.set_mapa(mapa)


def paquete_para(aj: Any, pid: str) -> dict[str, Any]:
    """Lo que mandamos al otro PC al sincronizar: nuestras pantallas y, si lo tenemos colocado, de qué lado está."""
    mapa = limpiar_mapa(getattr(aj, "mapa", None) or mapa_vacio())
    fila = mapa["pcs"].get(pid) or {}
    d: dict[str, Any] = {"pantallas": pantallas_de_este()}
    if fila.get("lado"):
        d["lado"] = fila["lado"]
    return d


# --- Vigilante: mira el borde mientras este PC no está controlando a otro --------------------

class Vigilante:
    def __init__(self, control: Any = None, reloj: Callable[[], float] = time.monotonic,
                 leer: Callable[[], tuple[int, int] | None] | None = None,
                 pantallas: Callable[[], list[dict[str, Any]]] | None = None,
                 dormir: Callable[[float], None] = time.sleep) -> None:
        self.control = control
        self.reloj = reloj
        self.leer = leer or leer_cursor
        self.pantallas = pantallas or pantallas_de_este
        self.dormir = dormir
        self._lock = threading.Lock()
        self._hilo: threading.Thread | None = None
        self._viva = False
        self.empuje = Empuje()
        self.ultimo = ""
        self._pos = None
        self._panta: list[dict[str, Any]] = []
        self._panta_at = 0.0
        # 0.109: tras un salto (o de vuelta en este PC) el puntero puede seguir en el borde: hay que
        # alejarse antes de poder saltar otra vez. Si no, volver con Ctrl+Alt+L rebotaba.
        self._salir = False

    def arrancar(self) -> None:
        if "unittest" in sys.modules or "pytest" in sys.modules:
            return
        with self._lock:
            if self._hilo is not None and self._hilo.is_alive():
                self._viva = True
                return
            self._viva = True
            self._hilo = threading.Thread(target=self._bucle, name="lazo-borde", daemon=True)
            self._hilo.start()

    def parar(self) -> None:
        with self._lock:
            self._viva = False

    def _bucle(self) -> None:
        _dpi_windows()
        while self._viva:
            cerca = False
            try:
                cerca = bool(self._tick())
            except Exception:  # noqa: BLE001 (un fallo no puede dejar el ratón sin vigilancia)
                self.empuje.reset()
            self.dormir(TICK_CERCA if cerca else TICK_LEJOS)

    def _tick(self) -> bool:
        """True si el puntero está cerca del borde (hay que mirar más a menudo)."""
        import pcapc

        ctl = self.control if self.control is not None else pcapc.CONTROL
        if not getattr(pcapc.AJUSTES, "borde", False) or not getattr(pcapc.AJUSTES, "mapa", None):
            self.empuje.reset()
            _franjas("vigilante", ())
            return False
        _franjas("vigilante", {f["lado"] for f in limpiar_mapa(pcapc.AJUSTES.mapa)["pcs"].values()})
        if getattr(ctl, "estado", "libre") != "libre":
            self.empuje.reset()
            self._salir = True
            return False
        rec = getattr(pcapc, "RECEPCION", None)
        if rec is not None and getattr(rec, "actual", None) is not None:
            # Nos están controlando: el retorno lo lleva EN_BORDE (con histéresis), no este vigilante.
            self.empuje.reset()
            self._salir = True
            return False
        pos = self.leer()
        if pos is None:
            return False
        movio = self._pos is not None and pos != self._pos
        empujon = self._empujon(ctl)
        self._pos = pos
        ahora = self.reloj()
        if ahora - self._panta_at > 2.0 or not self._panta:
            self._panta = self.pantallas()
            self._panta_at = ahora
        c = caja(self._panta)
        if c is None:
            return False
        cerca = cerca_del_contorno(pos[0], pos[1], c)
        mapa = limpiar_mapa(pcapc.AJUSTES.mapa)
        # 0.101: solo PCs de otros-pcs.json. Ids viejos de re-emparejes en el mapa
        # hacían que el vigilante pidiera un id inexistente y el salto fallara siempre.
        try:
            pcs_fn = getattr(getattr(ctl, "pcs", None), "listar", None)
            conocidos = ids_de_pcs(pcs_fn() if callable(pcs_fn) else pcapc.PCS.listar())
        except Exception:  # noqa: BLE001
            conocidos = set()
        toca = None
        for pid, fila in mapa["pcs"].items():
            if conocidos and pid not in conocidos:
                continue
            if punto_en_borde(pos[0], pos[1], c, fila["lado"]):
                if self._salir:
                    self.empuje.reset()
                    break
                if self.empuje.tocar(True, self.reloj(), fila["lado"], movio=movio or hacia(empujon, fila["lado"])):
                    toca = (pid, fila["lado"], pos)
                break
        else:
            self.empuje.reset()
            self._salir = False
        if toca is None:
            return cerca
        self.empuje.reset()
        self._salir = True
        self.ultimo = toca[0]
        if hasattr(ctl, "pedir_borde"):
            ctl.pedir_borde(toca[0], toca[1], toca[2][0], toca[2][1])
        return cerca

    @staticmethod
    def _empujon(ctl: Any) -> tuple[int, int]:
        """0.109: lo que el ratón ha empujado aunque el puntero ya no avance (solo si la captura lo
        lee de /dev/input). En el borde, el escritorio no cuenta nada."""
        fn = getattr(getattr(ctl, "captura", None), "empujon", None)
        try:
            dx, dy = fn() if callable(fn) else (0, 0)
        except Exception:  # noqa: BLE001
            dx, dy = 0, 0
        try:  # 0.111: y lo que empuja el móvil
            import control

            mx, my = control.empujon_movil()
        except Exception:  # noqa: BLE001
            mx, my = 0, 0
        return int(dx) + int(mx), int(dy) + int(my)


def hacia(mov: tuple[int, int], lado: str) -> bool:
    """¿Ese movimiento empuja hacia ese lado?"""
    dx, dy = mov
    return {"izquierda": dx < 0, "derecha": dx > 0, "arriba": dy < 0, "abajo": dy > 0}[lado_ok(lado)]


VIGILANTE = Vigilante()


def instalar(control: Any = None) -> None:
    """Arranca (o deja en marcha) la vigilancia del borde, si la opción está encendida."""
    import pcapc

    VIGILANTE.control = control if control is not None else pcapc.CONTROL
    VIGILANTE._salir = True  # 0.109: si al arrancar el puntero ya está en el borde, no salta solo
    # 0.101: al arrancar, limpia del mapa los ids que ya no están en otros-pcs.
    try:
        conocidos = ids_de_pcs(pcapc.PCS.listar())
        mapa = limpiar_mapa(getattr(pcapc.AJUSTES, "mapa", None))
        podado = podar_mapa(mapa, conocidos)
        if podado != mapa:
            pcapc.AJUSTES.mapa = podado
            if not podado["pcs"]:
                pcapc.AJUSTES.borde = False
            pcapc.AJUSTES._guardar(otro_pc_mapa=podado, otro_pc_borde=pcapc.AJUSTES.borde)
    except Exception:  # noqa: BLE001
        pass
    VIGILANTE.arrancar()  # si el borde está apagado, _tick no cambia de PC
