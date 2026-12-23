#!/usr/bin/env python3
"""Lazo: mando del PC desde el móvil, en la misma Wi-Fi."""

from __future__ import annotations

import argparse
import collections
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

import sinventana

sinventana.install()

import aprobacion
import control
import protocol
import puente
import recordar
import sigues
import anuncios
import patrocinios
import despierto
import llamada
import avisar
import reportar
import milkilla
import sobre
import fluidez
import nombres
import sincro
import pcapc
import redes
import entrepcs

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
IMG_TYPES = {"svg": "image/svg+xml", "png": "image/png"}
VERSION = "0.113"
pcapc.VERSION = VERSION  # 0.70: el User-Agent de «Controlar otro PC» lleva la versión
PROTO = 2  # 0.57: versión del emparejamiento (saludo X25519 de 0.54). El móvil la compara.
PAIRING = protocol.Pairing()
APPROVALS = aprobacion.Approvals()
entrepcs.ENTRE.aprobados = lambda: APPROVALS.listing()
APPROVALS.auto = os.environ.get("LAZO_AUTOAPPROVE") == "1"  # SOLO pruebas; nunca por defecto
REJECTS = aprobacion.RejectLog()
STORE = recordar.Store()
PANEL_TITLE = "Panel de LaZoo"
PORT = 8787
VISITS: list[str] = []
VISITS_LOCK = threading.Lock()
MESA_OPENED = False
SCHEME = "http"
UPLOADS = puente.Uploads(control.received_dir)
control.set_desvio(pcapc.DesvioMovil())  # 0.111: con otro PC bajo control, el ratón del móvil va allí
pcapc.APUNTAR = lambda texto: conn_log(texto)  # 0.112: lo que tarda este PC cuando lo controla otro
entrepcs.ENTRE._uploads = lambda: UPLOADS  # 0.110: archivos entre PCs, en la misma carpeta de recibidos
control.EXTRA_FILES = lambda: entrepcs.ENTRE.para_movil()  # 0.113: el móvil también baja lo que llegó de otro PC
UP_PATH = re.compile(r"/api/up/([0-9a-f]{20})/(\d{1,7}|done|cancel)")
GET_PATH = re.compile(r"/api/get/(nube)/([0-9A-Za-z_-]{1,40})/(\d{1,7}|info)")
IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


ACTIONS = {
    "move": lambda body: control.move_mouse(body.get("dx", 0), body.get("dy", 0)),
    "click": lambda body: control.mouse_click(body.get("button", "left"), body.get("count", 1)),
    "down": lambda body: control.mouse_down(body.get("button", "left")),
    "up": lambda body: control.mouse_up(body.get("button", "left")),
    "smooth": lambda body: control.set_smoothing(body.get("on", False)),
    "continuo": lambda body: control.set_continuo(body.get("on", True)),
    "prediccion": lambda body: control.set_prediccion(body.get("on", True)),
    "inercia": lambda body: control.set_inercia(body.get("nivel")),
    "fin": lambda body: control.touch_end(),
    "ajuste": lambda body: control.set_ajuste(body),
    "vigilante": lambda body: control.set_vigilante(body.get("on", True)),
    "scroll": lambda body: control.scroll_mouse(body.get("dy", 0)),
    "key": lambda body: control.press_key(body.get("key", "")),
    "text": lambda body: control.type_text(body.get("text", "")),
    "volume": lambda body: control.system_volume(body.get("delta", 0)),
    "cursor": lambda body: control.set_cursor_mode(body.get("mode", "normal")),
    "window": lambda body: control.window_action(str(body.get("id", "")), str(body.get("action", ""))),
    "youtube": lambda body: control.youtube(str(body.get("action", "")), body),
    "spotify": lambda body: control.spotify(str(body.get("action", "")), body),
    "lab": lambda body: control.lab(str(body.get("action", "")), body),
    "system": lambda body: control.system_action(str(body.get("action", "")), body),
    "tabs": lambda body: control.window_tabs(str(body.get("id", ""))),
    "tab": lambda body: control.tab_action(str(body.get("id", "")), str(body.get("action", "")), body.get("index")),
    "screen": lambda body: control.window_to_screen(str(body.get("id", "")), body.get("screen", 0)),
}


def _private(ip: str) -> bool:
    try:
        a, b, _c, _d = (int(part) for part in ip.split("."))
    except ValueError:
        return False
    if a == 192 and b == 168:
        return True
    if a == 10:
        return True
    if a == 172 and 16 <= b <= 31:
        return True
    return False


def _rank(ip: str) -> tuple[int, str]:
    a, b = (int(part) for part in ip.split(".")[:2])
    if a == 192 and b == 168:
        return (0, ip)
    if a == 10:
        return (1, ip)
    return (2, ip)


# 0.77: la lista de direcciones sale de redes.py (interfaz, tipo y puerta de enlace). Antes se
# ponía primera «la IP con la que salgo a internet» (socket UDP a 8.8.8.8): con una VPN era la
# de la VPN (p. ej. 10.2.0.2) y el móvil no llegaba. Ese truco ya no se usa.
_IPS_CACHE: tuple[float, list] = (0.0, [])
IPS_TTL = 30.0  # 0.45: la ventana del PC pregunta cada 1,5 s; el sistema solo cada 30 s
_IP_QR: list[str] = []  # 0.77: IP elegida en el Panel para el QR (cacheada; "" = automática)


def _ips_from_system() -> list:
    global _IPS_CACHE
    now = time.monotonic()
    if _IPS_CACHE[1] and now - _IPS_CACHE[0] < IPS_TTL:
        return list(_IPS_CACHE[1])
    found = _ips_from_system_now()
    _IPS_CACHE = (now, found)
    return list(found)


def _ips_from_system_now() -> list[dict]:
    return redes.del_sistema()


def _como_interfaz(item) -> dict:
    if isinstance(item, dict):
        return item
    label, ip = item
    tipo, marca = redes.clasificar(label, "", None, ip)
    return redes.interfaz(ip, label, tipo, marca, True)


def ip_elegida() -> str:
    if not _IP_QR:
        _IP_QR.append(redes.elegida())
    return _IP_QR[0]


def elegir_ip(ip: str) -> dict:
    try:
        saved = redes.guardar_elegida(str(ip or ""))
    except ValueError as exc:
        raise control.ControlError(f"IP no válida: {exc}") from exc
    _IP_QR[:] = [saved]
    _QR_CACHE.clear()
    return {"ok": True, "elegida": saved, "redes": redes_lan()}


def redes_lan() -> list[dict]:
    """Todas las IPv4 de la red local, ordenadas (la primera va al QR), con su interfaz."""
    return redes.ordenar([_como_interfaz(x) for x in _ips_from_system()], ip_elegida())


def lan_ips() -> list[str]:
    return [ip for _label, ip in lan_targets()] or ["127.0.0.1"]


def lan_targets() -> list[tuple[str, str]]:
    """(etiqueta, ip) para QR, Panel, bandeja y PC a PC. Sin VPN ni virtuales salvo que no haya otra
    cosa o que se haya elegido una a mano en el Panel."""
    todas = redes_lan()
    fisicas = [it for it in todas if it["tipo"] not in ("vpn", "virtual") or it.get("elegida")]
    return [(it["label"], it["ip"]) for it in (fisicas or todas)]


def vpn_activa(lista: list[dict] | None = None) -> str:
    """Nombre de la VPN encendida («ProtonVPN», «VPN»...) o ""."""
    for it in (redes_lan() if lista is None else lista):
        if it["tipo"] == "vpn":
            return it["marca"] or "VPN"
    return ""


def phone_url(ip: str) -> str:
    return PAIRING.phone_url(SCHEME, ip, PORT)


def plain_url(ip: str) -> str:
    return f"{SCHEME}://{ip}:{PORT}/"


def qr_svg(url: str) -> str:
    import segno

    svg = segno.make(url, error="l").svg_inline(scale=8, border=4, dark="#000000", light="#ffffff")
    match = re.search(r'width="(\d+(?:\.\d+)?)"\s+height="(\d+(?:\.\d+)?)"', svg)
    if match and "viewBox" not in svg:
        width, height = match.group(1), match.group(2)
        svg = svg.replace("<svg ", f'<svg viewBox="0 0 {width} {height}" ', 1)
    return svg


def note_visit(ip: str) -> None:
    if ip in ("127.0.0.1", "::1"):
        return
    with VISITS_LOCK:
        if ip not in VISITS:
            VISITS.append(ip)
        del VISITS[:-6]


_QR_CACHE: dict[str, str] = {}


def connection_info() -> dict:
    """Panel de conexión de la ventana del PC (0.44). `connected` cuenta los móviles
    aprobados que han dado señal en los últimos protocol.ALIVE_SECONDS segundos
    (cualquier petición firmada o el WebSocket del ratón). Con 0, la ventana enseña QR y PIN."""
    targets = lan_targets()[:3]
    todas = redes_lan()
    qr = ""
    if targets:
        url = phone_url(targets[0][1])
        qr = _QR_CACHE.get(url, "")
        if not qr:
            try:
                qr = qr_svg(url)
            except Exception:
                qr = ""
            _QR_CACHE.clear()
            _QR_CACHE[url] = qr
    return {
        "connected": PAIRING.phone_count(),
        "otro_pc": PAIRING.away_count(),  # 0.69: móviles que se fueron a otro PC (naranja)
        "alive_seconds": protocol.ALIVE_SECONDS,
        "pin": PAIRING.pin,
        "qr": qr,
        "targets": [{"label": label, "ip": ip, "url": plain_url(ip)} for label, ip in targets],
        "redes": [{**{k: it[k] for k in ("label", "ip", "nombre", "tipo", "puerta", "vpn", "qr", "elegida")},
                   "url": plain_url(it["ip"])} for it in todas],  # 0.77: todas, con su interfaz
        "elegida": ip_elegida(),
        "vpn": vpn_activa(todas),
        "aviso_vpn": redes.AVISO_VPN if vpn_activa(todas) else "",
        "pending": len([d for d in APPROVALS.listing() if d["state"] == "pendiente"]),
        "waiting": [{"label": d["label"], "ip": d["ip"], "short": d["short"], "left": d["left"], "fp": d.get("fp", "")}
                    for d in APPROVALS.listing() if d["state"] == "pendiente"],
        "recordar": STORE.enabled(),
        "sigues": sigues.SIGUES.status()["on"],
        "sigues_info": {k: sigues.SIGUES.status()[k] for k in ("total", "hoy", "sesion", "ultimo")},
        "anuncios": anuncios.ANUNCIOS.status()["on"],
        "anuncios_info": {k: anuncios.ANUNCIOS.status()[k] for k in ("total", "hoy", "sesion", "ultimo")},
        "patrocinios": patrocinios.PATROCINIOS.status()["on"],
        "patrocinios_info": {k: v for k, v in patrocinios.PATROCINIOS.status().items()
                             if k in ("total", "hoy", "sesion", "ultimo", "ahorrado", "ahorrado_hoy",
                                      "categorias", "todas", "por_categoria", "ultimo_salto", "entero")},
        "despierto": despierto.DESPIERTO.status()["on"],
        "despierto_activo": despierto.DESPIERTO.status()["activo"],
        "silencio_llamada": llamada.SILENCIO.status()["on"],
        "silencio_llamada_activo": llamada.SILENCIO.status()["activo"],
        "reportar": reportar.resumen(),
        "avisar_salto": avisar.status()["avisar"],
        "approve_where": approve_where(),
        "version": VERSION,
        "diag": conn_diag(),
    }


