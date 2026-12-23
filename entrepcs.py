"""LaZoo 0.110: pasar archivos entre tus PCs emparejados, desde la caja «Archivos» del Panel.

Quién habla con quién (igual que sincro.py)
    Solo PCs emparejados con «Controlar otro PC». Todo va por `POST /api/pc/archivo`, firmado
    (X-Lazo-*) y sellado (LZ2) con la clave de ese dispositivo, solo por la red local.

    - Si ESTE PC tiene la clave del otro (lo añadió él): se lo manda directamente, a trozos.
    - Si no (solo el otro añadió a este): el archivo espera aquí y el otro lo recoge solo en su
      siguiente sincronización (cada 5 s), con la misma ruta.

0.113: «compartir». Lo que entra en la caja «Archivos» de un PC (lo que se suelta en su Panel y lo
que le manda un móvil) va solo a sus otros PCs, por el camino que funcione: si el otro nos está
visitando (sincroniza con este cada 5 s), lo recoge él; si no, se le empuja; y si empujar falla
(su dirección cambió, ya no nos acepta), espera a que lo recoja. Lo que llegó de otro PC no se
reenvía (cada PC comparte lo suyo). Borrar es cosa de cada PC: lo borrado no vuelve.

El que recibe lo guarda en su carpeta de recibidos con `puente.Uploads`: a trozos en disco, con
el tope por archivo y el margen de disco del puente, nombre saneado y SHA-256 comprobado al
final. Un envío cortado se retoma donde iba. Nada se abre ni se ejecuta. Se puede apagar con
«Recibir archivos de mis otros PC». Nada sale a internet.

Mensaje (antes de sellar): 4 bytes con el largo de la cabecera, la cabecera en JSON y, detrás,
los bytes del trozo si los hay. La respuesta tiene la misma forma.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import struct
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

import puente

RUTA = "/api/pc/archivo"
MAX_CUERPO = puente.CHUNK + 16384  # un trozo sellado y su cabecera
MAX_ENVIOS = 30                    # los que recuerda el Panel
MAX_RECIBIDOS = 200
ARCHIVO_RECIBIDOS = "recibidos-de-pc.json"
ARCHIVO_COMPARTIDOS = "archivos-compartidos.json"  # 0.113: qué tiene ya cada PC y qué mandó un móvil
RECIENTE = 20.0        # s desde la última visita de un PC: su camino («recoge») se da por bueno
REINTENTO = 60.0       # s antes de volver a intentar solo un envío que falló
MAX_AUTO = 2           # envíos automáticos a la vez con cada PC
MAX_COMPARTIDOS = 600  # huellas que se recuerdan por PC
MAX_DEL_MOVIL = 200
ANTIGUO = "El otro PC tiene un LaZoo anterior a la 0.110: actualízalo para pasarle archivos."


class ErrorArchivo(Exception):
    """Error con mensaje en español; `code` es el HTTP con el que se contesta al otro PC."""

    def __init__(self, texto: str, code: int = 400) -> None:
        super().__init__(texto)
        self.code = code


def empaquetar(cab: dict, datos: bytes = b"") -> bytes:
    j = json.dumps(cab, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return struct.pack(">I", len(j)) + j + datos


def desempaquetar(crudo: bytes) -> tuple[dict, bytes]:
    if len(crudo) < 4:
        raise ValueError("mensaje corto")
    n = struct.unpack(">I", crudo[:4])[0]
    if n > 8192 or len(crudo) < 4 + n:
        raise ValueError("cabecera rara")
    cab = json.loads(crudo[4:4 + n].decode("utf-8"))
    if not isinstance(cab, dict):
        raise ValueError("cabecera rara")
    return cab, crudo[4 + n:]


def pedir(fila: dict, kd: bytes, cab: dict, datos: bytes = b"", timeout: float = 30.0) -> tuple[int, dict, bytes]:
    """Una petición a otro PC. Devuelve (código, cabecera, bytes)."""
    import pcapc

    code, crudo = pcapc.peticion_bytes(fila, RUTA, empaquetar(cab, datos), kd, timeout=timeout, max_resp=MAX_CUERPO)
    try:
        return code, *desempaquetar(crudo)
    except (ValueError, UnicodeError):
        try:  # un error en claro (401/403/404) o un LaZoo anterior
            j = json.loads(crudo.decode("utf-8") or "{}")
        except (ValueError, UnicodeError):
            j = {}
        return code, j if isinstance(j, dict) else {}, b""


class Fuente:
    """Un archivo de este PC, leído a trozos. `ref` es el id de la mesa (lo soltado en el Panel) o,
    0.113, «m:nombre»: uno que mandó un móvil a la carpeta de recibidos."""

    def __init__(self, ref: str) -> None:
        import control

        self.ref = str(ref)
        self._datos: bytes | None = None
        self._sha = ""
        if self.ref.startswith("m:"):
            carpeta = Path(control.received_dir()).resolve()
            ruta = (carpeta / self.ref[2:]).resolve()
            if ruta.parent != carpeta or not ruta.is_file():
                raise ErrorArchivo("ese archivo ya no está")
            st = ruta.stat()
            self.nombre, self.size, self._ruta = ruta.name, int(st.st_size), ruta
            self.huella = f"m:{ruta.name}:{st.st_size}:{int(st.st_mtime)}"
        else:
            fila, ruta = control.file_path(self.ref)
            self.nombre, self.size = str(fila["name"]), int(fila["size"])
            self._ruta = ruta if fila.get("raw") else None
            self.huella = f"{self.ref}:{self.size}:{int(fila.get('at') or 0)}"
        self.total = max(1, (self.size + puente.CHUNK - 1) // puente.CHUNK)

    def _abierto(self) -> bytes:
        # Los pequeños están cifrados en disco (hasta 80 MB): se abren en memoria solo al mandarlos.
        if self._datos is None:
            import control

            self._datos = control.read_file(self.ref)[1]
        return self._datos

    def trozo(self, i: int) -> bytes:
        if not 0 <= i < self.total:
            raise ErrorArchivo("Trozo fuera de rango")
        if self._ruta is not None:
            return puente.read_chunk(self._ruta, i)
        return self._abierto()[i * puente.CHUNK:(i + 1) * puente.CHUNK]

    def sha256(self) -> str:
        if not self._sha:
            self._sha = puente.file_sha256(self._ruta) if self._ruta is not None else hashlib.sha256(self._abierto()).hexdigest()
        return self._sha

    def soltar(self) -> None:
        self._datos = None


class EntrePCs:
    def __init__(self, uploads: Callable[[], Any] | None = None, carpeta: Callable[[], Path] | None = None,
                 pedir_fn: Callable[..., tuple[int, dict, bytes]] = pedir) -> None:
        self._uploads = uploads   # lazo.py pone los suyos (también cuando corre como programa principal)
        self.aprobados: Callable[[], list[dict]] = lambda: []
        self._carpeta = carpeta
        self.pedir = pedir_fn
        self.lock = threading.RLock()
        self.envios: list[dict] = []          # lo que este PC manda (lo pinta el Panel)
        self._fuentes: dict[str, Fuente] = {}  # envío → archivo abierto
        self._mios: dict[str, set[str]] = {}   # PC que manda → subidas que empezó aquí
        self._recogiendo: set[str] = set()
        self._recibidos: dict[str, str] | None = None
        self._comp: dict[str, Any] | None = None  # 0.113: {"hechos": {pc: [huellas]}, "movil": [nombres]}

    # --- piezas de fuera -----------------------------------------------------------------
    def uploads(self) -> Any:
        if self._uploads is None:
            raise ErrorArchivo("LaZoo aún está arrancando", 503)
        return self._uploads()

    def _archivo_recibidos(self) -> Path:
        if self._carpeta is not None:
            return Path(self._carpeta()) / ARCHIVO_RECIBIDOS
        import recordar

        return recordar.data_dir() / ARCHIVO_RECIBIDOS

    @staticmethod
    def _recibe() -> bool:
        import pcapc

        return bool(getattr(pcapc.AJUSTES, "archivos", True))

    @staticmethod
    def _comparte() -> bool:
        import pcapc

        return bool(getattr(pcapc.AJUSTES, "compartir_archivos", True))

    # --- a quién se puede mandar ------------------------------------------------------------
    def destinos(self) -> list[dict]:
        """Tus otros PCs, uno por PC. `directo` = su id en «Controlar otro PC» (este PC tiene su
        clave y le empuja); `recoge` = su id como dispositivo aprobado aquí (él nos visita y se lo
        lleva). 0.113: un PC puede tener los dos caminos; antes solo se probaba el directo."""
        import pcapc

        import sincro

        def version(*ids: str) -> str | None:
            """La versión de LaZoo del otro PC: None = aún no ha sincronizado; "" = anterior a la 0.111."""
            return next((v for v in (sincro.VERSIONES.get(i) for i in ids if i) if v is not None), None)

        out: dict[str, dict] = {}
        for pc in pcapc.PCS.listar():
            clave = pc.get("clave") or "d:" + pc["id"]
            out[clave] = {"id": "d:" + pc["id"], "pc": clave, "nombre": pc.get("nombre") or pc["host"], "modo": "directo",
                          "directo": pc["id"], "recoge": "", "version": version(pc["id"])}
        try:
            filas = self.aprobados()
        except Exception:  # noqa: BLE001
            filas = []
        for d in filas:
            if not (d.get("es_pc") and d.get("state") == "aprobado" and not d.get("duplicado")):
                continue
            clave = d.get("clave") or "r:" + d["id"]
            if clave in out:
                out[clave]["recoge"] = d["id"]
                out[clave]["version"] = version(out[clave]["directo"], d["id"])
            else:
                out[clave] = {"id": "r:" + d["id"], "pc": clave, "modo": "recoge", "directo": "", "recoge": d["id"],
                              "nombre": d.get("apodo") or str(d.get("label") or d["id"][:4]).removeprefix("PC · "),
                              "version": version(d["id"])}
        return list(out.values())

    @staticmethod
    def _visita_reciente(who: str) -> bool:
        import sincro

        fila = sincro.ENTRANTES.get(who) if who else None
        return bool(fila) and time.time() - float(fila.get("visto") or 0) < RECIENTE

    def _camino(self, dest: dict) -> str:
        """Por dónde va: si ese PC nos está visitando ahora, que lo recoja (es el camino que se sabe
        que funciona); si no, directo si se puede."""
        if dest["recoge"] and (not dest["directo"] or self._visita_reciente(dest["recoge"])):
            return "recoge"
        return "directo"

    # --- mandar -----------------------------------------------------------------------------
    def enviar(self, file_id: str, destino: str, hilo: bool = True, auto: bool = False, camino: str = "") -> dict:
        dest = next((d for d in self.destinos() if destino in (d["id"], d["pc"], "d:" + d["directo"], "r:" + d["recoge"])), None)
        if dest is None:
            raise ErrorArchivo("Ese PC ya no está en la lista")
        try:
            fuente = Fuente(str(file_id))
        except ErrorArchivo:
            raise
        except Exception as exc:  # noqa: BLE001 (ControlError: ya no está)
            raise ErrorArchivo(str(exc) or "ese archivo ya no está") from exc
        if camino not in ("directo", "recoge") or not dest[camino]:
            camino = self._camino(dest)
        with self.lock:
            for e in self.envios:
                if e["archivo"] == fuente.ref and e["pc"] == dest["pc"] and e["estado"] in ("enviando", "esperando"):
                    return dict(e)
            for e in [e for e in self.envios if e["archivo"] == fuente.ref and e["pc"] == dest["pc"]]:
                self.envios.remove(e)  # el intento anterior con ese PC (error, hecho): lo sustituye este
                self._fuentes.pop(e["id"], None)
            envio = {"id": secrets.token_hex(8), "archivo": fuente.ref, "nombre": fuente.nombre, "size": fuente.size,
                     "a": ("d:" + dest["directo"]) if camino == "directo" else ("r:" + dest["recoge"]), "a_nombre": dest["nombre"],
                     "modo": camino, "pc": dest["pc"], "huella": fuente.huella, "auto": bool(auto),
                     "otra": ("r:" + dest["recoge"]) if camino == "directo" and dest["recoge"] else "",
                     "hecho": 0, "total": fuente.total, "estado": "enviando" if camino == "directo" else "esperando",
                     "mensaje": "", "at": int(time.time())}
            self.envios.insert(0, envio)
            self._fuentes[envio["id"]] = fuente
            for viejo in self.envios[MAX_ENVIOS:]:
                self._fuentes.pop(viejo["id"], None)
            del self.envios[MAX_ENVIOS:]
        if camino == "directo":
            if hilo:
                threading.Thread(target=self._empujar, args=(envio,), name="lazo-archivo-pc", daemon=True).start()
            else:
                self._empujar(envio)
        return dict(envio)

    def _fin(self, envio: dict, estado: str, mensaje: str = "") -> None:
        with self.lock:
            envio["estado"], envio["mensaje"] = estado, mensaje
            if estado != "esperando":
                fuente = self._fuentes.pop(envio["id"], None)
                if hasattr(fuente, "soltar"):
                    fuente.soltar()
            if estado == "error":
                envio["at"] = int(time.time())  # desde cuándo cuenta el reintento
        if estado == "hecho":
            self._marcar(envio.get("pc", ""), envio.get("huella", ""))

    def _esperar_a_que_recoja(self, envio: dict, por: str) -> bool:
        """0.113: no se pudo empujar; si ese PC también nos visita, que lo recoja él."""
        with self.lock:
            otra = envio.get("otra")
            if not otra or envio["estado"] != "enviando":
                return False
            envio.update(a=otra, otra="", modo="recoge", estado="esperando", hecho=0,
                         mensaje=f"No llego a él directamente ({por}): espera a que lo recoja.")
        return True

    def _empujar(self, envio: dict) -> None:
        import pcapc

        try:
            fuente = self._fuentes[envio["id"]]
            pid = envio["a"][2:]
            fila = pcapc.PCS.buscar(pid)
            if fila is None or fila["id"] != pid:
                raise ErrorArchivo("Ese PC ya no está en la lista")
            kd = pcapc.PCS.clave(pid)
            try:
                code, r, _ = self.pedir(fila, kd, {"que": "empieza", "nombre": fuente.nombre, "size": fuente.size, "huella": fuente.huella})
            except (pcapc.ErrorPC, OSError) as exc:  # no se llega: ¿cambió su dirección? ¿apagado?
                if self._esperar_a_que_recoja(envio, "no contesta en " + str(fila.get("host") or "su dirección")):
                    return
                raise ErrorArchivo(str(exc)) from exc
            if code == 404:
                raise ErrorArchivo(ANTIGUO)
            if code == 401 and self._esperar_a_que_recoja(envio, "ya no acepta a este PC"):
                return
            if code != 200:
                raise ErrorArchivo(pcapc.mensaje_error(code, r))
            if r.get("ya"):
                return self._fin(envio, "hecho", "Ya lo tenía")
            sube, tiene = str(r.get("id", "")), set(r.get("tiene") or [])
            for i in range(fuente.total):
                if envio["estado"] != "enviando":
                    return
                if i not in tiene:
                    code, r, _ = self.pedir(fila, kd, {"que": "trozo", "id": sube, "i": i}, fuente.trozo(i))
                    if code != 200:
                        raise ErrorArchivo(pcapc.mensaje_error(code, r))
                envio["hecho"] = i + 1
            code, r, _ = self.pedir(fila, kd, {"que": "fin", "id": sube, "sha256": fuente.sha256()}, timeout=120)
            if code != 200:
                raise ErrorArchivo(pcapc.mensaje_error(code, r))
            self._fin(envio, "hecho", f"Guardado allí como «{r.get('nombre') or fuente.nombre}»")
        except (ErrorArchivo, pcapc.ErrorPC) as exc:
            self._fin(envio, "error", str(exc))
        except Exception as exc:  # noqa: BLE001 (disco, red…: nunca tumba LaZoo)
            self._fin(envio, "error", f"No se pudo enviar ({exc.__class__.__name__})")

    def quitar(self, envio_id: str) -> dict:
        """Cancela un envío en marcha o lo quita de la lista."""
        with self.lock:
            for e in list(self.envios):
                if e["id"] == envio_id:
                    if e["estado"] in ("enviando", "esperando"):
                        e["estado"] = "cancelado"
                    self.envios.remove(e)
                    self._fuentes.pop(e["id"], None)
                    self._marcar(e.get("pc", ""), e.get("huella", ""))  # 0.113: lo cancelado no se manda solo otra vez
        return {"ok": True}

    # --- lo que pide el otro PC (lazo.py: ya firmado, aprobado y de un PC) -----------------
    def atender(self, who: str, nombre_pc: str, cab: dict, datos: bytes) -> tuple[dict, bytes]:
        que = cab.get("que")
        if que in ("dame", "recogido"):
            return self._servir(who, que, cab)
        if que not in ("empieza", "trozo", "fin"):
            raise ErrorArchivo("petición rara")
        if not self._recibe():
            raise ErrorArchivo("Ese PC tiene apagado «Recibir archivos de mis otros PC».", 403)
        up = self.uploads()
        try:
            if que == "empieza":
                r = up.start(str(cab.get("nombre", "")), cab.get("size"), str(cab.get("huella", ""))[:200], "pc:" + who)
                if r.get("skip"):
                    self._apuntar(str(r["name"]), nombre_pc)
                    return {"ya": True}, b""
                with self.lock:
                    self._mios.setdefault(who, set()).add(r["id"])
                return {"id": r["id"], "tiene": r["have"], "total": r["total"]}, b""
            sube = str(cab.get("id", ""))
            with self.lock:
                if sube not in self._mios.get(who, ()):
                    raise ErrorArchivo("Ese envío ya no está: vuelve a enviarlo", 404)
            if que == "trozo":
                try:
                    i = int(cab.get("i"))
                except (TypeError, ValueError):
                    raise ErrorArchivo("Trozo fuera de rango") from None
                return up.write(sube, i, datos), b""
            r = up.finish(sube, str(cab.get("sha256", "")))
            with self.lock:
                self._mios.get(who, set()).discard(sube)
            self._apuntar(str(r["name"]), nombre_pc)
            try:
                print(f"  [archivos] «{r['name']}» ({puente.human(int(r['size']))}) recibido de «{nombre_pc}».", flush=True)
            except Exception:  # noqa: BLE001
                pass
            return {"nombre": r["name"], "size": r["size"]}, b""
        except puente.BridgeError as exc:
            raise ErrorArchivo(str(exc)) from exc

    def _servir(self, who: str, que: str, cab: dict) -> tuple[dict, bytes]:
        with self.lock:
            envio = next((e for e in self.envios if e["id"] == cab.get("id") and e["a"] == "r:" + who), None)
            fuente = self._fuentes.get(envio["id"]) if envio else None
        if envio is None or fuente is None or envio["estado"] not in ("esperando", "enviando"):
            raise ErrorArchivo("Ese archivo ya no está esperando", 404)
        if que == "recogido":
            ok = cab.get("ok") is True
            self._fin(envio, "hecho" if ok else "error", "Recogido" if ok else str(cab.get("mensaje") or "El otro PC no pudo guardarlo")[:200])
            return {"ok": True}, b""
        try:
            i = int(cab.get("i"))
        except (TypeError, ValueError):
            raise ErrorArchivo("Trozo fuera de rango") from None
        datos = fuente.trozo(i)
        with self.lock:
            envio["estado"], envio["hecho"] = "enviando", max(envio["hecho"], i + 1)
        cabecera = {"i": i}
        if i == fuente.total - 1:
            cabecera["sha256"] = fuente.sha256()
        return cabecera, datos

    def pendientes_para(self, who: str) -> list[dict]:
        """Lo que espera a que ese PC lo recoja (va en la respuesta de la sincronización)."""
        with self.lock:
            return [{"id": e["id"], "nombre": e["nombre"], "size": e["size"], "total": e["total"]}
                    for e in self.envios if e["a"] == "r:" + who and e["estado"] in ("esperando", "enviando")][:10]

    # --- recoger lo que el otro PC nos tiene preparado (desde sincro.py) -------------------
    def recoger(self, fila: dict, kd: bytes, lista: Any, nombre_pc: str = "", hilo: bool = True) -> int:
        if not isinstance(lista, list) or not self._recibe():
            return 0
        nuevos = []
        with self.lock:
            for a in lista[:10]:
                ident = str(a.get("id", "")) if isinstance(a, dict) else ""
                if ident and ident not in self._recogiendo:
                    self._recogiendo.add(ident)
                    nuevos.append(a)
        if not nuevos:
            return 0

        def correr() -> None:
            for a in nuevos:
                try:
                    self._recoger_uno(fila, kd, a, nombre_pc or str(fila.get("nombre") or fila.get("host") or "otro PC"))
                finally:
                    with self.lock:
                        self._recogiendo.discard(str(a.get("id", "")))

        if hilo:
            threading.Thread(target=correr, name="lazo-archivo-pc", daemon=True).start()
        else:
            correr()
        return len(nuevos)

    def _recoger_uno(self, fila: dict, kd: bytes, a: dict, nombre_pc: str) -> None:
        ident = str(a.get("id", ""))
        up = self.uploads()
        try:
            r = up.start(str(a.get("nombre", "")), a.get("size"), "recoge:" + ident, "pc:" + str(fila["id"]))
            if r.get("skip"):
                self._apuntar(str(r["name"]), nombre_pc)
                self.pedir(fila, kd, {"que": "recogido", "id": ident, "ok": True})
                return
            sha = ""
            for i in range(int(r["total"])):
                code, cab, datos = self.pedir(fila, kd, {"que": "dame", "id": ident, "i": i})
                if code != 200:
                    return  # ya no espera (cancelado) o se cortó: la próxima sincronización lo retoma
                sha = str(cab.get("sha256") or sha)
                if i not in r["have"]:
                    up.write(r["id"], i, datos)
            hecho = up.finish(r["id"], sha)
            self._apuntar(str(hecho["name"]), nombre_pc)
            self.pedir(fila, kd, {"que": "recogido", "id": ident, "ok": True})
            try:
                print(f"  [archivos] «{hecho['name']}» recogido de «{nombre_pc}».", flush=True)
            except Exception:  # noqa: BLE001
                pass
        except puente.BridgeError as exc:  # no cabe, pasa del tope, llegó dañado…: que lo sepa el que manda
            try:
                self.pedir(fila, kd, {"que": "recogido", "id": ident, "ok": False, "mensaje": str(exc)})
            except Exception:  # noqa: BLE001
                pass
        except Exception:  # noqa: BLE001 (red: se reintenta solo)
            pass

    # --- de quién vino cada archivo recibido (solo para la etiqueta del Panel) -----------
    def recibidos(self) -> dict[str, str]:
        with self.lock:
            if self._recibidos is None:
                try:
                    data = json.loads(self._archivo_recibidos().read_text(encoding="utf-8"))
                    self._recibidos = {str(k): str(v)[:40] for k, v in data.items()} if isinstance(data, dict) else {}
                except (OSError, ValueError):
                    self._recibidos = {}
            return dict(self._recibidos)

    def _apuntar(self, nombre: str, de: str) -> None:
        if "unittest" in sys.modules and self._carpeta is None:
            return
        with self.lock:
            actual = self.recibidos()
            actual.pop(nombre, None)
            actual[nombre] = str(de)[:40]
            for viejo in list(actual)[:-MAX_RECIBIDOS]:
                del actual[viejo]
            self._recibidos = actual
            try:
                f = self._archivo_recibidos()
                f.parent.mkdir(parents=True, exist_ok=True)
                tmp = f.with_name(f.name + ".tmp")
                tmp.write_text(json.dumps(actual, ensure_ascii=False), encoding="utf-8")
                tmp.replace(f)
            except OSError:
                pass

    # --- 0.113: compartir solo -------------------------------------------------------------------
    def _estado_comp(self) -> dict[str, Any]:
        with self.lock:
            if self._comp is None:
                hechos: dict[str, list[str]] = {}
                movil: list[str] = []
                try:
                    f = self._archivo_recibidos().with_name(ARCHIVO_COMPARTIDOS)
                    data = json.loads(f.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        h = data.get("hechos")
                        hechos = {str(k)[:80]: [str(x)[:300] for x in v][-MAX_COMPARTIDOS:] for k, v in h.items() if isinstance(v, list)} if isinstance(h, dict) else {}
                        movil = [str(x)[:255] for x in data.get("movil", []) if isinstance(x, str)][-MAX_DEL_MOVIL:]
                except (OSError, ValueError):
                    pass
                self._comp = {"hechos": hechos, "movil": movil}
            return self._comp

    def _guardar_comp(self) -> None:
        if "unittest" in sys.modules and self._carpeta is None:
            return
        try:
            f = self._archivo_recibidos().with_name(ARCHIVO_COMPARTIDOS)
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_name(f.name + ".tmp")
            tmp.write_text(json.dumps(self._comp, ensure_ascii=False), encoding="utf-8")
            tmp.replace(f)
        except OSError:
            pass

    def _marcar(self, pc: str, huella: str) -> None:
        """Ese PC ya tiene (o ya no quiere) ese archivo: no se le vuelve a mandar solo."""
        if not pc or not huella:
            return
        with self.lock:
            lista = self._estado_comp()["hechos"].setdefault(pc, [])
            if huella not in lista:
                lista.append(huella)
                del lista[:-MAX_COMPARTIDOS]
                self._guardar_comp()

    def nuevo_del_movil(self, nombre: str) -> None:
        """Un móvil acaba de dejar ese archivo en la carpeta de recibidos (lo dice lazo.py). Solo lo
        apuntado aquí se comparte: nunca el resto de lo que haya en esa carpeta."""
        nombre = str(nombre or "")
        if not nombre or "/" in nombre or "\\" in nombre:  # lo subido dentro de una carpeta no se comparte solo
            return
        with self.lock:
            lista = self._estado_comp()["movil"]
            if nombre in lista:
                lista.remove(nombre)
            lista.append(nombre)
            del lista[:-MAX_DEL_MOVIL]
            self._guardar_comp()

    def locales(self) -> list[dict]:
        """Lo que este PC pone en común: lo soltado en su Panel y lo que le mandó un móvil. Lo que
        llegó de otro PC no (lo comparte quien lo tiene de origen)."""
        import control

        out: list[dict] = []
        try:
            for f in control.list_files().get("files", []):
                out.append({"ref": str(f["id"]), "nombre": str(f["name"]), "size": int(f["size"]),
                            "huella": f"{f['id']}:{int(f['size'])}:{int(f.get('at') or 0)}"})
        except Exception:  # noqa: BLE001
            pass
        try:
            carpeta = Path(control.received_dir())
            de_pc = self.recibidos()
            with self.lock:
                nombres = list(self._estado_comp()["movil"])
            for nombre in reversed(nombres):
                if nombre in de_pc:
                    continue
                try:
                    st = (carpeta / nombre).stat()
                except OSError:
                    continue
                out.append({"ref": "m:" + nombre, "nombre": nombre, "size": int(st.st_size),
                            "huella": f"m:{nombre}:{st.st_size}:{int(st.st_mtime)}"})
        except Exception:  # noqa: BLE001
            pass
        return out

    def repartir(self, directo: str = "", recoge: str = "", hilo: bool = True) -> int:
        """Manda solo lo que a ese PC le falta. Se llama cuando se sabe que está: tras sincronizar
        con él (`directo`: su id en «Controlar otro PC») o cuando nos visita (`recoge`: su id de
        dispositivo). Como mucho MAX_AUTO a la vez; el resto, en las vueltas siguientes."""
        if not self._comparte() or not (directo or recoge):
            return 0
        dest = next((d for d in self.destinos() if (directo and d["directo"] == directo) or (recoge and d["recoge"] == recoge)), None)
        if dest is None:
            return 0
        ahora = time.time()
        with self.lock:
            ya = set(self._estado_comp()["hechos"].get(dest["pc"], ()))
            suyos = [e for e in self.envios if e.get("pc") == dest["pc"]]
        cupo = MAX_AUTO - sum(1 for e in suyos if e["estado"] in ("enviando", "esperando"))
        mandados = 0
        for f in self.locales():
            if cupo <= 0:
                break
            if f["huella"] in ya:
                continue
            previo = next((e for e in suyos if e["archivo"] == f["ref"]), None)
            if previo is not None and previo["estado"] in ("enviando", "esperando"):
                continue
            if previo is not None and previo["estado"] == "error" and ahora - float(previo.get("at") or 0) < REINTENTO:
                continue
            if previo is not None and previo["estado"] == "hecho" and previo.get("huella") == f["huella"]:
                continue
            try:
                self.enviar(f["ref"], dest["id"], hilo=hilo, auto=True, camino="recoge" if recoge else "")
            except ErrorArchivo:
                continue
            cupo -= 1
            mandados += 1
        return mandados

    def para_movil(self) -> list[dict]:
        """Lo que llegó de otro PC y sigue en la carpeta de recibidos, con forma de fila de la mesa
        para que el móvil también pueda bajarlo desde este PC (lazo.py lo añade a su lista)."""
        import control

        out: list[dict] = []
        try:
            carpeta = Path(control.received_dir()).resolve()
        except OSError:
            return out
        for nombre, de in reversed(list(self.recibidos().items())):
            ruta = carpeta / nombre
            try:
                if ruta.resolve().parent != carpeta or not ruta.is_file():
                    continue
                st = ruta.stat()
            except OSError:
                continue
            out.append({"id": hashlib.sha256(("pc|" + nombre).encode("utf-8")).hexdigest()[:8], "name": nombre,
                        "size": int(st.st_size), "at": int(st.st_mtime), "raw": True, "ruta": str(ruta), "de": de})
            if len(out) >= 30:
                break
        return out

    def reparto(self) -> dict[str, list[dict]]:
        """Para el Panel: por cada archivo de este PC, cómo va con cada uno de los otros."""
        dests = self.destinos()
        if not dests:
            return {}
        with self.lock:
            hechos = {k: set(v) for k, v in self._estado_comp()["hechos"].items()}
            envios = [dict(e) for e in self.envios]
        out: dict[str, list[dict]] = {}
        for f in self.locales():
            filas = []
            for d in dests:
                e = next((x for x in envios if x["archivo"] == f["ref"] and x.get("pc") == d["pc"]), None)
                if e is not None and (e["estado"] != "hecho" or e.get("huella") == f["huella"]):
                    filas.append({"pc": d["pc"], "nombre": d["nombre"], "estado": e["estado"], "envio": e["id"]})
                elif f["huella"] in hechos.get(d["pc"], ()):
                    filas.append({"pc": d["pc"], "nombre": d["nombre"], "estado": "hecho", "envio": ""})
                else:
                    filas.append({"pc": d["pc"], "nombre": d["nombre"], "estado": "pendiente", "envio": ""})
            out[f["ref"]] = filas
        return out

    # --- Panel ------------------------------------------------------------------------------
    def ver(self) -> dict:
        with self.lock:
            envios = [dict(e) for e in self.envios]
        comparte = self._comparte()
        return {"destinos": self.destinos(), "envios": envios, "recibidos": self.recibidos(), "recibir": self._recibe(),
                "compartir": comparte, "reparto": self.reparto() if comparte else {}}


ENTRE = EntrePCs()
