"""LaZoo 0.100: el icono de la bandeja en Linux (fase 3), con el mismo menú que en Windows.

0.100: al pulsar el icono ya no debe caerse con SIGSEGV en g_list_last. Causa: al
reconstruir el Gtk.Menu (refresco o tras una orden) se soltaba el menú viejo mientras
dbusmenu/AppIndicator aún recorría su GList. Ahora se retienen los menús sustituidos
un rato y el refresco tras una orden del menú va en idle, no dentro de activate.

Usa el indicador estándar de los escritorios de Linux (AppIndicator / StatusNotifierItem) por
PyGObject, que viene con el sistema (paquetes `python3-gi`, `gir1.2-gtk-3.0` y
`gir1.2-ayatanaappindicator3-0.1`). No se instala nada con pip. Si no hay indicador, se usa el
icono antiguo de GTK (X11) y, si tampoco, `main()` devuelve 2 e iniciar.sh sigue en la consola.

- KDE, Cinnamon, Xfce, MATE, Budgie y Ubuntu lo enseñan tal cual. En GNOME sin retocar
  (Fedora) hace falta la extensión «AppIndicator and KStatusNotifierItem Support».
- Aceptar o rechazar un móvil nuevo: un cuadro de GTK con 60 s, como el aviso de Windows, y la
  opción del menú. Nada nuevo queda expuesto a la red: el menú abre páginas por 127.0.0.1.
- «Iniciar con el sistema»: `~/.config/autostart/lazoo.desktop` (estándar de freedesktop).

Las órdenes del menú son las de bandeja.py (`menu_model`, `resolve`, `Tray.run_command`), así
los dos sistemas hacen lo mismo.
"""

from __future__ import annotations

import os
import threading
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import bandeja

ROOT = Path(__file__).resolve().parent
ESPERA = 60  # s para aceptar un móvil, como en Windows
REFRESCO_MS = 1500
# Menús Gtk/Gio ya sustituidos: dbusmenu puede seguir usándolos un rato (0.100).
MENUS_VIVOS = 8


# --- piezas sin GTK (se prueban en cualquier Linux) ----------------------------------------
def autostart_file(home: Path | None = None) -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str((home or Path.home()) / ".config")
    return Path(base) / "autostart" / "lazoo.desktop"


def autostart_command() -> str:
    """Lo que arranca LaZoo con la sesión: la AppImage, el ejecutable o Python + arranque_linux.py
    (0.109: espera al escritorio, reintenta si se cae y apunta qué pasó)."""
    appimage = os.environ.get("APPIMAGE")
    if appimage:
        return _comillas(appimage)
    if getattr(sys, "frozen", False):
        return _comillas(sys.executable)
    return f"{_comillas(sys.executable)} {_comillas(str(ROOT / 'arranque_linux.py'))}"


def _comillas(ruta: str) -> str:
    """0.109: como pide el estándar de los .desktop: comillas dobles (las simples no valen) y %%."""
    if re.fullmatch(r"[A-Za-z0-9_./+:@,=-]+", ruta):
        return ruta
    ruta = re.sub(r'(["`$\\])', r"\\\1", ruta).replace("\\", "\\\\")  # el estándar escapa dos veces
    return '"' + ruta.replace("%", "%%") + '"'


def desktop_entry(command: str, icon: str) -> str:
    return ("[Desktop Entry]\nType=Application\nName=LaZoo\nComment=Ratón y teclado del PC desde el móvil\n"
            f"Exec={command}\nIcon={icon}\nTerminal=false\nCategories=Utility;\nX-GNOME-Autostart-enabled=true\n")


def autostart_enabled(home: Path | None = None) -> bool:
    """0.109: solo si de verdad va a arrancar. Un archivo apagado por el escritorio («Aplicaciones al
    inicio» deja X-GNOME-Autostart-enabled=false) salía marcado en el menú y no arrancaba."""
    try:
        texto = autostart_file(home).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return False
    claves = dict(x.split("=", 1) for x in texto.splitlines() if "=" in x)
    if claves.get("Hidden", "").strip().lower() == "true":
        return False
    return claves.get("X-GNOME-Autostart-enabled", "true").strip().lower() != "false"


