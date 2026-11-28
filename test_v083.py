"""Pruebas de la 0.83: de Linux a Windows, el cambio por el borde no se queda en el dock."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from unittest import mock
from pathlib import Path

os.environ.setdefault("LAZO_DATOS", tempfile.mkdtemp())

import bandeja_linux  # noqa: E402
import borde  # noqa: E402
import lazo  # noqa: E402
import linux_kvm as lk  # noqa: E402
import pcapc  # noqa: E402

ROOT = Path(__file__).resolve().parent

WIN2 = {"x": -1920, "y": 0, "w": 1920, "h": 1080, "primary": False, "n": 2}
WIN1 = {"x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True, "n": 1}
LIN = {"x": 0, "y": 0, "w": 1920, "h": 1080, "primary": True, "n": 1}


class FranjaDelBorde(unittest.TestCase):
    def test_en_linux_cuentan_los_ultimos_8_px_no_el_dock_entero(self):
        c = borde.caja([LIN])
        self.assertTrue(borde.punto_en_borde(0, 500, c, "izquierda"))
        self.assertTrue(borde.punto_en_borde(8, 500, c, "izquierda"))
        self.assertFalse(borde.punto_en_borde(9, 500, c, "izquierda"),
                         "más allá de 8 px sería el icono del dock")
        self.assertTrue(borde.punto_en_borde(1919, 500, c, "derecha"))
        self.assertTrue(borde.punto_en_borde(1911, 500, c, "derecha"))
        self.assertFalse(borde.punto_en_borde(1910, 500, c, "derecha"))

    def test_la_junta_de_windows_sigue_sin_cambiar(self):
        c = borde.caja([WIN2, WIN1])
        # Junta interior (x=0 / x=-1): no es el borde del conjunto, ni con la franja.
        self.assertFalse(borde.punto_en_borde(0, 500, c, "izquierda"))
        self.assertFalse(borde.punto_en_borde(-1, 500, c, "izquierda"))
        self.assertFalse(borde.punto_en_borde(0, 500, c, "derecha"))
        self.assertTrue(borde.punto_en_borde(-1920, 500, c, "izquierda"))
        self.assertTrue(borde.punto_en_borde(-1912, 500, c, "izquierda"))
        self.assertFalse(borde.punto_en_borde(-1911, 500, c, "izquierda"))
        self.assertTrue(borde.punto_en_borde(1919, 500, c, "derecha"))
        self.assertTrue(borde.punto_en_borde(1911, 500, c, "derecha"))
        self.assertFalse(borde.punto_en_borde(1910, 500, c, "derecha"))

    def test_esquinas_siguen_fuera(self):
        c = borde.caja([LIN])
        self.assertFalse(borde.punto_en_borde(0, 0, c, "izquierda"))
        self.assertFalse(borde.punto_en_borde(8, 11, c, "izquierda"))
        self.assertTrue(borde.punto_en_borde(8, 12, c, "izquierda"))
        self.assertFalse(borde.punto_en_borde(1919, 1079, c, "derecha"))


class _Fn:
    def __init__(self, call):
        self._call = call
        self.restype = None
        self.argtypes = None

    def __call__(self, *a, **k):
        return self._call(*a, **k)


def _poner(ptr, valor):
    if hasattr(ptr, "_obj"):
        ptr._obj.value = valor
    elif hasattr(ptr, "contents"):
        ptr.contents.value = valor
    else:
        ptr.value = valor


class FakeX11:
    """libX11 de mentira para probar el orden warp → grab, sin pantalla real."""

    def __init__(self, grab_p=None, ptr=(0, 500), size=(1920, 1080)):
        self.orden = []
        self._grab_p = list(grab_p if grab_p is not None else [0])
        self.px, self.py = int(ptr[0]), int(ptr[1])
        self._w, self._h = size
        self._r, self._wfd = os.pipe()
        os.set_blocking(self._r, False)
        for nombre in (
            "XOpenDisplay", "XDefaultRootWindow", "XDefaultScreen", "XDisplayWidth",
            "XDisplayHeight", "XConnectionNumber", "XPending", "XNextEvent", "XFlush",
            "XSync", "XGrabKey", "XUngrabKey", "XGrabKeyboard", "XUngrabKeyboard",
            "XGrabPointer", "XUngrabPointer", "XWarpPointer", "XQueryPointer",
            "XSetErrorHandler", "XInitThreads", "XCloseDisplay",
        ):
            setattr(self, nombre, _Fn(getattr(self, "_" + nombre)))

    def _XInitThreads(self):
        self.orden.append("init_threads")
        return 1

    def _XCloseDisplay(self, _d):
        self.orden.append("close")
        return 0

    def cerrar(self):
        for fd in (self._r, self._wfd):
            try:
                os.close(fd)
            except OSError:
                pass

    def _XOpenDisplay(self, _name):
        self.orden.append("open")
        return 1

    def _XDefaultRootWindow(self, _d):
        return 1

    def _XDefaultScreen(self, _d):
        return 0

    def _XDisplayWidth(self, _d, _s):
        return self._w

    def _XDisplayHeight(self, _d, _s):
        return self._h

    def _XConnectionNumber(self, _d):
        return self._r

    def _XPending(self, _d):
        return 0

    def _XNextEvent(self, _d, _ev):
        return 0

    def _XFlush(self, _d):
        return 0

    def _XSync(self, _d, _discard=0):
        self.orden.append("sync")
        return 0

    def _XGrabKey(self, *_a):
        return 0

    def _XUngrabKey(self, *_a):
        return 0

    def _XGrabKeyboard(self, *_a):
        self.orden.append("grab_k")
        return 0

    def _XUngrabKeyboard(self, *_a):
        self.orden.append("ungrab_k")
        return 0

    def _XGrabPointer(self, *_a):
        self.orden.append("grab_p")
        return self._grab_p.pop(0) if self._grab_p else 0

    def _XUngrabPointer(self, *_a):
        self.orden.append("ungrab_p")
        return 0

    def _XWarpPointer(self, _d, _src, _dst, *_rest):
        x, y = int(_rest[-2]), int(_rest[-1])
        self.orden.append(("warp", x, y))
        self.px, self.py = x, y
        return 1

    def _XQueryPointer(self, _d, _w, _root, _child, rx, ry, wx, wy, mask):
        _poner(rx, self.px)
        _poner(ry, self.py)
        _poner(wx, self.px)
        _poner(wy, self.py)
        _poner(mask, 0)
        self.orden.append(("query", self.px, self.py))
        return 1

    def _XSetErrorHandler(self, handler):
        return handler


class Sink:
    def __init__(self):
        self.ev = []
        self.pedidos = []

    def vivo(self):
        return True

    def pedir(self, accion):
        self.pedidos.append(accion)

    def mover(self, dx, dy):
        self.ev.append(("m", dx, dy))

    def boton(self, b, abajo):
        self.ev.append(("b", b, abajo))

    def rueda(self, e, d):
        self.ev.append(("r", e, d))

    def tecla(self, vk, scan, ext, abajo):
        self.ev.append(("t", vk, scan, ext, abajo))


class CapturaApartaDelBorde(unittest.TestCase):
    def tearDown(self):
        cap = getattr(self, "cap", None)
        x11 = getattr(self, "x11", None)
        if cap is not None:
            cap._fin = True
            if cap._hilo is not None:
                cap._hilo.join(3)
        if x11 is not None:
            x11.cerrar()

    def _arrancar(self, grab_p=None):
        self.x11 = FakeX11(grab_p=grab_p, ptr=(0, 500))
        self.sink = Sink()
        self.cap = lk.CapturaX11(self.sink, libx11=self.x11)
        return self.cap.empezar(self.sink)

    def test_aparta_el_puntero_antes_de_agarrarlo(self):
        self.assertTrue(self._arrancar())
        self.assertTrue(self.cap.cogido)
        orden = self.x11.orden
        self.assertIn(("query", 0, 500), orden, "guarda el borde para devolver el puntero")
        i_query = next(i for i, ev in enumerate(orden) if ev == ("query", 0, 500))
        i_warp = next(i for i, ev in enumerate(orden) if isinstance(ev, tuple) and ev[0] == "warp")
        i_grab = next(i for i, ev in enumerate(orden) if ev == "grab_p")
        self.assertLess(i_query, i_warp)
        self.assertLess(i_warp, i_grab, "si se agraba en el dock, GNOME no suelta el puntero")
        self.assertEqual(orden[i_warp], ("warp", 960, 540))

    def test_si_el_grab_falla_el_puntero_vuelve_al_borde(self):
        # AlreadyGrabbed (= 1) en todos los intentos
        self.assertFalse(self._arrancar(grab_p=[1] * 40))
        self.assertFalse(self.cap.cogido)
        self.assertEqual((self.x11.px, self.x11.py), (0, 500))
        warps = [ev for ev in self.x11.orden if isinstance(ev, tuple) and ev[0] == "warp"]
        self.assertGreaterEqual(len(warps), 2)
        self.assertEqual(warps[0], ("warp", 960, 540))
        self.assertEqual(warps[-1], ("warp", 0, 500))


class ConexionX11Reutilizada(unittest.TestCase):
    def setUp(self):
        borde._reset_x11_para_pruebas()
        self.x11 = FakeX11(ptr=(100, 200))

    def tearDown(self):
        borde._x_cerrar()
        borde._reset_x11_para_pruebas()
        self.x11.cerrar()

    def _cdll(self, name, *a, **k):
        if "X11" not in str(name):
            raise AssertionError(f"no se esperaba CDLL({name})")
        return self.x11

    def test_varias_lecturas_abren_una_vez_y_no_cierran_en_cada_tick(self):
        with mock.patch("ctypes.CDLL", self._cdll):
            for _ in range(30):
                self.assertEqual(borde._linux_cursor(), (100, 200))
        self.assertEqual(self.x11.orden.count("open"), 1)
        self.assertEqual(self.x11.orden.count("init_threads"), 1)
        self.assertEqual(sum(1 for ev in self.x11.orden if ev[0] == "query" or ev == "query"), 30)
        self.assertEqual(self.x11.orden.count("close"), 0)
        borde._x_cerrar()
        self.assertEqual(self.x11.orden.count("close"), 1)
        borde._x_cerrar()  # un segundo cierre no llama otra vez a XCloseDisplay
        self.assertEqual(self.x11.orden.count("close"), 1)

    def test_xclose_tiene_argtypes_de_puntero(self):
        with mock.patch("ctypes.CDLL", self._cdll):
            self.assertEqual(borde._linux_cursor(), (100, 200))
        self.assertIsNotNone(self.x11.XCloseDisplay.argtypes)
        self.assertEqual(len(self.x11.XCloseDisplay.argtypes), 1)

    def test_init_threads_solo_una_vez(self):
        with mock.patch("ctypes.CDLL", self._cdll):
            borde.asegurar_hilos_x11(self.x11)
            borde.asegurar_hilos_x11(self.x11)
            borde.asegurar_hilos_x11()
        self.assertEqual(self.x11.orden.count("init_threads"), 1)


class Version(unittest.TestCase):
    def test_version(self):
        self.assertEqual(lazo.VERSION, "0.83")
        self.assertEqual(pcapc.VERSION, "0.83")
        self.assertEqual((ROOT / "VERSION.txt").read_text().strip(), "0.83")
        self.assertIn("Novedad 0.83", (ROOT / "README.md").read_text(encoding="utf-8"))
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        mesa = (ROOT / "static" / "mesa.html").read_text(encoding="utf-8")
        self.assertIn("0.83", html)
        self.assertIn('const PAGE_VERSION = "0.83"', js)
        self.assertIn('<p class="ver">0.83', mesa)
        self.assertEqual(borde.FRANJA, 8)



class PythonDelSistema(unittest.TestCase):
    def test_no_rechaza_python_314(self):
        sh = (ROOT / "iniciar.sh").read_text(encoding="utf-8")
        self.assertNotIn("python3.12", sh)
        self.assertIn("python3 -m venv --system-site-packages", sh)
        self.assertIn("python bandeja_linux.py", sh)
        inst = (ROOT / "instalar-linux.sh").read_text(encoding="utf-8")
        self.assertIn("gir1.2-ayatanaappindicatorglib-2.0", inst)
        self.assertIn("gir1.2-ayatanaappindicator3-0.1", inst)
        self.assertFalse(hasattr(bandeja_linux, "python_demasiado_nuevo"))
        bl = (ROOT / "bandeja_linux.py").read_text(encoding="utf-8")
        self.assertIn("AyatanaAppIndicatorGlib", bl)
        self.assertLess(bl.find("AyatanaAppIndicatorGlib"), bl.find("AyatanaAppIndicator3"))
        self.assertIn("XInitThreads tiene que ir antes", bl)
        self.assertIn("el icono se crea ANTES del servidor", bl)

    def test_cargar_indicador_prueba_glib_primero(self):
        class Gi:
            def __init__(self):
                self.pedidos = []

            def require_version(self, nombre, ver):
                self.pedidos.append((nombre, ver))
                if nombre != "AyatanaAppIndicatorGlib":
                    raise ValueError("no")

        gi = Gi()
        # _cargar_indicador also imports gi.repository.X — patch import
        import builtins
        real_import = builtins.__import__

        def fake_import(name, *a, **k):
            if name.startswith("gi.repository."):
                return object()
            return real_import(name, *a, **k)

        with mock.patch("builtins.__import__", fake_import):
            nombre, mod = bandeja_linux._cargar_indicador(gi)
        self.assertEqual(gi.pedidos[0], ("AyatanaAppIndicatorGlib", "2.0"))
        self.assertEqual(nombre, "AyatanaAppIndicatorGlib")
        self.assertIsNotNone(mod)



if __name__ == "__main__":
    unittest.main()