def approve_where() -> str:
    """Dónde se aceptan los dispositivos nuevos (la única forma, 0.54)."""
    if sys.platform == "win32":
        return "en el aviso de Windows o en el icono de LaZoo de la bandeja"
    return "en la consola donde corre LaZoo (S/N)"


# 0.57: registro de conexión (sin claves, PIN, fichas ni pruebas): fase, id corto y resultado.
CONN_LOG: "collections.deque[str]" = collections.deque(maxlen=60)


def conn_log(text: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {text}"
    CONN_LOG.append(line)
    try:  # una consola cp1252 (iniciar.bat) no debe tumbar el emparejamiento por un carácter
        print(f"  [conexión] {text}", flush=True)
    except Exception:
        pass


def conn_diag() -> str:
    """Texto para «Copiar diagnóstico de conexión» del Panel."""
    rows = APPROVALS.listing()
    head = [f"LaZoo PC {VERSION} · protocolo {PROTO} · {sys.platform}",
            f"Recordar dispositivos: {'sí' if STORE.enabled() else 'no'} · conectados: {PAIRING.phone_count()}",
            "Dispositivos: " + (", ".join(f"{d['short']}={d['state']}" for d in rows) or "ninguno"),
            "IPs: " + (", ".join(f"{it['ip']} ({it['label']}{', QR' if it['qr'] else ''})" for it in redes_lan()) or "sin red"), "--- últimos pasos ---"]
    return "\n".join(head + list(CONN_LOG))


_DENY_SEEN: dict[str, float] = {}
# 0.57: expulsados desde el PC. Su clave sigue siendo la del PC, así que antes volvían a pedir
# permiso solos con cada sondeo; ahora reciben 401 «expulsado» y vuelven a emparejar (QR/PIN).
KICKED: set[str] = set()


def _deny_note(who: str, why: str) -> None:
    """Una línea por móvil y motivo cada 30 s (p. ej. clave vieja tras «Olvidar todos»)."""
    if why == "repetida":
        return
    key, now = f"{who[:4]}:{why}", time.time()
    if now - _DENY_SEEN.get(key, 0) < 30:
        return
    if len(_DENY_SEEN) > 200:
        _DENY_SEEN.clear()
    _DENY_SEEN[key] = now
    conn_log(f"{who[:4]} petición rechazada: {'clave vieja o de otro PC' if why == 'firma' else 'reloj distinto' if why == 'hora' else why}")


def persist_devices() -> None:
    """Con «Recordar dispositivos», guarda clave y aprobados tras cada cambio.

    0.57: NUNCA lanza. En 0.54-0.56 un `ctypes.ArgumentError` de DPAPI salía de aquí dentro de
    /api/pair/wait y el móvil aceptado se quedaba sin su clave (ver recordar._dpapi_fns)."""
    if APPROVALS.auto:
        return
    try:
        if STORE.enabled():
            STORE.save(PAIRING.key, APPROVALS.approved_rows())
    except Exception as exc:
        conn_log(f"no pude guardar los dispositivos recordados ({type(exc).__name__})")


def set_remember(on: bool) -> dict:
    STORE.set_enabled(bool(on), PAIRING.key if on else None, APPROVALS.approved_rows() if on else None)
    print(f"  Recordar dispositivos: {'sí' if on else 'no'}", flush=True)
    return {"ok": True, "recordar": STORE.enabled()}


def forget_all() -> dict:
    """«Olvidar todos»: borra clave y lista, clave nueva, fuera todas las sesiones."""
    count = APPROVALS.kick_all()
    KICKED.clear()  # con la clave nueva, cualquier clave vieja ya da 401 «stale»
    STORE.forget()
    PAIRING.rekey()
    _QR_CACHE.clear()
    conn_log(f"olvidar todos: {count} fuera, clave nueva")
    print(f"  Olvidados todos los dispositivos ({count}). Clave nueva: hay que volver a emparejar.", flush=True)
    return {"ok": True, "count": count, "recordar": STORE.enabled()}


def kick_device(who: str) -> bool:
    """Expulsa un móvil (Panel, bandeja o el propio móvil). 0.57: queda en KICKED hasta que
    vuelva a emparejar, para que sepa que debe enseñar el QR/PIN en vez de reintentar."""
    done = APPROVALS.kick(who)
    if done:
        KICKED.add(who)
    pcapc.RECEPCION.cortar(who)  # 0.70: si era un PC que controlaba este, se corta ya (y suelta las teclas)
    PAIRING.phone_gone(who)
    PAIRING.away_gone(who)
    llamada.SILENCIO.aviso_desconexion(who)
    conn_log(f"{who[:4]} expulsado" if done else f"{who[:4]} expulsar: no estaba")
    return done


def kick_everyone() -> int:
    KICKED.update(d["id"] for d in APPROVALS.listing() if d["state"] == "aprobado")
    count = APPROVALS.kick_all()
    pcapc.RECEPCION.cortar()
    PAIRING.forget_phones()
    conn_log(f"expulsados todos ({count})")
    return count


def _log_decision(who: str, ok: bool) -> None:
    conn_log(f"{who[:4]} {'aceptado' if ok else 'rechazado'} en el PC")


def load_remembered() -> int:
    if APPROVALS.auto:
        return 0
    try:
        saved = STORE.load()
    except Exception as exc:
        conn_log(f"no pude leer los dispositivos recordados ({type(exc).__name__})")
        saved = None
    if not saved:
        return 0
    key, rows = saved
    if key is None:
        # 0.62: clave de 0.61 o anterior, que tenían todos los móviles. Clave nueva (la de arranque)
        # y se guarda ya; los aprobados siguen en la lista y solo vuelven a escanear el QR una vez.
        APPROVALS.preload(rows)
        persist_devices()
        conn_log(f"clave de antes de 0.62: clave nueva; {len(rows)} recordados vuelven a escanear el QR")
        return len(rows)
    PAIRING.set_key(key)
    APPROVALS.preload(rows)
    conn_log(f"recordados al arrancar: {len(rows)}")
    return len(rows)


def connect_page() -> bytes:
    targets = lan_targets()[:3]
    blocks: list[str] = []
    for index, (label, ip) in enumerate(targets):
        url = plain_url(ip)
        try:
            svg = qr_svg(phone_url(ip))
        except Exception:
            svg = ""
        blocks.append(
            f"""<section class="card">
              <p class="hint pin-line">PIN {escape(PAIRING.pin)}</p>
              <div class="qr">{svg if index == 0 else ""}</div>
              <h2>{escape(label)}</h2>
              <p class="url">{escape(url)}</p>
            </section>"""
        )
    if not blocks:
        blocks.append("<p>No veo una Wi-Fi en este PC.</p>")
    page = f"""<!DOCTYPE html>
<html lang="es">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>QR · {PANEL_TITLE}</title>
  <style>
    body {{ margin: 0; background: #141210; color: #f3eee6; font-family: "Segoe UI", system-ui, sans-serif; }}
    main {{ max-width: 520px; margin: 0 auto; padding: 48px 16px; text-align: center; }}
    .top {{
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 8px;
      margin-bottom: 8px;
    }}
    .brand {{
      display: flex;
      align-items: baseline;
      justify-content: center;
      margin: 0;
      font-family: Georgia, "Times New Roman", serif;
      font-style: italic;
      font-size: 72px;
      line-height: 1;
    }}
    .ver {{ margin: 0; font-size: 12px; letter-spacing: 0.14em; color: #c4b8aa; }}
    .oo {{ display: inline-flex; align-items: center; }}
    .bridge {{
      width: 0; height: 4px; border-radius: 99px; background: transparent;
      transition: width 0.35s ease, background 0.35s ease, box-shadow 0.35s ease;
    }}
    .o.right {{ transition: margin-left 0.35s ease; }}
    .top[data-link="on"] .bridge {{ width: 28px; background: #3dbe6e; box-shadow: 0 0 12px #3dbe6e; }}
    .top[data-link="on"] .oo {{ color: #3dbe6e; }}
    .top[data-link="off"] .o.right {{ margin-left: -0.55em; }}
    .top[data-link="off"] .oo {{ color: #e23b3b; text-shadow: 0 0 16px rgba(226, 59, 59, 0.9); }}
    #link-label {{ margin: 4px 0 0; font-size: 13px; letter-spacing: 0.08em; text-transform: uppercase; }}
    .top[data-link="on"] #link-label {{ color: #3dbe6e; }}
    .top[data-link="off"] #link-label {{ color: #e23b3b; }}
    h1 {{ font-weight: 500; font-size: 1.4rem; margin: 18px 0 8px; }}
    h2 {{ font-size: 1rem; font-weight: 500; color: #e07a3d; }}
    .card {{ margin: 0 auto 28px; }}
    .qr {{
      width: min(240px, calc(100vw - 80px));
      aspect-ratio: 1;
      margin: 16px auto 0;
      background: #fff;
      padding: 16px;
      box-sizing: content-box;
    }}
    .qr:empty {{ display: none; }}
    svg {{ width: 100%; height: 100%; display: block; }}
    .url {{ font-size: 1.35rem; color: #fff; word-break: break-all; margin: 14px 0 4px; }}
    .hint {{ margin: 8px 0 0; letter-spacing: 0.18em; font-size: 2rem; color: #fff; }}
    .note {{ color: #c4b8aa; font-size: 0.95rem; }}
    a {{ color: #e07a3d; }}
    body.on #pair {{ display: none; }}
    #pair {{ display: block; }}
  </style>
</head>
<body>
  <main>
    <header id="status" class="top" data-link="off">
      <div class="brand" aria-hidden="true"><span>LaZ</span><span class="oo"><span class="o">o</span><span class="bridge"></span><span class="o right">o</span></span></div>
      <p class="ver">{VERSION}</p>
      <p id="link-label">Sin conexión</p>
    </header>
    <div id="pair">
      {''.join(blocks)}
      <p id="ayuda" class="note">Misma Wi-Fi. El QR solo sirve para pedir permiso: la clave llega al móvil cuando lo aceptas en este PC.</p>
    </div>
    <p id="pending" class="note" hidden>Hay un dispositivo esperando aprobación: acéptalo {escape(approve_where())}.</p>
    <p class="note"><a href="/mesa">Abrir el {PANEL_TITLE}</a></p>
    <p class="note">Solo acepta conexiones de tu red local.</p>
  </main>
  <script>
    async function tick() {{
      try {{
        const data = await fetch("/api/seen").then((res) => res.json());
        const bar = document.querySelector("#status");
        const on = data.paired === true;
        const otro = !on && data.otro > 0;  // 0.69: el móvil está en otro PC (naranja)
        document.body.classList.toggle("on", on);
        bar.dataset.link = on ? "on" : otro ? "otro" : "off";
        document.querySelector("#link-label").textContent = on ? "Móvil conectado" : otro ? "Móvil en otro PC" : "Sin conexión";
        document.querySelector("#pending").hidden = !(data.pending || []).length;
      }} catch (_err) {{}}
    }}
    tick();
    setInterval(tick, 2000);
  </script>
</body>
</html>"""
    return page.encode()


def client_ip(request, client_address) -> str:
    """IP real del socket. X-Forwarded-For no se mira nunca: LaZoo no va detrás de un proxy."""
    return str(client_address[0])


class LazoServer(ThreadingHTTPServer):
    def verify_request(self, request, client_address) -> bool:  # antes de leer nada
        ip = client_ip(request, client_address)
        if aprobacion.allowed(ip):
            return True
        REJECTS.note(ip)
        return False


def _lista_archivos(remoto: bool) -> dict:
    """La mesa. 0.113: para el móvil, también lo que llegó de otro PC (así ve lo mismo esté
    conectado al PC que esté). El Panel ya lo enseña con los recibidos."""
    data = control.list_files()
    if not remoto:
        return data
    try:
        extra = [{k: v for k, v in fila.items() if k != "ruta"} for fila in entrepcs.ENTRE.para_movil()]
    except Exception:  # noqa: BLE001
        extra = []
    return {**data, "files": sorted(list(data.get("files", [])) + extra, key=lambda f: int(f.get("at") or 0), reverse=True)}


def _archivo_nuevo(resultado: dict, del_movil: bool = False) -> dict:
    """0.113: hay un archivo nuevo en este PC: se apunta si lo mandó un móvil y se avisa para que
    vaya a los otros PCs en la vuelta siguiente."""
    try:
        if del_movil and isinstance(resultado, dict) and resultado.get("name") and not resultado.get("skipped"):
            entrepcs.ENTRE.nuevo_del_movil(str(resultado["name"]))
        sincro.SINCRO.avisar()
    except Exception:  # noqa: BLE001
        pass
    return resultado


def _archivos_pc(body: dict) -> dict:
    """0.110: órdenes del Panel para «Archivos entre PCs»."""
    try:
        if "recibir" in body:
            pcapc.AJUSTES.set_archivos(body.get("recibir") is True)
        elif "compartir" in body:  # 0.113
            pcapc.AJUSTES.set_compartir_archivos(body.get("compartir") is True)
            sincro.SINCRO.avisar()
        elif "quitar" in body:
            entrepcs.ENTRE.quitar(str(body.get("quitar", "")))
        elif "enviar" in body:
            entrepcs.ENTRE.enviar(str(body.get("enviar", "")), str(body.get("a", "")))
    except entrepcs.ErrorArchivo as exc:
        raise control.ControlError(str(exc)) from exc
    return entrepcs.ENTRE.ver()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args) -> None:
        return

    remote = True
    denied = ""
    peer: str | None = None  # 0.62: id del móvil ya verificado en esta petición (su clave sella y abre)

    def handle_one_request(self) -> None:
        self.peer = None  # cada petición de una conexión keep-alive empieza sin móvil verificado
        super().handle_one_request()

    def _loopback(self) -> bool:
        return self.client_address[0] in ("127.0.0.1", "::1")

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        return host in ("127.0.0.1", "localhost", "::1")

    def _ws_query(self) -> dict[str, str]:
        return {key: values[0] for key, values in parse_qs(urlsplit(self.path).query).items()}

    def _who(self, ws: bool = False) -> str:
        found = self._ws_query().get("i", "") if ws else self.headers.get(protocol.H_ID, "")
        if re.fullmatch(r"[0-9a-f]{8,40}", found or ""):
            return found
        return self.client_address[0]

    def _authed(self, ws: bool = False, allow_pending: bool = False) -> bool:
        """El PC se fía de sí mismo, pero no de una web abierta en su navegador: pide la
        cabecera `X-Lazo-Local` (una web ajena no puede ponerla) y un Host de este PC. El
        móvil firma cada petición con la clave del QR; ver protocol.py."""
        self.remote = not self._loopback()
        self.denied = ""
        self.peer = None
        if not self.remote:
            if not self._host_ok():
                return False
            if ws:
                origin = self.headers.get("Origin")
                return not origin or urlsplit(origin).netloc == self.headers.get("Host")
            return self.headers.get("X-Lazo-Local") == "1"
        path = self.path.split("?", 1)[0]
        if ws:
            query = self._ws_query()
            got, length = (query.get("t", ""), query.get("n", ""), query.get("s", "")), 0
        else:
            got = tuple(self.headers.get(name, "") for name in (protocol.H_T, protocol.H_N, protocol.H_S))
            length = int(self.headers.get("Content-Length", "0") or 0)
        if not got[2] or self._who(ws) == self.client_address[0]:
            return False
        # 0.62: la firma tiene que ser de la clave de ESTE id (cambiar el id ya no sirve).
        self.denied = PAIRING.verify(self.command, path, length, *got, who=self._who(ws))
        if self.denied in ("ok", "hora"):
            self.peer = self._who(ws)  # firma de su clave: la respuesta (también «reloj distinto») va sellada para él
        if self.denied != "ok":
            _deny_note(self._who(ws), self.denied)
            return False
        who = self._who(ws)
        if who in KICKED:
            self.denied = "expulsado"
            _deny_note(who, "expulsado")
            return False
        if not allow_pending:
            state = APPROVALS.check(who, self.headers.get("User-Agent", ""), self.client_address[0])
            if state != "ok":
                self.denied = state
                maybe_open_mesa()
                return False
        PAIRING.note_phone(who)
        despierto.DESPIERTO.touch()  # 0.63: el PC no se bloquea ni se duerme mientras se usa
        maybe_open_mesa()
        return True

    def _drain(self) -> None:
        """Lee el cuerpo que no vamos a usar; en Windows, cerrar con datos sin leer corta la respuesta."""
        try:
            left = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return
        if left > 4 * 1024 * 1024:
            return
        self.connection.settimeout(2)
        while left > 0:
            chunk = self.rfile.read(min(left, 65536))
            if not chunk:
                break
            left -= len(chunk)

    def _unauth(self) -> None:
        self.close_connection = True
        self._drain()
        if self.denied == "pendiente":
            self._send(403, {"error": "Pendiente de aprobación", "pending": True})
        elif self.denied == "rechazado":
            self._send(403, {"error": "El PC rechazó este dispositivo", "rejected": True})
        elif self.denied == "expulsado":
            self._send(401, {"error": "El PC expulsó este móvil: vuelve a emparejar con el QR o el PIN", "kicked": True}, seal=False)
        elif self.denied == "firma":
            self._send(401, {"error": "El PC ya no reconoce la clave de este móvil (olvidado o PC reiniciado): vuelve a emparejar", "stale": True}, seal=False)
        elif self.denied == "hora":
            self._send(401, {"error": "El reloj del móvil no coincide con el del PC", "clock": True})
        else:
            self._send(401, {"error": "Entra con el QR"}, seal=False)

    def _send(self, code: int, payload: dict | None = None, body: bytes | None = None, content_type: str = "application/json", seal: bool = True) -> None:
        data = body if body is not None else json.dumps(payload or {}, ensure_ascii=False).encode()
        if body is None and seal and self.headers.get("X-Seal") == "1":
            data = PAIRING.seal(data, self.peer)
            content_type = "application/octet-stream"
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _read_json(self, need_seal: bool | None = None) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > 120000:
            raise control.ControlError("petición demasiado grande")
        raw = self.rfile.read(length) if length else b"{}"
        if (self.remote if need_seal is None else need_seal) and length and not raw.startswith(protocol.MAGIC):
            raise control.ControlError("hace falta cifrado")
        if raw.startswith(protocol.MAGIC):
            try:
                raw = PAIRING.open(raw, self.peer)
            except protocol.ProtocolError as exc:
                raise control.ControlError(str(exc)) from exc
        try:
            data = json.loads(raw.decode() or "{}")
        except json.JSONDecodeError as exc:
            raise control.ControlError("JSON no válido") from exc
        if not isinstance(data, dict):
            raise control.ControlError("JSON no válido")
        return data

    def do_GET(self) -> None:  # noqa: N802
        note_visit(self.client_address[0])
        path = self.path.split("?", 1)[0]
        if path == "/ws":
            self._pointer_socket()
            return
        if path == pcapc.RUTA:
            self._kvm_socket()  # 0.70: otro PC controla este (pcapc.py)
            return
        if path == "/api/pcapc":
            self._local_only(lambda _body: self._pcapc_estado())
            return
        if path in ("/", "/index.html"):
            self._file(STATIC / "index.html", "text/html; charset=utf-8")
            return
        if path == "/app.css":
            self._file(STATIC / "app.css", "text/css; charset=utf-8")
            return
        if path == "/app.js":
            self._file(STATIC / "app.js", "text/javascript; charset=utf-8")
            return
        if path == "/seal.js":
            self._file(STATIC / "seal.js", "text/javascript; charset=utf-8")
            return
        if path == "/jsqr.js":
            self._file(STATIC / "jsqr.js", "text/javascript; charset=utf-8")
            return
        if path == "/jsqr-LICENSE.txt":
            self._file(STATIC / "jsqr-LICENSE.txt", "text/plain; charset=utf-8")
            return
        if path == "/logo.js":
            self._file(STATIC / "logo.js", "text/javascript; charset=utf-8")
            return
        if path == "/favicon.ico":
            self._file(STATIC / "lazoo.ico", "image/x-icon")
            return
        if path == "/manifest.webmanifest":
            self._file(STATIC / "manifest.webmanifest", "application/manifest+json; charset=utf-8")
            return
        if path.startswith("/img/"):
            # 0.55: logotipo e iconos. Solo nombres sencillos de static/img (sin subcarpetas).
            name = path[5:]
            kind = IMG_TYPES.get(name.rsplit(".", 1)[-1]) if re.fullmatch(r"[a-z0-9-]+\.(svg|png)", name) else None
            if kind is None:
                self._send(404, {"error": "no está"})
                return
            self._file(STATIC / "img" / name, kind)
            return
        if path == "/puente-worker.js":
            self._file(STATIC / "puente-worker.js", "text/javascript; charset=utf-8")
            return
        if path == "/mesa":
            self._file(STATIC / "mesa.html", "text/html; charset=utf-8")
            return
        if path == "/conectar":
            host = self.client_address[0]
            if not (_local_pc(host) and self._host_ok()):
                self._send(404, {"error": "no está"})
                return
            self._send(200, body=connect_page(), content_type="text/html; charset=utf-8")
            return
        if path == "/api/conexion":
            if not (_local_pc(self.client_address[0]) and self._host_ok()):
                self._send(404, {"error": "no está"})
                return
            self._send(200, connection_info(), seal=False)
            return
        if path == "/api/historial":
            # 0.66: historial de anuncios y patrocinios saltados (solo el Panel de este PC).
            if not (_local_pc(self.client_address[0]) and self._host_ok()):
                self._send(404, {"error": "no está"})
                return
            import historial

            self._send(200, historial.HISTORIAL.status(), seal=False)
            return
        if path == "/api/time":
            self._send(200, {"t": int(time.time() * 1000), "version": VERSION, "proto": PROTO}, seal=False)
            return
        if path == "/api/seen":
            if not (_local_pc(self.client_address[0]) and self._host_ok()):
                self._send(404, {"error": "no está"})
                return
            self._send(200, {"visits": list(VISITS), "paired": PAIRING.phone_online(), "otro": PAIRING.away_count(), "pending": [d for d in APPROVALS.listing() if d["state"] == "pendiente"]})
            return
        if path == "/api/windows":
            self._guard(lambda _body: control.windows_with_icons())
            return
        if path == "/api/screens":
            self._guard(lambda _body: {**control.screens_info(), **control.system_caps()})
            return
        if path == "/api/clipboard":
            self._guard(lambda _body: control.clipboard_history())
            return
        if path == "/api/files":
            self._guard(lambda _body: _lista_archivos(self.remote))
            return
        if path == "/api/archivos-pc":
            self._local_only(lambda _body: entrepcs.ENTRE.ver())
            return
        if path == "/api/photos":
            self._guard(lambda _body: control.list_photos())
            return
        match = GET_PATH.fullmatch(path)
        if match:
            self._get_chunk(*match.groups())
            return
        if path.startswith("/api/files/"):
            self._download(path.rsplit("/", 1)[-1])
            return
        if path == "/api/aprobacion":
            if not self._authed(allow_pending=True):
                self._unauth()
                return
            who = self._who()
            state = APPROVALS.state(who) if self.remote else "aprobado"
            if state == "nuevo":
                state = {"ok": "aprobado"}.get(APPROVALS.check(who, self.headers.get("User-Agent", ""), self.client_address[0]), "pendiente")
            self._send(200, {"state": state})
            return
        if path == "/api/dispositivos":
            self._guard(lambda _body: {"devices": APPROVALS.listing(), "me": self._who() if self.remote else ""})
            return
        if path == "/api/recordar":
            self._local_only(lambda _body: {"recordar": STORE.enabled(), "devices": APPROVALS.approved_rows()})
            return
        if path == "/api/sigues":
            self._guard(lambda _body: sigues.SIGUES.status())
            return
        if path == "/api/anuncios":
            self._guard(lambda _body: anuncios.ANUNCIOS.status())
            return
        if path == "/api/patrocinios":
            self._guard(lambda _body: patrocinios.PATROCINIOS.status())
            return
        if path == "/api/avisar":
            self._guard(lambda _body: avisar.status())
        if path == "/api/reportar":
            self._guard(lambda _body: reportar.status())
            return
        if path == "/api/despierto":
            self._guard(lambda _body: despierto.DESPIERTO.status())
            return
        if path == "/api/llamada":
            self._guard(lambda _body: llamada.SILENCIO.status())
            return
        if path == "/api/status":
            self._guard(lambda _body: {**control.status(), **pcapc.para_movil(), "version": VERSION,
                                       "milkilla": milkilla.VIGIA.viva(),
                                       "movil_nombre": aprobacion.APODOS.get(self.peer or "", es_pc=False)})
            return
        if path == "/api/about":
            self._guard(lambda _body: sobre.about(ROOT, VERSION, qr_svg))
            return
        if path == "/api/diag/raton":
            self._guard(lambda _body: mouse_diag())
            return
        if path == "/api/caret":
            self._guard(lambda _body: {"typing": control.typing_focus()})
            return
        self._send(404, {"error": "no está"})

    def _pointer_socket(self) -> None:
        if self.headers.get("Upgrade", "").lower() != "websocket":
            self._send(426, {"error": "hace falta websocket"})
            return
        if not self._authed(ws=True):
            self._unauth()
            return
        accept = protocol.ws_accept(self.headers.get("Sec-WebSocket-Key", ""))
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()
        sock = self.connection
        sock.settimeout(None)
        try:  # 0.48: sin Nagle, cada eco sale al momento
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        who = self._who(ws=True)
        try:
            remote = self.remote

            def move(dx: int, dy: int) -> object:
                if remote and not APPROVALS.is_ok(who):
                    raise OSError("expulsado")
                return control.move_mouse(dx, dy)

            protocol.pointer_loop(sock, PAIRING, move, who, require_seal=remote)
        except control.ControlError:
            pass
        finally:
            self.close_connection = True
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _kvm_socket(self) -> None:
        """0.70: canal de «Controlar otro PC». Siempre firmado con la clave de ESE dispositivo
        (también desde 127.0.0.1), solo aprobados y solo si este PC lo permite. Ver pcapc.py."""
        self.remote = True
        self.peer = None
        if self.headers.get("Upgrade", "").lower() != "websocket":
            self._send(426, {"error": "hace falta websocket"}, seal=False)
            return
        if not pcapc.AJUSTES.permitir:
            self._send(403, {"error": "Este PC no deja que otro PC lo controle", "apagado": True}, seal=False)
            return
        query = self._ws_query()
        who = self._who(ws=True)
        if who == self.client_address[0] or not query.get("s"):
            self._send(401, {"error": "Falta la firma"}, seal=False)
            return
        self.denied = PAIRING.verify("GET", pcapc.RUTA, 0, query.get("t", ""), query.get("n", ""), query.get("s", ""), who=who)
        if self.denied == "ok" and who in KICKED:
            self.denied = "expulsado"
        if self.denied == "ok":
            state = APPROVALS.check(who, self.headers.get("User-Agent", ""), self.client_address[0])
            self.denied = "ok" if state == "ok" else state
        if self.denied != "ok":
            _deny_note(who, self.denied)
            self._unauth()
            return
        try:
            pcapc.RECEPCION.inyector()
        except pcapc.ErrorPC as exc:
            self._send(503, {"error": str(exc)}, seal=False)
            return
        nombre = next((d["label"] for d in APPROVALS.listing() if d["id"] == who), "otro PC").removeprefix("PC · ")
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", protocol.ws_accept(self.headers.get("Sec-WebSocket-Key", "")))
        self.send_header("X-LaZoo-KVM", str(pcapc.KVM_VERSION))  # 0.74: 2; 0.76: 3 imágenes; 0.79: 4 borde
        self.end_headers()
        sock = self.connection
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        last_touch = [0.0]

        def touch() -> None:
            PAIRING.note_phone(who)
            now = time.monotonic()
            if now - last_touch[0] > 5:
                last_touch[0] = now
                despierto.DESPIERTO.touch()

        conn_log(f"{who[:4]} controla este PC desde otro PC (LaZoo {VERSION})")
        try:
            why = pcapc.RECEPCION.atender(
                sock, who, nombre,
                abrir=lambda blob: PAIRING.open(blob, who),
                sellar=lambda data: PAIRING.seal(data, who),
                vivo=lambda: pcapc.AJUSTES.permitir and who not in KICKED and APPROVALS.is_ok(who),
                tocar=touch, marcar=control._mark_injected)
            conn_log(f"{who[:4]} deja de controlar este PC ({why}) (LaZoo {VERSION})")
        finally:
            PAIRING.phone_gone(who)
            llamada.SILENCIO.aviso_desconexion(who)
            self.close_connection = True
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _renombrar(self, body: dict) -> dict:
        who = str(body.get("id", ""))[:40]
        fila = next((d for d in APPROVALS.listing() if d["id"] == who), None)
        if fila is None:
            raise control.ControlError("Ese dispositivo ya no está")
        try:  # 0.76: es el nombre común (nombres.py): lo verán igual los demás PCs y móviles
            apodo = aprobacion.APODOS.poner(who, str(body.get("nombre", ""))[:200], es_pc=bool(fila.get("es_pc")))
        except ValueError as exc:
            raise control.ControlError(str(exc)) from exc
        return {"ok": True, "apodo": apodo}

    def _nombre(self, body: dict) -> dict:
        """0.76: renombrar desde el Panel o desde el móvil, con el nombre común (nombres.py).
        Panel: {"id": dispositivo} | {"pc": PC de la lista} | {"este": true}. Móvil (firmado):
        {"yo": true} (el propio móvil) | {"este": true} (este PC) | {"host": "IP:puerto"} (otro PC
        que este conoce)."""
        texto = str(body.get("nombre", ""))[:200]
        movil = self.peer if self.remote else None
        try:
            if body.get("este") is True:
                n = pcapc.AJUSTES.set_nombre(texto)
            elif movil and body.get("yo") is True:
                n = aprobacion.APODOS.poner(movil, texto, es_pc=False)
            elif body.get("host"):
                host = str(body.get("host"))[:120]
                clave = nombres.NOMBRES.clave_de_host(host)
                if not clave:
                    pc = next((r for r in pcapc.PCS.listar() if f"{r['host']}:{r['puerto']}" == host), None)
                    if pc is None:
                        raise control.ControlError("Este PC no conoce ese PC: renómbralo desde él")
                    n = pcapc.PCS.renombrar(pc["id"], texto)["apodo"]
                else:
                    n = nombres.NOMBRES.poner(clave, texto)
            elif not self.remote and body.get("pc"):
                n = pcapc.PCS.renombrar(str(body.get("pc"))[:40], texto)["apodo"]
            elif not self.remote and body.get("id"):
                n = self._renombrar({"id": body.get("id"), "nombre": texto})["apodo"]
            else:
                raise control.ControlError("¿A quién renombro?")
        except pcapc.ErrorPC as exc:
            raise control.ControlError(str(exc)) from exc
        except ValueError as exc:
            raise control.ControlError(str(exc)) from exc
        return {"ok": True, "nombre": n}

    def _pc_sync(self) -> None:
        """0.76: otro PC (aprobado aquí, «PC · …») sincroniza notas y nombres. Firmado con la clave
        de ESE dispositivo y sellado, también desde 127.0.0.1; no cuenta como móvil conectado."""
        hecho = self._pc_firmado(sincro.RUTA, sincro.MAX_CUERPO)
        if hecho is None:
            return
        who, raw = hecho
        try:
            body = sincro.leer_cuerpo(PAIRING.open(raw, who)) if raw.startswith(protocol.MAGIC) else None
        except (protocol.ProtocolError, ValueError, UnicodeError):
            body = None
        if not isinstance(body, dict):
            self._send(400, {"error": "Hace falta cifrado"})
            return
        try:
            code, resp = sincro.atender(who, self.client_address[0], body)
        except Exception:  # noqa: BLE001
            code, resp = 500, {"error": "El PC no pudo sincronizar"}
        self._send(code, resp)

    def _pc_archivo(self) -> None:
        """0.110: otro PC (aprobado aquí) manda un archivo a este o recoge uno que le espera. Misma
        puerta que la sincronización: firmado con su clave y sellado, ida y vuelta."""
        hecho = self._pc_firmado(entrepcs.RUTA, entrepcs.MAX_CUERPO)
        if hecho is None:
            return
        who, raw = hecho
        try:
            cab, datos = entrepcs.desempaquetar(PAIRING.open(raw, who))
        except (protocol.ProtocolError, ValueError, UnicodeError):
            self._send(400, {"error": "Hace falta cifrado"})
            return
        code = 200
        try:
            cab, datos = entrepcs.ENTRE.atender(who, aprobacion.APODOS.get(who, es_pc=True) or "otro PC", cab, datos)
        except entrepcs.ErrorArchivo as exc:
            code, cab, datos = exc.code, {"error": str(exc)}, b""
        except Exception:  # noqa: BLE001
            code, cab, datos = 500, {"error": "El PC no pudo leer o escribir el disco"}, b""
        self._send(code, body=PAIRING.seal(entrepcs.empaquetar(cab, datos), who), content_type="application/octet-stream")

    def _pc_firmado(self, ruta: str, tope: int) -> tuple[str, bytes] | None:
        """La puerta de las rutas entre PCs: firma de un dispositivo aprobado que sea un PC. Devuelve
        (id, cuerpo aún sellado) o None si ya contestó con el motivo."""
        self.remote = True
        self.peer = None
        self.close_connection = True
        who = self._who()
        got = tuple(self.headers.get(name, "") for name in (protocol.H_T, protocol.H_N, protocol.H_S))
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
        except ValueError:
            length = -1
        if who == self.client_address[0] or not got[2]:
            self._drain()
            self._send(401, {"error": "Falta la firma"}, seal=False)
            return
        if not 0 < length <= tope:
            self._send(413, {"error": "Demasiado grande"}, seal=False)
            return None
        self.denied = PAIRING.verify("POST", ruta, length, *got, who=who)
        if self.denied in ("ok", "hora"):
            # 0.78: la firma es de su clave: lo que se le conteste («reloj distinto», «pendiente»)
            # va sellado para él, como en _authed. Antes iba con la clave general y el otro PC
            # no podía leer el motivo (salía «la respuesta no está sellada con su clave»).
            self.peer = who
        if self.denied == "ok" and who in KICKED:
            self.denied = "expulsado"
        fila = None
        if self.denied == "ok":
            fila = next((d for d in APPROVALS.listing() if d["id"] == who), None)
            if fila is None:
                self.denied = "firma"
            elif fila["state"] != "aprobado":
                self.denied = "pendiente" if fila["state"] == "pendiente" else "rechazado"
        if self.denied != "ok":
            _deny_note(who, self.denied)
            self._unauth()
            return
        self.peer = who
        if not fila.get("es_pc"):
            self._drain()
            self._send(403, {"error": "Solo para otro PC con LaZoo"})
            return None
        return who, self.rfile.read(length)

    def _pcapc_estado(self) -> dict:
        data = pcapc.estado()
        if data["permitir"]:  # para emparejar desde el otro PC (aunque haya un móvil conectado)
            data["pin"] = PAIRING.pin
            data["direcciones"] = [f"{ip}:{PORT}" for _label, ip in lan_targets()[:3]]
        return data

    def _pcapc(self, step: str, body: dict) -> dict:
        try:
            if step == "permitir":
                on = pcapc.AJUSTES.set_permitir(body.get("on") is True)
                if not on:
                    pcapc.RECEPCION.cortar()
            elif step == "tecla":
                pcapc.AJUSTES.set_tecla(str(body.get("tecla", ""))[:40])
                pcapc.CONTROL.armar()
            elif step == "anadir":
                pcapc.EMPAREJAR.empezar(str(body.get("destino", ""))[:120], str(body.get("pin", ""))[:12])
            elif step == "controlar":
                pcapc.CONTROL.iniciar(str(body.get("id", ""))[:40] or None)
            elif step == "soltar":
                pcapc.CONTROL.parar("Has vuelto a este PC.")
            elif step == "olvidar":
                pcapc.olvidar(str(body.get("id", ""))[:40])
            elif step == "renombrar":  # 0.71: nombre propio de un PC de la lista
                pcapc.PCS.renombrar(str(body.get("id", ""))[:40], str(body.get("nombre", ""))[:200])
                pcapc.CONTROL.armar()
            elif step == "nombre":  # 0.72: nombre de este PC para los móviles
                pcapc.AJUSTES.set_nombre(str(body.get("nombre", ""))[:200])
            elif step == "portapapeles":  # 0.71: «Compartir portapapeles al cambiar de PC»
                pcapc.AJUSTES.set_portapapeles(body.get("on") is True)
            elif step == "compartir":  # 0.76: «Compartir historial y notas entre mis dispositivos»
                pcapc.AJUSTES.set_compartir_notas(body.get("on") is True)
                sincro.SINCRO.avisar()
            elif step == "suavizar":  # 0.74: «Suavizar ratón entre PCs» (desde la próxima conexión)
                pcapc.AJUSTES.set_suavizar(body.get("on") is True)
            elif step == "borde":  # 0.79: cambiar de PC con el ratón en el borde
                pcapc.AJUSTES.set_borde(body.get("on") is True)
            elif step == "avisos":  # 0.85: notificación al cambiar de PC (apagada de serie)
                pcapc.AJUSTES.set_avisos_salto(body.get("on") is True)
            elif step == "mapa":  # 0.79: colocar un PC a un lado en el esquema
                pcapc.AJUSTES.colocar(str(body.get("id", ""))[:40], str(body.get("lado", ""))[:12])
            elif step == "fluidez":  # 0.74: «Probar fluidez» (el resultado sale en /api/pcapc)
                pcapc.PRUEBA.empezar()
            elif step == "arreglar":  # 0.71: Linux: permisos en un paso (pkexec)
                if not sys.platform.startswith("linux"):
                    raise control.ControlError("Solo en Linux")
                import linux_kvm

                data = self._pcapc_estado()
                # 0.78: el grupo «input» (leer el teclado) solo si el Panel lo pide tras el aviso
                data["arreglo"] = linux_kvm.arreglar(emisor=body.get("emisor") is True)
                return data
            elif step == "diagnostico":
                if sys.platform.startswith("linux"):
                    pcapc.diagnostico_linux(forzar=True)
            else:
                raise control.ControlError("no está")
        except pcapc.ErrorPC as exc:
            raise control.ControlError(str(exc)) from exc
        return self._pcapc_estado()

    def do_POST(self) -> None:  # noqa: N802
        note_visit(self.client_address[0])
        path = self.path.split("?", 1)[0]
        if path == "/api/login":
            self._login()
            return
        if path in ("/api/pair/hello", "/api/pair/claim", "/api/pair/wait"):
            self._pair(path.rsplit("/", 1)[-1])
            return
        if path == "/api/recordar":
            self._local_only(lambda body: set_remember(bool(body.get("on"))))
            return
        if path == "/api/red":
            # 0.77: IP del QR elegida en el Panel ("" = automática). Solo desde este PC.
            self._local_only(lambda body: elegir_ip(str(body.get("ip", ""))))
            return
        if path == "/api/sigues":
            # 0.59: el Panel (local) y el móvil (sellado) pueden encenderlo o apagarlo.
            self._guard(lambda body: sigues.SIGUES.set_on(body.get("on"), bool(body.get("reset")) and not self.remote))
            return
        if path == "/api/anuncios":
            # 0.63: saltar anuncios de YouTube. Igual que /api/sigues.
            self._guard(lambda body: anuncios.ANUNCIOS.set_on(body.get("on"), bool(body.get("reset")) and not self.remote))
            return
        if path == "/api/avisar":
            # 0.91: avisar a SponsorBlock de un salto, horas después. Solo desde este PC.
            def _avisar(body: dict) -> dict:
                if self.remote:
                    raise control.ControlError("Eso solo se cambia en el Panel de este PC")
                return avisar.set_on(body.get("on"))
            self._guard(_avisar)
            return
        if path == "/api/reportar":
            # 0.81: reportar o votar un tramo en SponsorBlock (hace falta confirmar).
            def _reportar(body: dict) -> dict:
                try:
                    return reportar.hacer(body)
                except ValueError as exc:
                    raise control.ControlError(str(exc)) from exc
            self._guard(_reportar)
            return
        if path == "/api/milkilla":
            # Pastilla de Milkilla VJ: {} consulta qué se ve; {"que": ...} vota o reporta. Se queda en este PC.
            def _milkilla(body: dict) -> dict:
                try:
                    return milkilla.hacer(body)
                except ValueError as exc:
                    raise control.ControlError(str(exc)) from exc
            self._guard(_milkilla)
            return
        if path == "/api/patrocinios":
            # 0.64: saltar los patrocinios dentro del vídeo (SponsorBlock). Igual que /api/anuncios.
            # 0.73: {"categorias": [...] o {cat: bool}} elige qué se salta (Panel y móvil).
            def _patro(body: dict) -> dict:
                if "categorias" in body:
                    patrocinios.PATROCINIOS.set_categorias(body["categorias"])
                return patrocinios.PATROCINIOS.set_on(body.get("on"), bool(body.get("reset")) and not self.remote)

            self._guard(_patro)
            return
        if path == "/api/despierto":
            # 0.63: mantener el PC despierto mientras se usa desde el móvil (despierto.py).
            self._guard(lambda body: despierto.DESPIERTO.set_on(body.get("on")))
            return
        if path == "/api/llamada":
            # 0.80: el Panel enciende o apaga el silencio; el móvil avisa de una llamada.
            def _llamada(body: dict) -> dict:
                if body.get("desde") == "movil":
                    return llamada.SILENCIO.aviso_movil(self._who(), body.get("on"))
                if "on" in body:
                    return llamada.SILENCIO.set_on(body.get("on"))
                return llamada.SILENCIO.status()
            self._guard(_llamada)
            return
        if path.startswith("/api/pcapc/"):
            self._local_only(lambda body: self._pcapc(path.rsplit("/", 1)[-1], body))  # 0.70: solo el Panel de este PC
            return
        if path == "/api/historial/borrar":
            # 0.66: {id} una entrada, {all} la lista, {acumulado} lo ahorrado de siempre. Solo el Panel.
            import historial

            def borrar(body: dict) -> dict:
                h = historial.HISTORIAL
                if body.get("acumulado") is True:
                    return h.borrar_acumulado()
                if body.get("all") is True:
                    return h.borrar()
                if body.get("id") is None or isinstance(body.get("id"), bool):  # sin id (o true/false) nunca se borra por error
                    raise control.ControlError("Falta qué entrada borrar")
                try:
                    return h.borrar(body.get("id"))
                except ValueError:
                    raise control.ControlError("Falta qué entrada borrar") from None

            self._local_only(borrar)
            return
        if path == "/api/olvidar":
            self._local_only(lambda _body: forget_all())
            return
        if path == "/api/clipboard/borrar":
            # 0.63: el móvil (sellado) también puede borrar una nota o todas.
            self._guard(lambda body: control.clear_clipboard() if body.get("all") is True
                        else control.delete_clipboard(str(body.get("id", ""))))
            return
        if path == "/api/clipboard":
            self._push_clip()
            return
        if path == "/api/files":
            self._upload()
            return
        if path == "/api/up/start":
            self._guard(lambda body: UPLOADS.start(str(body.get("name", "")), body.get("size"), str(body.get("key", ""))[:200], self._who(), str(body.get("dir", ""))[:600]))
            return
        match = UP_PATH.fullmatch(path)
        if match:
            up_id, step = match.groups()
            if step == "done":
                self._guard(lambda body: _archivo_nuevo(UPLOADS.finish(up_id, str(body.get("sha256", ""))), del_movil=self.remote))
            elif step == "cancel":
                self._guard(lambda _body: UPLOADS.cancel(up_id))
            else:
                self._up_chunk(up_id, int(step))
            return
        if path == "/api/photos/check":
            self._photo_check()
            return
        if path == "/api/photos":
            self._upload_photo()
            return
        if path == "/api/photos/open":
            self._photo_open()
            return
        if path == "/api/photos/carpeta":
            # 0.61: cambiar la carpeta de archivos recibidos (solo Panel del PC).
            self._local_only(lambda _body: control.choose_photos_dir())
            return
        if path == "/api/bye":
            who = parse_qs(urlsplit(self.path).query).get("i", [self._who()])[0]
            PAIRING.phone_gone(who)
            llamada.SILENCIO.aviso_desconexion(who)
            self._send(200, {"ok": True})
            return
        if path == "/api/dispositivos/renombrar":  # 0.71: nombre propio, solo desde este PC
            self._local_only(self._renombrar)
            return
        if path == sincro.RUTA:  # 0.76: notas y nombres comunes con otro PC
            self._pc_sync()
            return
        if path == entrepcs.RUTA:  # 0.110: archivos entre PCs
            self._pc_archivo()
            return
        if path == "/api/archivos-pc":  # 0.110: el Panel manda un archivo a otro PC (solo este PC)
            self._local_only(_archivos_pc)
            return
        if path == "/api/nombre":  # 0.76: renombrar (Panel o móvil), nombre común
            if self._loopback() and self.headers.get(protocol.H_S) is None:
                self._local_only(self._nombre)
            else:
                self._guard(self._nombre)
            return
        if path == "/api/dispositivos/decidir":
            self._local_only(lambda body: {"ok": APPROVALS.decide(str(body.get("id", "")), bool(body.get("ok")))})
            return
        if path == "/api/dispositivos/expulsar":
            self._guard(self._kick)
            return
        if path == "/api/ausente":
            # 0.69: el móvil se va a otro PC de su lista: este PC lo enseña en naranja, no en rojo.
            self._guard(lambda _body: self._ausente())
            return
        if path == "/api/about/check":
            self._guard(lambda _body: sobre.check_update(VERSION))
            return
        action = path.removeprefix("/api/")
        if action not in ACTIONS:
            self._send(404, {"error": "no está"})
            return
        self._guard(ACTIONS[action])

    def _file(self, path: Path, content_type: str) -> None:
        """Estáticos con ETag: el móvil revalida (304, sin cuerpo) y nunca se queda con
        una versión vieja tras actualizar, porque la etiqueta cambia con el contenido."""
        try:
            data, tag = _static(path)
        except OSError:
            self._send(404, {"error": "falta el archivo"})
            return
        if self.headers.get("If-None-Match") == tag:
            self.send_response(304)
            self.send_header("ETag", tag)
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("ETag", tag)
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    def _login(self) -> None:
        """0.54: el PIN ya no devuelve la clave. Se empareja con /api/pair/* (ver protocol.py)."""
        self._drain()
        self._send(410, {"error": "Actualiza la página: esta versión empareja de otra forma"}, seal=False)

    def _pair(self, step: str) -> None:
        """Saludo de emparejamiento. Sin firma (aún no hay clave) y sin sello LZ2: lo que
        importa va protegido con la clave del saludo. La clave larga solo sale aprobado."""
        self.remote = not self._loopback()
        try:
            body = self._read_json(need_seal=False)
        except control.ControlError as exc:
            self._send(400, {"error": str(exc)}, seal=False)
            return
        try:
            if step == "hello":
                who = str(body.get("id", ""))
                if not re.fullmatch(r"[0-9a-f]{8,40}", who):
                    raise protocol.ProtocolError("id no válido")
                mode = str(body.get("mode", ""))
                if pcapc.nombre_desde_ua(self.headers.get("User-Agent", "")) and not pcapc.AJUSTES.permitir:
                    # 0.70: otro PC de LaZoo pide entrar, pero aquí no se deja controlar por otro PC.
                    self._send(403, {"error": "Ese PC no deja que otro PC lo controle: en su Panel → Configuración, "
                                              "marca «Permitir que otro PC me controle».", "apagado": True}, seal=False)
                    return
                if PAIRING.locked():
                    self._send(429, {"error": "Demasiados intentos. Espera un momento."}, seal=False)
                    return
                conn_log(f"{who[:4]} saludo ({mode})")
                self._send(200, {**PAIRING.hello(who, mode, str(body.get("pub", ""))), "version": VERSION, "proto": PROTO}, seal=False)
                return
            sid = str(body.get("sid", ""))[:64]
            if step == "claim":
                result, row = PAIRING.claim(sid, str(body.get("proof", ""))[:128])
                if result == "espera":
                    self._send(429, {"error": "Demasiados intentos. Espera un momento."}, seal=False)
                    return
                if result != "ok" or row is None:
                    conn_log(f"prueba rechazada: {result}")
                    msg = "PIN incorrecto" if result == "mal" else "Empieza otra vez"
                    self._send(401, {"error": msg, "retry": result == "caducada"}, seal=False)
                    return
                KICKED.discard(row["who"])  # emparejar de nuevo (y aceptar en el PC) lo readmite
                state = APPROVALS.check(row["who"], self.headers.get("User-Agent", ""), self.client_address[0], row["fp"])
                APPROVALS.note_meta(row["who"], fp=row["fp"])
                conn_log(f"{row['who'][:4]} prueba buena ({row['mode']}) -> {state}")
                if self.remote:
                    maybe_open_mesa()
                self._send(200, {"state": {"ok": "aprobado"}.get(state, state), "proof": protocol.proof(row["hk"], "pc"),
                                 "fp": row["fp"], "where": approve_where()}, seal=False)
                return
            row = PAIRING.session(sid, str(body.get("proof", ""))[:128])
            if row is None:
                conn_log("espera: sesión caducada o desconocida")
                self._send(401, {"error": "La espera caducó: empareja otra vez", "retry": True}, seal=False)
                return
            state = APPROVALS.state(row["who"])
            if state == "aprobado":
                first = not row.get("done")
                box = PAIRING.deliver(sid)
                APPROVALS.note_meta(row["who"], fp=row["fp"])
                # 0.57: primero la respuesta al móvil; guardar en disco nunca puede impedirla.
                answer = {"state": "aprobado", "box": box}
                if pcapc.nombre_desde_ua(self.headers.get("User-Agent", "")):
                    answer["nombre"] = pcapc.nombre_de_este_pc()  # 0.70: para la lista del otro PC
                self._send(200, answer, seal=False)
                if first:
                    conn_log(f"{row['who'][:4]} aceptado: clave entregada")
                    persist_devices()
                return
            left = next((d["left"] for d in APPROVALS.listing() if d["id"] == row["who"]), 0)
            self._send(200, {"state": "pendiente" if state == "pendiente" else "rechazado", "left": left}, seal=False)
        except protocol.ProtocolError as exc:
            conn_log(f"emparejamiento ({step}): {exc}")
            self._send(400, {"error": str(exc)}, seal=False)
        except Exception as exc:  # 0.57: nunca cortar sin respuesta
            conn_log(f"emparejamiento ({step}): fallo del PC {type(exc).__name__}")
            self._send(500, {"error": f"Fallo del PC al emparejar ({step}). Copia el diagnóstico del Panel."}, seal=False)

    def _ausente(self) -> dict:
        if not self.remote or not self.peer:
            raise control.ControlError("Solo un móvil puede decir que se va a otro PC")
        PAIRING.phone_away(self.peer)
        conn_log(f"{self.peer[:4]} se va a otro PC")
        return {"ok": True}

    def _guard(self, fn) -> None:
        if not self._authed():
            self._unauth()
            return
        try:
            if self.command == "POST":
                body = self._read_json()
            else:
                body = {}
            result = fn(body)
        except (control.ControlError, puente.BridgeError) as exc:
            self._send(400, {"error": str(exc)})
            return
        except OSError:
            self._send(500, {"error": "El PC no pudo leer o escribir el disco"})
            return
        except (ValueError, TypeError, OverflowError):
            self._send(400, {"error": "Dato no válido"})
            return
        except Exception:
            self._send(500, {"error": "El PC no pudo hacer eso"})
            return
        if isinstance(result, dict):
            self._send(200, result)
        else:
            self._send(200, {"ok": True, "detail": result or ""})

    def _local_only(self, fn) -> None:
        """Solo desde la pantalla de este PC: un móvil no puede aprobarse a sí mismo."""
        if not self._loopback():
            self._drain()
            self._send(403, {"error": "Solo desde la pantalla del PC"})
            return
        self._guard(fn)

    def _kick(self, body: dict) -> dict:
        if body.get("all"):
            if body.get("olvidar") and not self.remote:
                return forget_all()
            count = kick_everyone()
            print(f"  Expulsados todos los dispositivos ({count}).", flush=True)
            return {"ok": True, "count": count}
        who = str(body.get("id", ""))
        done = kick_device(who)
        if done:
            print(f"  Dispositivo {who[:4]} expulsado.", flush=True)
        return {"ok": done}

    def _push_clip(self) -> None:
        if not self._authed():
            self._unauth()
            return
        try:
            body = self._read_json()
            text = str(body.get("text", ""))
            result = control.clipboard_history(text, auto=bool(body.get("auto")))
            if body.get("to_system") is True:
                result = dict(result, to_system=control.clipboard_to_system(text))
        except control.ControlError as exc:
            self._send(400, {"error": str(exc)})
            return
        self._send(200, result)

    def _upload(self) -> None:
        if not self._authed():
            self._unauth()
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        name = unquote(self.headers.get("X-Filename", "archivo"))
        if not self.remote and self.headers.get("X-Seal") != "1" and length > 8 * 1024 * 1024:
            # Desde la ventana del PC: sin sello y a disco a trozos, sin el tope de 80 MB.
            try:
                self._send(200, _archivo_nuevo(control.save_file_stream(name, self.rfile, length, puente.MAX_FILE)))
            except control.ControlError as exc:
                self.close_connection = True
                self._send(400, {"error": str(exc)})
            return
        if length <= 0 or length > 80 * 1024 * 1024 + 4096:
            self.close_connection = True
            self._send(400, {"error": "El archivo pasa de 80 MB o está vacío"})
            return
        data = self.rfile.read(length)
        if self.remote and not data.startswith(protocol.MAGIC):
            self._send(400, {"error": "hace falta cifrado"})
            return
        if data.startswith(protocol.MAGIC):
            try:
                data = PAIRING.open(data, self.peer)
            except protocol.ProtocolError as exc:
                self._send(400, {"error": str(exc)})
                return
        try:
            self._send(200, _archivo_nuevo(control.save_file(name, data)))
        except control.ControlError as exc:
            self._send(400, {"error": str(exc)})

    def _up_chunk(self, up_id: str, index: int) -> None:
        """Un trozo de una subida: sellado si viene del móvil, firmado como cualquier petición."""
        if not self._authed():
            self._unauth()
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length < 0 or length > puente.CHUNK + 64:
            self.close_connection = True
            self._send(413, {"error": "Trozo demasiado grande"})
            return
        data = b""
        left = length
        parts = []
        while left > 0:
            got = self.rfile.read(min(left, 1024 * 1024))
            if not got:
                break
            parts.append(got)
            left -= len(got)
        if left:
            self.close_connection = True
            self._send(400, {"error": "Se cortó el trozo"})
            return
        data = b"".join(parts)
        if data.startswith(protocol.MAGIC) and self.headers.get("X-Seal") == "1":
            try:
                data = PAIRING.open(data, self.peer)
            except protocol.ProtocolError:
                self._send(400, {"error": "Trozo dañado"})
                return
        elif self.remote:
            self._send(400, {"error": "hace falta cifrado"})
            return
        try:
            self._send(200, UPLOADS.write(up_id, index, data))
        except puente.BridgeError as exc:
            self._send(400, {"error": str(exc)})

    def _get_target(self, kind: str, item: str) -> tuple[Path, str, dict]:
        row, target = control.file_path(item)
        return target, row["name"], row

    def _get_chunk(self, kind: str, item: str, step: str) -> None:
        """PC -> móvil por trozos: `info` da tamaño, trozos y SHA-256; luego cada trozo sellado."""
        if not self._authed():
            self._unauth()
            return
        sealed = self.headers.get("X-Seal") == "1"
        if self.remote and not sealed:
            self._send(400, {"error": "hace falta cifrado"})
            return
        try:
            target, name, row = self._get_target(kind, item)
            small = bool(row) and not row.get("raw")
            if small:
                data = control.read_file(item)[1]
                size = len(data)
            else:
                size = target.stat().st_size
            if step == "info":
                digest = _sha_cached(target, size, data if small else None)
                total = max(1, (size + puente.CHUNK - 1) // puente.CHUNK)
                self._send(200, {"name": name, "size": size, "chunk": puente.CHUNK, "total": total, "sha256": digest})
                return
            index = int(step)
            if small:
                if not 0 <= index < max(1, (size + puente.CHUNK - 1) // puente.CHUNK):
                    raise puente.BridgeError("Trozo fuera de rango")
                piece = data[index * puente.CHUNK : (index + 1) * puente.CHUNK]
            else:
                piece = puente.read_chunk(target, index)
        except (control.ControlError, puente.BridgeError) as exc:
            self._send(404, {"error": str(exc)})
            return
        except OSError:
            self._send(404, {"error": "ese archivo ya no está"})
            return
        body = PAIRING.seal(piece, self.peer) if sealed else piece
        self._send(200, body=body, content_type="application/octet-stream")

    def _photo_check(self) -> None:
        if not self._authed():
            self._unauth()
            return
        try:
            body = self._read_json()
            self._send(200, control.photo_status(str(body.get("name", "")), int(body.get("size", 0))))
        except (control.ControlError, TypeError, ValueError) as exc:
            self._send(400, {"error": str(exc)})

    def _photo_open(self) -> None:
        if not self._authed():
            self._unauth()
            return
        try:
            self._send(200, control.open_photos_folder())
        except control.ControlError as exc:
            self._send(400, {"error": str(exc)})

    def _upload_photo(self) -> None:
        if not self._authed():
            self._unauth()
            return
        length = int(self.headers.get("Content-Length", "0") or 0)
        name = unquote(self.headers.get("X-Filename", "foto"))
        sealed = self.headers.get("X-Seal") == "1"
        if self.remote and not sealed:
            self.close_connection = True
            self._send(400, {"error": "hace falta cifrado"})
            return
        plain_size = int(self.headers.get("X-Plain-Size", "0") or 0) if sealed else length
        try:
            started = control.start_photo(name, plain_size)
        except control.ControlError as exc:
            self._send(400, {"error": str(exc)})
            return
        if started is None:
            if length:
                self.rfile.read(length)
            self._send(200, {"skipped": True})
            return
        part, final = started
        try:
            if sealed:
                PAIRING.open_to(self.rfile, length, part, self.peer)
            else:
                remaining = length
                with part.open("wb") as out:
                    while remaining > 0:
                        chunk = self.rfile.read(min(256 * 1024, remaining))
                        if not chunk:
                            break
                        out.write(chunk)
                        remaining -= len(chunk)
            self._send(200, _archivo_nuevo(control.finish_photo(part, final, plain_size), del_movil=self.remote))
        except (control.ControlError, protocol.ProtocolError) as exc:
            self._send(400, {"error": str(exc)})
        except OSError:
            part.unlink(missing_ok=True)
            self._send(400, {"error": "No se pudo guardar"})

    def _download(self, file_id: str) -> None:
        if not self._authed():
            self._unauth()
            return
        try:
            row, target = control.file_path(file_id)
            if row.get("raw"):
                if self.headers.get("X-Seal") == "1":
                    self._send(400, {"error": "Archivo grande: actualiza la página del móvil"})
                    return
                size = target.stat().st_size
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(size))
                self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(row['name'])}")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                with target.open("rb") as src:
                    shutil.copyfileobj(src, self.wfile, 1024 * 1024)
                return
            name, data = control.read_file(file_id)
        except control.ControlError as exc:
            self._send(404, {"error": str(exc)})
            return
        except OSError:
            self._send(404, {"error": "ese archivo ya no está"})
            return
        if self.headers.get("X-Seal") == "1":
            data = PAIRING.seal(data, self.peer)
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(name)}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_DELETE(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        # 0.61: quitar nota del portapapeles o foto recibida (solo Panel local).
        if path.startswith("/api/clipboard/"):
            self._local_only(lambda _body: control.delete_clipboard(path.rsplit("/", 1)[-1]))
            return
        if path.startswith("/api/photos/") and path not in ("/api/photos/open", "/api/photos/check", "/api/photos/carpeta"):
            name = unquote(path[len("/api/photos/"):])
            self._local_only(lambda _body: control.delete_photo(name))
            return
        if not path.startswith("/api/files/"):
            self._send(404, {"error": "no está"})
            return
        if not self._authed():
            self._unauth()
            return
        try:
            self._send(200, control.delete_file(path.rsplit("/", 1)[-1]))
        except control.ControlError as exc:  # 0.113: lo que llegó de otro PC se borra en el Panel
            self._send(400, {"error": str(exc)})


_STATIC_CACHE: dict[str, tuple[float, int, bytes, str]] = {}


def _static(path: Path) -> tuple[bytes, str]:
    stat = path.stat()
    hit = _STATIC_CACHE.get(str(path))
    if hit and hit[0] == stat.st_mtime and hit[1] == stat.st_size:
        return hit[2], hit[3]
    import hashlib

    data = path.read_bytes()
    tag = '"' + hashlib.sha256(data).hexdigest()[:20] + '"'
    _STATIC_CACHE[str(path)] = (stat.st_mtime, stat.st_size, data, tag)
    return data, tag


_SHA_CACHE: dict[tuple[str, int, float], str] = {}
_SHA_LOCK = threading.Lock()


def _sha_cached(path: Path, size: int, data: bytes | None = None) -> str:
    try:
        key = (str(path), size, path.stat().st_mtime)
    except OSError:
        key = (str(path), size, 0.0)
    with _SHA_LOCK:
        if key in _SHA_CACHE:
            return _SHA_CACHE[key]
    import hashlib

    digest = hashlib.sha256(data).hexdigest() if data is not None else puente.file_sha256(path)
    with _SHA_LOCK:
        if len(_SHA_CACHE) > 64:
            _SHA_CACHE.clear()
        _SHA_CACHE[key] = digest
    return digest


def maybe_open_mesa() -> None:
    global MESA_OPENED
    if MESA_OPENED:
        return
    MESA_OPENED = True
    open_local(f"http://127.0.0.1:{PORT}/mesa")


def _local_pc(host: str) -> bool:
    host = host.split("%", 1)[0]
    return host in {"127.0.0.1", "::1", "localhost"} or host.endswith("127.0.0.1")


def open_local(url: str) -> None:
    if sys.platform == "win32":
        try:
            os.startfile(url)  # sin cmd.exe: desde la bandeja no parpadea ninguna consola
        except OSError:
            subprocess.Popen(f'start "" "{url}"', shell=True, creationflags=sinventana.flags())
        return
    webbrowser.open(url)


def listen(host: str, port: int) -> tuple[ThreadingHTTPServer, int]:
    LazoServer.allow_reuse_address = True
    try:
        return LazoServer((host, port), Handler), port
    except OSError:
        print()
        print(f"  El puerto {port} ya está cogido.")
        print("  Cierra la otra ventana negra de Lazo y abre iniciar.bat otra vez.")
        print("  Mientras, uso otro puerto para que la página sí salga.")
        server = LazoServer((host, 0), Handler)
        return server, server.server_address[1]


def mouse_diag() -> dict:
    """0.48: lo que ve el PC del ratón del móvil (llegadas) y el estado del vigilante."""
    return {
        "llegada": protocol.ARRIVALS.snapshot(),
        "vigilante": control.VIGILANTE.status(),
        "suavizado": control.SMOOTHER.on,
        "continuo": control.CONTINUO.status(),
        "reloj_ms": time.perf_counter() * 1000,
    }


def start(argv: list[str] | None = None, console: bool = True):
    """Arranca el servidor en un hilo y devuelve (server, home). Lo usan main() y la bandeja."""
    global PORT
    parser = argparse.ArgumentParser(description="Mando Lazo para este PC")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--pin", default="")
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--max-gb", type=float, default=0, help="Tope por archivo del puente (8 por defecto)")
    parser.add_argument("--permitir-ip", action="append", default=[], metavar="CIDR",
                        help="Acepta también este rango (p. ej. una VPN 100.64.0.0/10). Repetible.")
    parser.add_argument("--sin-sigues", action="store_true",
                        help="No contesta el aviso «¿Sigues ahí?» de YouTube (igual que LAZO_SIN_SIGUES=1)")
    parser.add_argument("--sin-despierto", action="store_true",
                        help="Deja que Windows bloquee o suspenda el PC aunque se use desde el móvil (igual que LAZO_SIN_DESPIERTO=1)")
    parser.add_argument("--sin-llamada", action="store_true",
                        help="No pausa YouTube ni la música al recibir una llamada (igual que LAZO_SIN_LLAMADA=1)")
    parser.add_argument("--sin-anuncios", action="store_true",
                        help="No salta los anuncios de YouTube (igual que LAZO_SIN_ANUNCIOS=1)")
    parser.add_argument("--sin-patrocinios", action="store_true",
                        help="No salta los patrocinios dentro de los vídeos de YouTube ni pregunta a SponsorBlock (igual que LAZO_SIN_PATROCINIOS=1)")
    parser.add_argument("--con-patrocinios", action="store_true",
                        help="Enciende para esta sesión el salto de patrocinios, que viene apagado de serie (igual que LAZO_CON_PATROCINIOS=1)")
    parser.add_argument("--sin-vigilante", action="store_true",
                        help="No pone el vigilante del ratón del PC (igual que LAZO_SIN_VIGILANTE=1)")
    parser.add_argument("--sin-portapapeles", action="store_true",
                        help="No vigila el portapapeles del PC (igual que LAZO_SIN_PORTAPAPELES=1)")
    parser.add_argument("--auto-aprobar", action="store_true", help=argparse.SUPPRESS)  # solo pruebas
    args = parser.parse_args(argv)
    extra = list(args.permitir_ip) + [part for part in os.environ.get("LAZO_ALLOW", "").replace(";", ",").split(",") if part.strip()]
    for cidr in extra:
        try:
            net = aprobacion.add_allowed(cidr)
        except ValueError:
            print(f"  Rango no válido, lo ignoro: {cidr}")
            continue
        print(f"  Aviso: amplías el acceso a {net}. Cualquiera en ese rango puede intentar el PIN.")
    if args.sin_vigilante:
        control.VIGILANTE.enabled = False
    if args.sin_sigues:
        sigues.SIGUES.disabled = True
    if args.sin_anuncios:
        anuncios.ANUNCIOS.disabled = True
    if args.sin_patrocinios:
        patrocinios.PATROCINIOS.disabled = True
    elif args.con_patrocinios:
        patrocinios.PATROCINIOS.on = True  # 0.65: solo esta sesión (viene apagado de serie)
    if args.sin_despierto:
        despierto.DESPIERTO.disabled = True
    if args.sin_llamada:
        llamada.SILENCIO.disabled = True
    if args.sin_portapapeles:
        control.CLIP_WATCH.enabled = False
    APPROVALS.auto = args.auto_aprobar or os.environ.get("LAZO_AUTOAPPROVE") == "1"
    if APPROVALS.auto:
        print("  Aviso: modo de pruebas, los dispositivos nuevos entran sin aprobación.")
    else:
        if console and sys.stdin is not None and sys.stdin.isatty():
            APPROVALS.on_new.append(aprobacion.ConsolePrompt(APPROVALS))
        if sys.platform == "win32":
            APPROVALS.on_new.append(aprobacion.windows_dialog(APPROVALS))
    if args.max_gb > 0:
        puente.set_max_gb(args.max_gb)
    try:
        UPLOADS.cleanup(force=True)
    except OSError:
        pass
    PAIRING.pin = protocol.Pairing(args.pin).pin
    pcapc.AJUSTES.cargar()  # 0.70: «Permitir que otro PC me controle» y la tecla rápida
    aprobacion.APODOS.es_pc = lambda who: any(d["id"] == who and d.get("es_pc") for d in APPROVALS.listing())
    fluidez.no_frenar_proceso()  # 0.74: Windows 11 no mete a LaZoo en «modo eficiencia» (ratón a tirones)
    remembered = load_remembered()
    if "unittest" not in sys.modules and "pytest" not in sys.modules:
        try:
            control.use_private_history()  # 0.63: notas cifradas en la carpeta privada de LaZoo
        except Exception:
            pass
    if _log_decision not in APPROVALS.on_decide:
        APPROVALS.on_decide.append(_log_decision)
    if persist_devices not in APPROVALS.on_change:
        APPROVALS.on_change.append(persist_devices)
    PORT = args.port
    try:
        server, PORT = listen(args.host, args.port)
    except OSError as exc:
        print()
        print("  No pude abrir la página en este PC.")
        print(f"  {exc}")
        print("  Cierra las ventanas negras de Lazo y vuelve a abrir iniciar.bat.")
        return None, ""
    PORT = server.server_address[1] or PORT
    home = f"http://127.0.0.1:{PORT}/mesa"
    print()
    print(f"  LaZoo {VERSION}")
    if os.environ.get("LAZO_SIN_PIN") == "1":  # 0.112: en Linux, al arrancar con la sesión, esto va a un registro
        print("  PIN: míralo en el Panel de LaZoo (no se escribe en el registro).")
    else:
        print(f"  PIN: {PAIRING.pin}")
    print("  En este PC abre, con http y no con https:")
    print(f"    {home}")
    print("  Misma Wi-Fi de casa. No hace falta VPN.")
    for label, ip in lan_targets():
        print(f"  {label}: {plain_url(ip)}")
    if vpn_activa():
        print(f"  {redes.AVISO_VPN}")
    print("  Al entrar el móvil se abre el puente Wi-Fi. No pasa por internet.")
    print("  No abras este puerto en el router. Solo acepta conexiones de tu red local.")
    print("  Cada móvil nuevo hay que aceptarlo en este PC la primera vez.")
    if remembered:
        print(f"  Recordar dispositivos: {remembered} móvil(es) aprobados se reconectan solos.")
    print()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        control.set_cursor_mode("normal")
    except Exception:
        pass
    try:
        control.watch_physical_mouse()
    except Exception:
        pass
    try:
        control.apply_saved_photos_dir()
    except Exception:
        pass
    try:
        control.watch_clipboard()
    except Exception:
        pass
    try:
        sincro.PUERTO = PORT  # 0.76: va en «yo» al sincronizar con otro PC
        sincro.instalar()  # 0.76: notas y nombres comunes con los PCs de «Controlar otro PC»
    except Exception:
        pass
    try:
        import linux_yt  # 0.67: en Linux, lo de YouTube por accesibilidad (AT-SPI), si está

        if linux_yt.instalar():
            print(f"  Linux: YouTube por accesibilidad activado (LaZoo {VERSION}; python3 linux_yt.py --diagnostico).", flush=True)
    except Exception:
        pass
    try:
        sigues.watch()
    except Exception:
        pass
    try:
        anuncios.watch()
    except Exception:
        pass
    try:
        patrocinios.watch()
    except Exception:
        pass
    try:
        avisar.vigilar()
    except Exception:
        pass
    try:
        despierto.watch()
    except Exception:
        pass
    try:
        llamada.watch()
    except Exception:
        pass
    try:
        pcapc.CONTROL.armar()  # 0.70: la tecla rápida, solo si hay algún PC en la lista (Windows)
        try:
            import borde

            borde.instalar(pcapc.CONTROL)
        except Exception:
            pass
    except Exception:
        pass
    if not args.no_browser:
        threading.Timer(0.4, lambda: open_local(home)).start()
    return server, home


def main() -> None:
    server, _home = start()
    if server is None:
        return
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nLazo cerrado.")
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