def reparar_autostart(home: Path | None = None) -> bool:
    """0.109: si está marcado, que arranque ESTE LaZoo. Cada versión de Linux se descomprime en su
    carpeta y el inicio seguía apuntando a la vieja (borrada o antigua). True si lo cambió."""
    f = autostart_file(home)
    if not autostart_enabled(home):
        return False
    bueno = desktop_entry(autostart_command(), str(icon_path("naranja")))
    try:
        if f.read_text(encoding="utf-8") == bueno:
            return False
        f.write_text(bueno, encoding="utf-8")
        return True
    except (OSError, UnicodeError):
        return False


def set_autostart(on: bool, home: Path | None = None) -> None:
    f = autostart_file(home)
    if on:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(desktop_entry(autostart_command(), str(icon_path("naranja"))), encoding="utf-8")
    else:
        try:
            f.unlink()
        except FileNotFoundError:
            pass


def icon_path(color: str) -> Path:
    return ROOT / "static" / "img" / f"infinito-{color}.svg"


def state(count: int, away: int = 0, controlando: str = "", tecla: str = "Ctrl+Alt+L") -> tuple[Path, str]:
    """(icono, texto) según los móviles conectados: rojo ninguno, verde alguno, naranja en otro PC
    o mientras se controla otro PC (como Windows)."""
    ico, text = bandeja.tray_state(count, away, controlando, tecla)
    return icon_path("verde" if "verde" in ico else "rojo" if "rojo" in ico else "naranja"), text


def menu_items(listing: list[dict], remember: bool, autostart: bool, pcs: list[dict] | None = None,
               control: dict | None = None, permitir: bool = False, tecla: str = "Ctrl+Alt+L",
               avisos_salto: bool = False) -> list[tuple]:
    """El menú como datos: ("item", id, texto) · ("check", id, texto, marcado) · ("sep",) ·
    ("sub", texto, [elementos]) · ("gray", texto). Mismos ids que bandeja.py."""
    b = bandeja
    model = b.menu_model(listing, pcs)
    ctl = control or {"estado": "libre", "id": ""}
    out: list[tuple] = [("item", b.ID_OPEN, f"Abrir el {b.PANEL}"), ("item", b.ID_QR, "Mostrar QR para conectar"),
                        ("sub", "Pastillas", [("item", cid, name) for cid, _c, name in model["cubes"]]), ("sep",)]
    if len(model["pending"]) == 1:
        acc, rej, d = model["pending"][0]
        out += [("item", acc, f"Aceptar dispositivo pendiente: {d['label']}"),
                ("item", rej, "Rechazar dispositivo pendiente")]
    pend = [("sub", f"{d['label']} · {d['ip']}", [("item", acc, "Aceptar"), ("item", rej, "Rechazar")])
            for acc, rej, d in model["pending"]] or [("gray", "No hay solicitudes")]
    out.append(("sub", f"Solicitudes pendientes ({len(model['pending'])})", pend))
    devs = [("sub", f"{d['label']} · {d['ip']}", [("item", kid, "Expulsar")]) for kid, d in model["approved"]]
    devs = devs or [("gray", "Ningún dispositivo conectado")]
    devs += [("sep",), ("item", b.ID_KICKALL, "Expulsar a todos…"), ("check", b.ID_REMEMBER, "Recordar dispositivos", remember),
             ("item", b.ID_FORGET, "Olvidar todos…")]
    out.append(("sub", f"Dispositivos conectados ({len(model['approved'])})", devs))
    out.append(("sub", "Portapapeles Wifi", [("item", b.ID_FOLDER, "Abrir carpeta «Recibido del móvil»"),
                                          ("item", b.ID_BRIDGE, f"Abrir «Portapapeles Wifi» en el {b.PANEL}")]))
    # 0.70-0.71: «Controlar otro PC». Desde 0.71 Linux también manda (linux_kvm.py).
    other: list[tuple] = [("check", pid, b.pc_label(d), ctl["estado"] != "libre" and ctl["id"] == d["id"]) for pid, d in model["pcs"]]
    other = other or [("gray", "Aún no has añadido ningún PC")]
    soltar = f"Dejar de controlar ({tecla})"
    other += [("sep",), ("item", b.ID_PC_SOLTAR, soltar) if ctl["estado"] != "libre" else ("gray", soltar),
              ("item", b.ID_PC_ANADIR, "Añadir otro PC…"), ("sep",),
              ("check", b.ID_PC_PERMITIR, "Permitir que otro PC controle este", permitir),
              ("check", b.ID_PC_AVISOS, "Avisar al cambiar de PC", avisos_salto)]
    out.append(("sub", "Controlar otro PC", other))
    out += [("sep",), ("item", b.ID_PROPS, "Propiedades…"), ("check", b.ID_AUTORUN, "Iniciar con el sistema", autostart),
            ("sep",), ("item", b.ID_QUIT, "Salir")]
    return out


