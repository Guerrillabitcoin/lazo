"""LaZoo 0.109: saber en Wayland que el ratón ha llegado al borde (Linux → otro PC).

El problema
    En Wayland ningún programa puede preguntar dónde está el puntero. borde.py lo preguntaba por
    X11 y XWayland contestaba con la última posición que vio (normalmente el centro): el salto por
    el borde no se disparaba nunca desde un Linux con Wayland (GNOME de Ubuntu 26.04 ya no tiene
    otra sesión).

Lo que se hace
    Una franja transparente de GROSOR px, sin bordes ni foco (override-redirect, tipo «aviso»), en
    el borde exterior por el que se cambia de PC. Es una ventana de XWayland de LaZoo: cuando el
    puntero entra en ella, el escritorio sí se lo dice (EnterNotify, MotionNotify y LeaveNotify).
    Queda por encima del dock y de las ventanas maximizadas. Fuera de la franja LaZoo no sabe ni
    pregunta dónde está el puntero. Sin permisos, sin sondear y sin programas de fuera.

    Solo existe con «Cambiar de PC con el ratón en el borde» encendido y un PC colocado, o
    mientras otro PC controla este y puede volver por ese lado.

Las esquinas quedan libres (borde.ESQUINA). Los clics en esos GROSOR px no llegan a lo de debajo.
"""

from __future__ import annotations

import os
import select
import struct
import sys
import threading
import time
from typing import Any, Callable, Iterable

import borde

GROSOR = 2
_ENTRA, _SALE, _MUEVE = 7, 8, 6
_LADO_ORDEN = borde.LADOS


def es_wayland(env: Any = None) -> bool:
    env = os.environ if env is None else env
    if not sys.platform.startswith("linux"):
        return False
    return str(env.get("XDG_SESSION_TYPE", "")).lower() == "wayland" or bool(env.get("WAYLAND_DISPLAY"))


def rectangulos(pantallas: list[dict[str, Any]], lados: Iterable[str], grosor: int = GROSOR,
                esquina: int = borde.ESQUINA) -> list[tuple[str, int, int, int, int]]:
    """(lado, x, y, ancho, alto) de cada franja: una por pantalla que toque el borde exterior del
    conjunto por ese lado. Nunca entre dos pantallas de este PC."""
    filas = borde.limpiar_pantallas(pantallas)
    c = borde.caja(filas)
    if c is None:
        return []
    x2, y2 = c["x"] + c["w"], c["y"] + c["h"]
    out: list[tuple[str, int, int, int, int]] = []
    quiere = {borde.lado_ok(x) for x in lados}
    for lado in _LADO_ORDEN:
        if lado not in quiere:
            continue
        for p in filas:
            x, y, w, h = p["x"], p["y"], p["w"], p["h"]
            if lado in ("izquierda", "derecha"):
                if (x != c["x"]) if lado == "izquierda" else (x + w != x2):
                    continue
                arriba, abajo = max(y, c["y"] + esquina), min(y + h, y2 - esquina)
                if abajo > arriba:
                    out.append((lado, x if lado == "izquierda" else x + w - grosor, arriba, grosor, abajo - arriba))
            else:
                if (y != c["y"]) if lado == "arriba" else (y + h != y2):
                    continue
                izq, der = max(x, c["x"] + esquina), min(x + w, x2 - esquina)
                if der > izq:
                    out.append((lado, izq, y if lado == "arriba" else y + h - grosor, der - izq, grosor))
    return out