def _x_hilos_antes_de_gtk() -> None:
    """XInitThreads tiene que ir antes de que GTK abra la pantalla."""
    try:
        import borde
        borde.asegurar_hilos_x11()
    except Exception:  # noqa: BLE001
        pass


def _cargar_indicador(gi: Any) -> tuple[str, Any]:
    """GNOME de Ubuntu 26.04 entiende el indicador GTK3 (dbusmenu). El Glib 2.0 usa org.gtk.Menus
    y, si se activa sin menú, emite señales D-Bus con object_path nulo: el icono no sale."""
    for nombre, ver in (("AyatanaAppIndicator3", "0.1"),
                        ("AppIndicator3", "0.1"),
                        ("AyatanaAppIndicatorGlib", "2.0")):
        try:
            gi.require_version(nombre, ver)
            return nombre, __import__("gi.repository." + nombre, fromlist=[nombre])
        except (ValueError, ImportError):
            continue
    return "", None


def elegir_tipo_menu(ind_nombre: str, indicator: Any = None) -> str:
    """«gio» si set_menu espera un Gio.Menu (AyatanaAppIndicatorGlib 2.0); si no, «gtk»."""
    if ind_nombre == "AyatanaAppIndicatorGlib":
        return "gio"
    if indicator is not None and hasattr(indicator, "set_menu_model"):
        return "gio"
    return "gtk"


def diagnose() -> dict[str, Any]:


    """Qué hay en este Linux para la bandeja (para el mensaje de iniciar.sh y el Panel)."""
    info: dict[str, Any] = {"gtk": False, "indicador": "", "sesion": os.environ.get("XDG_SESSION_TYPE", ""),
                            "escritorio": os.environ.get("XDG_CURRENT_DESKTOP", ""),
                            "pantalla": bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))}
    _x_hilos_antes_de_gtk()
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk  # noqa: F401

        info["gtk"] = True
        info["indicador"] = _cargar_indicador(gi)[0]
    except Exception:  # noqa: BLE001 (sin PyGObject: consola)
        pass
    return info


def consejo(info: dict[str, Any]) -> str:
    if not info.get("pantalla"):
        return "No hay escritorio gráfico: LaZoo sigue en la consola."
    if not info.get("gtk"):
        return "Para el icono en la bandeja: sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1"
    if not info.get("indicador"):
        return ("Falta el indicador: sudo apt install gir1.2-ayatanaappindicatorglib-2.0 "
                "o gir1.2-ayatanaappindicator3-0.1 (si no, se usará el icono antiguo de GTK).")
    if "gnome" in str(info.get("escritorio", "")).lower():
        return "En GNOME, si no ves el icono, activa la extensión «AppIndicator and KStatusNotifierItem Support»."
    return ""


# --- la bandeja con GTK -----------------------------------------------------------------------
class GtkClip:
    """0.69: portapapeles de Xorg desde el propio proceso de la bandeja, sin xclip. GTK solo se usa
    desde su hilo: cada petición va con GLib.idle_add y se espera la respuesta (como mucho 1,5 s).
    Mientras LaZoo sigue abierto, el texto puesto se queda pegable; `store()` lo deja al gestor
    del portapapeles del escritorio para cuando se cierre."""

    def __init__(self, Gtk: Any, GLib: Any) -> None:
        from gi.repository import Gdk

        self.Gtk, self.GLib, self.Gdk = Gtk, GLib, Gdk

    def _en_gtk(self, fn: Any, espera: float = 1.5) -> Any:
        hecho, caja = threading.Event(), {}

        def correr() -> bool:
            try:
                caja["r"] = fn(self.Gtk.Clipboard.get(self.Gdk.SELECTION_CLIPBOARD))
            except Exception:  # noqa: BLE001
                caja["r"] = None
            hecho.set()
            return False

        self.GLib.idle_add(correr)
        return caja.get("r") if hecho.wait(espera) else None

    def escribir(self, text: str) -> bool:
        def poner(clip: Any) -> bool:
            clip.set_text(text, -1)
            clip.store()
            return True

        return bool(self._en_gtk(poner))

    def leer(self) -> str | None:
        return self._en_gtk(lambda clip: clip.wait_for_text())

    def leer_imagen(self) -> bytes | None:
        """0.76: la imagen del portapapeles como PNG (solo al cambiar de PC, nunca en sondeo)."""
        def coger(clip: Any) -> bytes | None:
            if not clip.wait_is_image_available():
                return None
            pb = clip.wait_for_image()
            if pb is None:
                return None
            ok, datos = pb.save_to_bufferv("png", [], [])
            return bytes(datos) if ok else None

        return self._en_gtk(coger, espera=5.0)

    def escribir_imagen(self, png: bytes) -> bool:
        """0.76: deja una imagen PNG (de otro PC) en el portapapeles de Xorg."""
        def poner(clip: Any) -> bool:
            from gi.repository import GdkPixbuf

            carga = GdkPixbuf.PixbufLoader.new_with_type("png")
            carga.write(png)
            carga.close()
            pb = carga.get_pixbuf()
            if pb is None:
                return False
            clip.set_image(pb)
            clip.store()
            return True

        return bool(self._en_gtk(poner, espera=5.0))


class LinuxTray:
    """Mismo papel que bandeja.Tray, con GTK. `run_command` es el de Windows."""

    def __init__(self, port: int = 8787, extra: list[str] | None = None) -> None:
        _x_hilos_antes_de_gtk()
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import GLib, Gtk

        self.Gtk, self.GLib = Gtk, GLib
        self.ind_nombre, self.ind_mod = _cargar_indicador(gi)
        self._gio = None
        self._acciones = None
        if self.ind_nombre == "AyatanaAppIndicatorGlib":
            from gi.repository import Gio
            self._gio = Gio
        self.port_wanted = port
        self.extra = extra or []
        self.ask_seconds = 0
        self.indicator: Any = None
        self.status_icon: Any = None
        self.last_sig: tuple = ()
        self.last_icon = ""
        self.menu: Any = None
        self._menus_vivos: list[Any] = []  # 0.100: no liberar el menú que dbusmenu aún mira
        self._refresco_pendiente = False

    # bandeja.Tray.run_command usa estos nombres
    run_command = bandeja.Tray.run_command
    start_server = bandeja.Tray.start_server
    pcs = bandeja.Tray.pcs

    def _on_pcapc(self, event: str, text: str) -> None:
        """0.70: avisos de «Controlar otro PC» (desde otro hilo). 0.85: el salto no avisa de serie."""
        titles = {"recibiendo": "LaZoo: otro PC controla este", "fin": "LaZoo", "error": "LaZoo: otro PC",
                  "controlando": "LaZoo: controlando otro PC", "libre": "LaZoo: de vuelta en este PC"}

        def show() -> bool:
            avisos = False
            try:
                avisos = bool(self.lazo.pcapc.AJUSTES.avisos_salto)
            except Exception:
                pass
            if text and bandeja.debe_notificar_pcapc(event, avisos):
                self.balloon(titles.get(event, "LaZoo"), text)
            try:
                self.refresh(force=True)
            except Exception:  # noqa: BLE001
                pass
            return False

        self.GLib.idle_add(show)

    def listing(self) -> list[dict]:
        return self.lazo.APPROVALS.listing()

    def url(self, page: str) -> str:
        return f"http://127.0.0.1:{self.lazo.PORT}{page}"

    def open(self, url: str) -> None:
        if os.environ.get("LAZO_TRAY_DRYRUN") == "1":
            print(f"bandeja: abriría {url}", flush=True)
            return
        opener = shutil.which("xdg-open")
        if opener:
            subprocess.Popen([opener, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            self.lazo.open_local(url)

    def balloon(self, title: str, text: str) -> None:
        if shutil.which("notify-send"):
            subprocess.Popen(["notify-send", "-a", "LaZoo", "-i", str(icon_path("naranja")), title, text],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            print(f"{title}: {text}", flush=True)

    def _dialog(self, text: str, title: str, question: bool, seconds: int = 0) -> bool:
        Gtk = self.Gtk
        d = Gtk.MessageDialog(message_type=Gtk.MessageType.QUESTION if question else Gtk.MessageType.INFO,
                              buttons=Gtk.ButtonsType.YES_NO if question else Gtk.ButtonsType.OK, text=title)
        d.format_secondary_text(text)
        d.set_title(title)
        d.set_keep_above(True)
        abierto = [True]

        def caduca() -> bool:
            if abierto[0]:
                d.response(Gtk.ResponseType.NO)
            return False

        if seconds:
            self.GLib.timeout_add_seconds(seconds, caduca)
        answer = d.run()
        abierto[0] = False
        d.destroy()
        return answer == Gtk.ResponseType.YES

    def ask(self, text: str, title: str = "LaZoo") -> bool:
        return self._dialog(text, title, True)

    def info(self, text: str, title: str = "LaZoo") -> None:
        self._dialog(text, title, False)

    def props_text(self) -> str:
        L = self.lazo
        folder = getattr(L.control, "_photos_dir", None)
        return (f"Versión: {L.VERSION}\nPuerto: {L.PORT}\nIP local: {bandeja.local_ips()}\n"
                f"Carpeta de recibidos: {folder}\nSolo red local: sí\n"
                f"Dispositivos nuevos: {'entran sin aprobación (modo pruebas)' if L.APPROVALS.auto else 'hay que aceptarlos en este PC'}\n"
                f"Recordar dispositivos: {'sí' if L.STORE.enabled() else 'no'}\n"
                f"Iniciar con el sistema: {'sí' if autostart_enabled() else 'no'}{self._ultimo_arranque()}\n"
                f"Escritorio: {os.environ.get('XDG_CURRENT_DESKTOP', '?')} · sesión {os.environ.get('XDG_SESSION_TYPE', '?')}")

    @staticmethod
    def _ultimo_arranque() -> str:
        import arranque_linux

        linea = arranque_linux.ultimo_arranque()
        return f" · último: {linea} (más en {arranque_linux.ruta_log()})" if linea else ""

    def command(self, ident: int) -> str:
        if ident == bandeja.ID_AUTORUN:  # en Linux, el autoarranque de freedesktop
            try:
                set_autostart(not autostart_enabled())
            except OSError:
                self.info("No pude cambiar el inicio con el sistema.")
            self._pedir_refresco()
            return "autorun"
        action = self.run_command(ident)
        self._pedir_refresco()
        return action

    def _pedir_refresco(self) -> None:
        """Tras una orden del menú: refrescar en el siguiente idle, no durante activate.

        Si se reconstruye el Gtk.Menu mientras dbusmenu/AppIndicator aún recorre su
        GList (p. ej. g_list_last al pulsar el icono), en Ubuntu 26.04 revienta con SIGSEGV.
        """
        if self._refresco_pendiente:
            return
        self._refresco_pendiente = True

        def luego() -> bool:
            self._refresco_pendiente = False
            try:
                self.refresh(force=True)
            except Exception:  # noqa: BLE001
                pass
            return False

        self.GLib.idle_add(luego)

    def _retener_menu(self, menu: Any) -> None:
        """Guarda una referencia fuerte al menú/acciones que acabamos de sustituir."""
        if menu is None:
            return
        self._menus_vivos.append(menu)
        if len(self._menus_vivos) > MENUS_VIVOS:
            del self._menus_vivos[:-MENUS_VIVOS]

    # --- menú ---------------------------------------------------------------------
    def _build(self, items: list[tuple]) -> Any:
        Gtk = self.Gtk
        menu = Gtk.Menu()
        for it in items:
            if it[0] == "sep":
                w = Gtk.SeparatorMenuItem()
            elif it[0] == "gray":
                w = Gtk.MenuItem(label=it[1])
                w.set_sensitive(False)
            elif it[0] == "sub":
                w = Gtk.MenuItem(label=it[1])
                w.set_submenu(self._build(it[2]))
            elif it[0] == "check":
                w = Gtk.CheckMenuItem(label=it[2])
                w.set_active(bool(it[3]))
                w.connect("activate", lambda _w, i=it[1]: self.command(i))
            else:
                w = Gtk.MenuItem(label=it[2])
                w.connect("activate", lambda _w, i=it[1]: self.command(i))
            menu.append(w)
        menu.show_all()
        return menu

    def _build_gio(self, items: list[tuple]) -> Any:
        """Menú para AyatanaAppIndicatorGlib (Gio.Menu + acciones, sin Gtk.Menu)."""
        Gio, GLib = self._gio, self.GLib
        grupo = Gio.SimpleActionGroup()
        menu = Gio.Menu()
        seccion = Gio.Menu()

        def nombre(ident: Any) -> str:
            return "c" + "".join(ch if ch.isalnum() else "_" for ch in str(ident))

        def add_action(ident: Any, check: bool | None = None) -> str:
            n = nombre(ident)
            if check is None:
                a = Gio.SimpleAction.new(n, None)
                a.connect("activate", lambda _a, _p, i=ident: self.command(i))
            else:
                a = Gio.SimpleAction.new_stateful(n, None, GLib.Variant("b", bool(check)))
                a.connect("activate", lambda _a, _p, i=ident: self.command(i))
            grupo.add_action(a)
            return "indicator." + n

        def meter(destino: Any, fila: list[tuple]) -> None:
            nonlocal seccion
            for it in fila:
                if it[0] == "sep":
                    if seccion.get_n_items():
                        destino.append_section(None, seccion)
                    seccion = Gio.Menu()
                elif it[0] == "gray":
                    item = Gio.MenuItem.new(it[1], None)
                    seccion.append_item(item)
                elif it[0] == "sub":
                    sub = Gio.Menu()
                    vieja, seccion = seccion, Gio.Menu()
                    meter(sub, it[2])
                    if seccion.get_n_items():
                        sub.append_section(None, seccion)
                    seccion = vieja
                    seccion.append_submenu(it[1], sub)
                elif it[0] == "check":
                    seccion.append(it[2], add_action(it[1], bool(it[3])))
                else:
                    seccion.append(it[2], add_action(it[1]))
            if seccion.get_n_items() and destino is menu:
                destino.append_section(None, seccion)

        meter(menu, items)
        self._acciones = grupo
        return menu, grupo

    def _aplicar_menu(self, items: list[tuple]) -> None:
        """Glib 2.0 recibe un Gio.Menu; el indicador GTK3, un Gtk.Menu."""
        tipo = elegir_tipo_menu(self.ind_nombre, self.indicator)
        if self.indicator is not None and tipo == "gio" and self._gio is not None:
            try:
                self._poner_menu_gio(items)
                return
            except (TypeError, AttributeError):
                # Si el menú Gio no encaja, se vuelve al indicador GTK3 (acepta Gtk.Menu).
                if not self._caer_a_indicador_gtk3():
                    raise
        viejo = getattr(self, "menu", None)
        menu = self._build(items)
        if self.indicator is not None:
            self.indicator.set_menu(menu)
        self._retener_menu(viejo)
        self.menu = menu

    def _poner_menu_gio(self, items: list[tuple]) -> None:
        """Pasa un Gio.Menu al indicador Glib 2.0. Las acciones van con el prefijo «indicator.»."""
        modelo, grupo = self._build_gio(items)
        # La API oficial es set_actions + set_menu. El object path de D-Bus solo existe
        # cuando hay menú: si se avisa el estado antes, GLib-GIO-CRITICAL (t179u).
        if hasattr(self.indicator, "set_actions"):
            self.indicator.set_actions(grupo)
        else:
            insertar = getattr(self.indicator, "insert_action_group", None) or getattr(self.indicator, "set_action_group", None)
            if insertar is not None:
                try:
                    insertar("indicator", grupo)
                except TypeError:
                    insertar(grupo)
        if hasattr(self.indicator, "set_menu_model"):
            self.indicator.set_menu_model(modelo)
        else:
            self.indicator.set_menu(modelo)
        viejo = getattr(self, "menu", None)
        viejo_a = getattr(self, "_acciones", None)
        self.menu = modelo
        self._acciones = grupo
        self._retener_menu(viejo)
        self._retener_menu(viejo_a)

    def _caer_a_indicador_gtk3(self) -> bool:
        """Si Glib está pero no podemos montar el menú Gio, se usa el indicador antiguo."""
        import gi

        nombre, mod = "", None
        for n, ver in (("AyatanaAppIndicator3", "0.1"), ("AppIndicator3", "0.1")):
            try:
                gi.require_version(n, ver)
                nombre, mod = n, __import__("gi.repository." + n, fromlist=[n])
                break
            except (ValueError, ImportError):
                continue
        if not mod:
            return False
        self.ind_nombre, self.ind_mod, self._gio = nombre, mod, None
        ico, text = state(0)
        self.indicator = self.ind_mod.Indicator.new(
            "lazoo", str(ico), self.ind_mod.IndicatorCategory.APPLICATION_STATUS)
        self.indicator.set_status(self.ind_mod.IndicatorStatus.ACTIVE)
        if hasattr(self.indicator, "set_title"):
            self.indicator.set_title(text)
        return True

    def refresh(self, force: bool = False) -> bool:
        listing = self.listing()
        P = self.lazo.pcapc
        pcs, ctl = P.PCS.listar(), P.CONTROL.ver()
        avisos = bool(getattr(P.AJUSTES, "avisos_salto", False))
        sig = (tuple((d["id"], d["state"]) for d in listing), self.lazo.STORE.enabled(), autostart_enabled(),
               tuple(d["id"] for d in pcs), ctl["estado"], ctl["id"], P.AJUSTES.permitir, P.AJUSTES.tecla, avisos)
        if force or sig != self.last_sig:
            self.last_sig = sig
            items = menu_items(listing, self.lazo.STORE.enabled(), autostart_enabled(), pcs, ctl,
                               P.AJUSTES.permitir, P.AJUSTES.tecla, avisos)
            try:
                self._aplicar_menu(items)
            except Exception:  # noqa: BLE001  un fallo del icono no puede cortar el salto
                pass
        ico, text = state(self.lazo.PAIRING.phone_count(), self.lazo.PAIRING.away_count(), P.CONTROL.nombre_controlado(), P.AJUSTES.tecla)
        if str(ico) + text != self.last_icon:
            self.last_icon = str(ico) + text
            try:
                if self.indicator is not None:
                    if hasattr(self.indicator, "set_icon_full"):
                        self.indicator.set_icon_full(str(ico), text)
                    elif hasattr(self.indicator, "set_icon"):
                        try:
                            self.indicator.set_icon(str(ico), text)
                        except TypeError:
                            self.indicator.set_icon(str(ico))
                    if hasattr(self.indicator, "set_title"):
                        self.indicator.set_title(text)
                elif self.status_icon is not None:
                    self.status_icon.set_from_file(str(ico))
                    self.status_icon.set_tooltip_text(text)
            except Exception:  # noqa: BLE001
                pass
        return True

    def _engancha_menu_inicial(self, text: str) -> None:
        """El indicador no se registra en D-Bus (ni se ve) hasta que tiene un menú."""
        if self.indicator is None:
            return
        items = [("item", bandeja.ID_OPEN, f"Abrir el {bandeja.PANEL}")]
        if self._gio is not None and elegir_tipo_menu(self.ind_nombre, self.indicator) == "gio":
            self._poner_menu_gio(items)
        else:
            viejo = getattr(self, "menu", None)
            menu = self._build(items)
            self.indicator.set_menu(menu)
            self._retener_menu(viejo)
            self.menu = menu
        self.indicator.set_status(self.ind_mod.IndicatorStatus.ACTIVE)
        if hasattr(self.indicator, "set_title"):
            self.indicator.set_title(text)

    def _popup_status(self, _icon: Any, button: int, when: int) -> None:
        """Abre el menú del StatusIcon sin tocar un menú Gio ni uno ya liberado."""
        m = getattr(self, "menu", None)
        if m is not None and hasattr(m, "popup"):
            m.popup(None, None, None, None, button, when)

    def _nuevo_indicador(self) -> None:
        """Crea el icono antes de arrancar el servidor (así no choca con el hilo X del borde)."""
        Gtk = self.Gtk
        ico, text = state(0)
        if self.ind_mod is not None:
            I = self.ind_mod.Indicator
            # new() acepta un nombre de tema; la ruta del archivo (a veces con espacios) va después.
            self.indicator = I.new("lazoo", "lazoo", self.ind_mod.IndicatorCategory.APPLICATION_STATUS)
            if hasattr(self.indicator, "set_icon_full"):
                self.indicator.set_icon_full(str(ico), text)
            elif hasattr(self.indicator, "set_icon"):
                try:
                    self.indicator.set_icon(str(ico), text)
                except TypeError:
                    self.indicator.set_icon(str(ico))
            self._engancha_menu_inicial(text)
        else:  # icono antiguo de GTK (X11)
            self.status_icon = Gtk.StatusIcon.new_from_file(str(ico))
            self.status_icon.set_tooltip_text(text)
            self.status_icon.connect("activate", lambda *_a: self.command(bandeja.ID_OPEN))
            self.status_icon.connect("popup-menu", self._popup_status)

    def create(self) -> None:
        if self.indicator is None and self.status_icon is None:
            self._nuevo_indicador()
        self.refresh(force=True)
        self.GLib.timeout_add(REFRESCO_MS, self.refresh)

    # --- móviles nuevos -------------------------------------------------------------
    def _on_new(self, who: str, row: dict) -> None:
        self.GLib.idle_add(self._ask_device, who, row)

    def _ask_device(self, who: str, row: dict) -> bool:
        A = self.lazo.APPROVALS
        self.balloon("LaZoo: un móvil quiere entrar", f"{row.get('label', '')} · {row.get('ip', '')}")
        text = self.aprobacion.ask_text(who, row) + f"\n\n¿Lo dejas entrar? Podrá usar el ratón y el teclado de este PC.\nSi no respondes en {ESPERA} s, se rechaza."
        yes = self._dialog(text, f"LaZoo: nuevo dispositivo {who[:4]}", True, ESPERA)
        if A.state(who) == "pendiente":
            A.decide(who, yes)
        self.refresh(force=True)
        return False

    def quit(self) -> None:
        self.Gtk.main_quit()

    def run(self, open_panel: bool = True) -> int:
        # 0.95: AT-SPI usa GLib por dentro; hay que registrar el bucle ANTES de
        # arrancar hilos de YouTube (sigues/anuncios/patrocinios/mando).
        try:
            import linux_yt
            linux_yt.registrar_glib(self.GLib)
        except Exception as exc:  # noqa: BLE001
            print(f"No pude registrar AT-SPI en el hilo del icono: {exc}", flush=True)
        # 0.83: el icono se crea ANTES del servidor. En 0.82, al crear el indicador
        # el vigilante del borde ya abría X11 en otro hilo y, en Python 3.14 (Ubuntu
        # 26.04), libayatana-appindicator moría con SIGSEGV.
        try:
            self._nuevo_indicador()
        except Exception as exc:  # noqa: BLE001
            print(f"No pude crear el icono de la bandeja: {exc}", flush=True)
            self.indicator = None
        if not self.start_server():
            print("No pude arrancar LaZoo: el puerto está ocupado o falta un permiso.", flush=True)
            try:
                import linux_yt
                linux_yt.quitar_glib()
            except Exception:  # noqa: BLE001
                pass
            return 1
        try:
            self.create()  # start_server (el de Windows) ya engancha _on_new
        except Exception as exc:  # noqa: BLE001
            print(f"El icono de la bandeja no está listo: {exc}. El Panel y el salto entre PCs siguen.", flush=True)
        if not os.environ.get("WAYLAND_DISPLAY"):  # 0.69: en Xorg, el portapapeles lo lleva GTK
            self.lazo.control.GTK_CLIP = GtkClip(self.Gtk, self.GLib)
        if self.port_wanted == 8787:  # el de siempre, no una copia de pruebas
            reparar_autostart()
        self.balloon("LaZoo está en marcha", f"Puerto {self.lazo.PORT}. El menú está en el icono de la bandeja.")
        if open_panel:
            self.open(self.url("/mesa"))
        try:
            self.Gtk.main()
        except KeyboardInterrupt:
            pass
        try:
            self.server.shutdown()
            self.server.server_close()
        except Exception:  # noqa: BLE001
            pass
        try:
            import linux_yt
            linux_yt.quitar_glib()
        except Exception:  # noqa: BLE001
            pass
        return 0


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="LaZoo en la bandeja de Linux")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--sin-ventana", action="store_true", help="no abrir el Panel de LaZoo al arrancar")
    parser.add_argument("--diagnostico", action="store_true", help="decir qué hay para la bandeja y salir")
    args, extra = parser.parse_known_args(argv)
    _x_hilos_antes_de_gtk()
    info = diagnose()
    if args.diagnostico:
        print(info, consejo(info) or "Todo listo para la bandeja.")
        return 0 if info["gtk"] and info["pantalla"] else 2
    if not (info["gtk"] and info["pantalla"]):
        print(consejo(info), flush=True)
        return 2  # iniciar.sh sigue con la consola
    if consejo(info):
        print(consejo(info), flush=True)
    return LinuxTray(args.port, extra).run(open_panel=not args.sin_ventana)


if __name__ == "__main__":
    sys.exit(main())