class Franjas:
    """Las franjas y lo último que se supo del puntero. Todo X11 va en un único hilo propio."""

    def __init__(self, pantallas: Callable[[], list[dict[str, Any]]] | None = None,
                 reloj: Callable[[], float] = time.monotonic) -> None:
        self.pantallas = pantallas or borde.pantallas_de_este
        self.reloj = reloj
        self._lock = threading.Lock()
        self._quieren: dict[str, frozenset[str]] = {}
        self._hilo: threading.Thread | None = None
        self._pipe: tuple[int, int] | None = None
        self._pos: tuple[int, int] | None = None
        self._caja: dict[str, int] | None = None
        self._puestas = 0
        self.error = ""
        self._reintento = 0.0

    # Lo que usan borde.py y pcapc.py ---------------------------------------------------------
    def quiere(self, quien: str, lados: Iterable[str]) -> None:
        """`quien` («vigilante», «vuelta») necesita franjas en esos lados (vacío = ninguna)."""
        nuevo = frozenset(borde.lado_ok(x) for x in lados)
        with self._lock:
            if self._quieren.get(quien, frozenset()) == nuevo and (not nuevo or self._vivo()):
                return
            if nuevo:
                self._quieren[quien] = nuevo
            else:
                self._quieren.pop(quien, None)
            if self._quieren and not self._vivo() and self.reloj() >= self._reintento:
                self._reintento = self.reloj() + 5.0
                self._pipe = os.pipe()
                self._hilo = threading.Thread(target=self._bucle, args=(self._pipe[0],), name="lazo-franjas", daemon=True)
                self._hilo.start()
            self._avisar_hilo()

    def lados(self) -> set[str]:
        with self._lock:
            return set().union(*self._quieren.values()) if self._quieren else set()

    def leer(self) -> tuple[int, int] | None:
        """La posición exacta si el puntero está en una franja; si no, un punto lejos de todos los
        bordes (lo único que importa es que NO está en el borde). None si no hay franjas."""
        with self._lock:
            if not self._puestas or self._caja is None:
                return None
            if self._pos is not None:
                return self._pos
            c = self._caja
            return c["x"] + c["w"] // 2, c["y"] + c["h"] // 2

    def en_franja(self) -> bool:
        with self._lock:
            return self._pos is not None

    # Por dentro ------------------------------------------------------------------------------
    def _vivo(self) -> bool:
        return self._hilo is not None and self._hilo.is_alive()

    def _avisar_hilo(self) -> None:
        if self._pipe is not None and self._vivo():
            try:
                os.write(self._pipe[1], b".")
            except OSError:
                pass

    def _evento(self, tipo: int, x: int, y: int) -> None:
        with self._lock:
            # Solo cuenta el movimiento (que sigue siempre a una entrada de verdad): al crear la
            # franja, X da una «entrada» falsa si la última posición que recuerda caía ahí.
            if tipo == _MUEVE:
                self._pos = (int(x), int(y))
            elif tipo == _SALE:
                self._pos = None

    def _bucle(self, aviso: int) -> None:
        x = None
        try:
            x = _X()
            puestas: list[int] = []
            firma: Any = None
            mirar = 0.0
            while True:
                lados = self.lados()
                if not lados:
                    break
                ahora = self.reloj()
                if firma is None or firma[0] != lados or ahora >= mirar:
                    mirar = ahora + 5.0  # por si cambian las pantallas
                    pantallas = borde.limpiar_pantallas(self.pantallas())
                    rects = rectangulos(pantallas, lados)
                    if firma is None or firma != (lados, rects):
                        for w in puestas:
                            x.quitar(w)
                        x.olvidar(borde.caja(pantallas))
                        puestas = [x.poner(*r[1:]) for r in rects]
                        x.vaciar()
                        firma = (lados, rects)
                        with self._lock:
                            self._pos, self._caja, self._puestas = None, borde.caja(pantallas), len(puestas)
                            self.error = "" if puestas else "sin pantallas"
                for ev in x.eventos():
                    self._evento(*ev)
                listos = select.select([x.fd, aviso], [], [], 1.0)[0]
                if aviso in listos:
                    os.read(aviso, 64)
        except Exception as exc:  # noqa: BLE001 (sin XWayland: Ctrl+Alt+L sigue)
            self.error = f"{exc.__class__.__name__}: {exc}"
        finally:
            with self._lock:
                self._pos, self._puestas = None, 0
                pipe, self._pipe = self._pipe, None
                self._hilo = None
            if x is not None:
                x.cerrar()
            for fd in pipe or ():
                try:
                    os.close(fd)
                except OSError:
                    pass


class _X:  # pragma: no cover - hace falta un XWayland de verdad
    """Lo justo de Xlib por ctypes para poner una ventana transparente y oír al puntero."""

    def __init__(self) -> None:
        import ctypes as C

        self.C = C
        V, UL, I, UI, L = C.c_void_p, C.c_ulong, C.c_int, C.c_uint, C.c_long
        x = C.CDLL("libX11.so.6")
        borde.asegurar_hilos_x11(x)

        class Visual(C.Structure):
            _fields_ = [("visual", V), ("visualid", UL), ("screen", I), ("depth", I), ("cls", I), ("r", UL),
                        ("g", UL), ("b", UL), ("cs", I), ("bits", I)]

        class Atributos(C.Structure):
            _fields_ = [("bp", UL), ("fondo", UL), ("bop", UL), ("borde", UL), ("bit", I), ("win", I), ("bs", I),
                        ("bpl", UL), ("bpx", UL), ("su", I), ("eventos", L), ("dnp", L), ("redirect", I),
                        ("mapa", UL), ("cursor", UL)]

        self.Atributos = Atributos
        for nombre, res, args in (
                ("XOpenDisplay", V, [C.c_char_p]), ("XCloseDisplay", I, [V]), ("XDefaultRootWindow", UL, [V]),
                ("XDefaultScreen", I, [V]), ("XConnectionNumber", I, [V]), ("XPending", I, [V]),
                ("XNextEvent", I, [V, V]), ("XSync", I, [V, I]), ("XInternAtom", UL, [V, C.c_char_p, I]),
                ("XMatchVisualInfo", I, [V, I, I, I, V]), ("XCreateColormap", UL, [V, UL, V, I]),
                ("XCreateWindow", UL, [V, UL, I, I, UI, UI, UI, I, UI, V, UL, V]), ("XMapRaised", I, [V, UL]),
                ("XWarpPointer", I, [V, UL, UL, I, I, UI, UI, I, I]),
                ("XDestroyWindow", I, [V, UL]), ("XStoreName", I, [V, UL, C.c_char_p]),
                ("XChangeProperty", I, [V, UL, UL, UL, I, I, V, I])):
            f = getattr(x, nombre)
            f.restype, f.argtypes = res, args
        MANEJADOR = C.CFUNCTYPE(I, V, V)
        self._manejador = MANEJADOR(lambda _d, _e: 0)  # un error de X no puede cerrar LaZoo
        x.XSetErrorHandler.argtypes, x.XSetErrorHandler.restype = [V], V
        previo = x.XSetErrorHandler(C.cast(self._manejador, V))
        global _GUARDADO
        _GUARDADO = (self._manejador, previo)  # que no lo recoja el GC: es global en Xlib
        self.x = x
        self.d = x.XOpenDisplay(None)
        if not self.d:
            raise OSError("no hay XWayland")
        self.root = x.XDefaultRootWindow(self.d)
        self.vis = Visual()
        if not x.XMatchVisualInfo(self.d, x.XDefaultScreen(self.d), 32, 4, C.byref(self.vis)):
            x.XCloseDisplay(self.d)
            self.d = None
            raise OSError("sin transparencia")
        self.mapa = x.XCreateColormap(self.d, self.root, self.vis.visual, 0)
        self.fd = x.XConnectionNumber(self.d)
        self.ev = C.create_string_buffer(192)

    def poner(self, px: int, py: int, w: int, h: int) -> int:
        C, x = self.C, self.x
        a = self.Atributos()
        a.redirect, a.mapa = 1, self.mapa
        a.eventos = (1 << 4) | (1 << 5) | (1 << 6)  # Enter, Leave, PointerMotion
        win = x.XCreateWindow(self.d, self.root, px, py, w, h, 0, 32, 1, self.vis.visual,
                              (1 << 1) | (1 << 3) | (1 << 9) | (1 << 11) | (1 << 13), C.byref(a))
        tipo = (C.c_ulong * 1)(x.XInternAtom(self.d, b"_NET_WM_WINDOW_TYPE_NOTIFICATION", 0))
        x.XChangeProperty(self.d, win, x.XInternAtom(self.d, b"_NET_WM_WINDOW_TYPE", 0), 4, 32, 0,
                          C.cast(tipo, C.c_void_p), 1)
        x.XStoreName(self.d, win, b"LaZoo: borde")
        x.XMapRaised(self.d, win)
        return int(win)

    def olvidar(self, c: dict[str, int] | None) -> None:
        """Que X no recuerde el puntero en el borde. En Wayland esto no mueve el puntero real."""
        if c:
            self.x.XWarpPointer(self.d, 0, self.root, 0, 0, 0, 0, c["x"] + c["w"] // 2, c["y"] + c["h"] // 2)
            self.x.XSync(self.d, 0)

    def quitar(self, win: int) -> None:
        self.x.XDestroyWindow(self.d, win)

    def vaciar(self) -> None:
        self.x.XSync(self.d, 0)

    def eventos(self) -> list[tuple[int, int, int]]:
        out = []
        while self.x.XPending(self.d):
            self.x.XNextEvent(self.d, self.ev)
            tipo = struct.unpack_from("<i", self.ev.raw, 0)[0]
            if tipo in (_ENTRA, _SALE, _MUEVE):
                rx, ry = struct.unpack_from("<ii", self.ev.raw, 72)  # x_root, y_root (64 bits)
                out.append((tipo, rx, ry))
        return out

    def cerrar(self) -> None:
        if self.d:
            d, self.d = self.d, None
            self.x.XCloseDisplay(d)


_GUARDADO: Any = None
FRANJAS = Franjas()
