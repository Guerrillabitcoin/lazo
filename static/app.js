const visor = document.querySelector("#visor");
const pinPanel = document.querySelector("#pin");
const app = document.querySelector("#app");
const dock = document.querySelector("#dock");
const statusBar = document.querySelector("#status");
const linkLabel = document.querySelector("#link-label");

let wireKey = null;
let authKey = null;
let clockOffset = 0;
/* 0.56: ajustes del ratón que se mandan al PC al entrar (antes salían a los 1,5 s de cargar,
   sin clave todavía: 401 y el móvil saltaba al PIN en mitad del emparejamiento). */
const PREF_PUSH = [];
function pushMousePrefs() {
  window.setTimeout(() => { if (authKey || onThisPcPage()) PREF_PUSH.forEach((fn) => fn()); }, 300);
}
function onThisPcPage() {
  return ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname);
}
localStorage.removeItem("lazo-token");
const deviceId = (() => {
  let id = localStorage.getItem("lazo-id") || "";
  // 0.63: en la APK, un id fijo para este móvil aunque el PC cambie de IP (otro origen,
  // otro localStorage). Antes salían dos «sesiones» del mismo móvil en el PC.
  try {
    const app = window.LaZooApp;
    if (app && typeof app.deviceId === "function") {
      const fixed = String(app.deviceId(/^[0-9a-f]{32}$/.test(id) ? id : "") || "");
      if (/^[0-9a-f]{32}$/.test(fixed)) {
        if (fixed !== id) {
          localStorage.removeItem("lazo-key");  // la clave era de otro id: se empareja una vez
          localStorage.setItem("lazo-id", fixed);
        }
        return fixed;
      }
    }
  } catch (_err) { /* APK vieja: id de esta página */ }
  if (!id) {
    id = toHex(crypto.getRandomValues(new Uint8Array(16)));
    localStorage.setItem("lazo-id", id);
  }
  return id;
})();

/* 0.57: diagnóstico de conexión (sin claves, PIN ni fichas): fase actual, último error,
   versiones de PC/APK/página. Botón «Copiar diagnóstico de conexión» en PIN y espera. */
const PAGE_VERSION = "0.116";
const PAGE_PROTO = 2;
const conn = { phase: "inicio", error: "", pc: "", proto: 0, log: [] };
function connStep(phase, error) {
  conn.phase = phase;
  if (error) conn.error = String(error);
  const t = new Date().toTimeString().slice(0, 8);
  conn.log.push(`${t} ${phase}${error ? " · " + error : ""}`);
  if (conn.log.length > 40) conn.log.shift();
}
function apkVersion() {
  try {
    if (window.LaZooApp && typeof window.LaZooApp.version === "function") return window.LaZooApp.version() || "?";
    if (window.LaZooApp) return "anterior a 0.57";
  } catch (_err) { /* APK vieja */ }
  return "no (navegador)";
}
function connDiagText() {
  return [
    `LaZoo móvil · página ${PAGE_VERSION} (protocolo ${PAGE_PROTO}) · PC ${conn.pc || "?"} (protocolo ${conn.proto || "?"}) · APK ${apkVersion()}`,
    `Fase: ${conn.phase} · último error: ${conn.error || "ninguno"}`,
    `Id ${deviceId.slice(0, 4)} · clave guardada: ${localStorage.getItem("lazo-key") ? "sí" : "no"} · emparejando: ${pairing ? "sí" : "no"} · ${location.protocol}//${location.host}`,
    `Navegador: ${navigator.userAgent}`,
    "--- pasos ---",
    ...conn.log,
  ].join("\n");
}
function versionProblem() {
  if (!conn.proto) return "";
  if (conn.proto !== PAGE_PROTO) return `El PC (LaZoo ${conn.pc}) y esta app no se entienden: actualiza los dos a la misma versión.`;
  return "";
}
function forgetKey() {
  localStorage.removeItem("lazo-key");
  wireKey = null;
  authKey = null;
}

function setMasterKey(text) {
  const master = b64urlToBytes(text);
  wireKey = deriveKey(master, "lazo/seal/1");
  authKey = deriveKey(master, "lazo/auth/1");
}

function signHeaders(method, path, length) {
  if (!authKey) return {};
  const stamp = Math.round(Date.now() + clockOffset);
  const nonce = toHex(crypto.getRandomValues(new Uint8Array(16)));
  return {
    "X-Lazo-Id": deviceId,
    "X-Lazo-T": String(stamp),
    "X-Lazo-N": nonce,
    "X-Lazo-S": signRequest(authKey, method, path.split("?")[0], stamp, nonce, length),
  };
}

async function syncClock() {
  try {
    const before = Date.now();
    const data = await fetch("/api/time", { cache: "no-store" }).then((res) => res.json());
    clockOffset = data.t - (before + Date.now()) / 2;
    conn.pc = data.version || "anterior a 0.57";
    conn.proto = data.proto || PAGE_PROTO;  // 0.54-0.56 no lo decían, pero ya usaban el saludo
  } catch (_err) {
    connStep("hora del PC", "sin respuesta");
  }
}

function bodyLength(body) {
  if (!body) return 0;
  return typeof body === "string" ? new TextEncoder().encode(body).length : body.length ?? body.size ?? 0;
}

async function lzFetch(path, opts = {}) {
  const method = opts.method || "GET";
  const send = () => fetch(path, {
    ...opts,
    headers: { ...authHeaders(opts.headers), ...signHeaders(method, path, bodyLength(opts.body)) },
  });
  let res = await send();
  if (res.status === 401 && authKey) {
    await syncClock();
    res = await send();
  }
  return res;
}

const views = {
  mouse: document.querySelector("#view-mouse"),
  windows: document.querySelector("#view-windows"),
  youtube: document.querySelector("#view-youtube"),
  spotify: document.querySelector("#view-spotify"),
  milkilla: document.querySelector("#view-milkilla"),
  bridge: document.querySelector("#view-bridge"),
  system: document.querySelector("#view-system"),
  lab: document.querySelector("#view-lab"),
  about: document.querySelector("#view-about"),
};

const TOOLS = [
  { id: "mouse", name: "Ratón" },
  { id: "bridge", name: "Portapapeles Wifi" },  // 0.63: puente + notas + portapapeles en uno
  { id: "windows", name: "Ventanas" },
  { id: "youtube", name: "YouTube" },
  { id: "spotify", name: "Spotify" },
  { id: "milkilla", name: "Milkilla" },
  { id: "system", name: "Sistema" },
  { id: "lab", name: "Pruebas" },
  { id: "about", name: "Sobre LaZoo" },
];
const PINNED = ["mouse"];
/* 0.68: pastillas que no tienen sentido con el PC al que estás conectado (en Linux, Ventanas:
   Wayland no deja traer delante ventanas de otros programas). Se quitan del dock sin borrar
   el orden guardado: con un PC Windows vuelven en su sitio. */
const hiddenTools = new Set();
/* La pastilla de Milkilla solo sale si este móvil la ha visto abierta alguna vez en un PC. */
let milkillaVista = false;
try { milkillaVista = localStorage.getItem("lazo-milkilla") === "1"; } catch (_err) { /* sin almacenamiento */ }
if (!milkillaVista) hiddenTools.add("milkilla");

function milkillaAbierta(viva) {
  if (!viva || milkillaVista) return;
  milkillaVista = true;
  try { localStorage.setItem("lazo-milkilla", "1"); } catch (_err) { /* sin almacenamiento */ }
}

function applyPlatform(platform) {
  const want = platform === "Linux" ? ["windows"] : [];
  if (!milkillaVista || platform === "Linux") want.push("milkilla");
  const same = want.length === hiddenTools.size && want.every((id) => hiddenTools.has(id));
  if (same) return;
  hiddenTools.clear();
  want.forEach((id) => hiddenTools.add(id));
  if (hiddenTools.has(tab)) openCube("mouse");
  renderDock();
}

let tab = "mouse";
let winId = "";
let poll = 0;
let clipsTimer = 0;
let caretTimer = 0;
let caretWas = false;

function say(text) {
  const clean = String(text || "Listo").replace(/\s+/g, " ").trim();
  visor.textContent = clean.length > 64 ? `${clean.slice(0, 63)}…` : clean;
}

function authHeaders(extra) {
  const headers = extra ? { ...extra } : {};
  headers["X-Lazo-Local"] = "1";
  if (wireKey) headers["X-Seal"] = "1";
  return headers;
}

async function readBody(res) {
  if (!wireKey || res.headers.get("content-type") === "application/json") {
    return res.json().catch(() => ({}));
  }
  const blob = new Uint8Array(await res.arrayBuffer());
  if (!blob.length) return {};
  try {
    return JSON.parse(openText(blob, wireKey) || "{}");
  } catch (_err) {
    return {};
  }
}

async function api(path, body, method = "POST") {
  const headers = method === "POST" ? { "Content-Type": "application/octet-stream" } : {};
  let payload;
  if (method === "POST") {
    const raw = JSON.stringify(body || {});
    payload = wireKey ? sealText(raw, wireKey) : raw;
    if (!wireKey) headers["Content-Type"] = "application/json";
  }
  const sentWith = authKey;
  const stop = new AbortController();
  const timer = window.setTimeout(() => stop.abort(), 25000);
  let res;
  try {
    res = await lzFetch(path, { method, headers, body: payload, signal: stop.signal });
  } catch (err) {
    if (err && err.name === "AbortError") throw new Error("El PC tarda demasiado en contestar");
    throw new Error("Sin conexión con el PC. ¿Sigue LaZoo abierto y en la misma Wi-Fi?");
  } finally {
    window.clearTimeout(timer);
  }
  const data = await readBody(res);
  if (res.status === 403 && (data.pending || data.rejected)) {
    showWait(data.rejected ? "rechazado" : "pendiente");
    throw new Error(data.error || "Pendiente de aprobación");
  }
  if (res.status === 401) {
    // 0.56: solo vuelve al PIN si la petición iba firmada con la clave actual y no hay un
    // emparejamiento en marcha. Una respuesta vieja (sin clave, o de antes de recibirla) no
    // puede echar al móvil justo después de que lo acepten en el PC.
    // 0.57: si el PC dice que lo expulsó u olvidó, se borra la clave vieja (sin bucles) y se
    // vuelve al QR/PIN con el motivo.
    if (sentWith && sentWith === authKey && !pairing) {
      connStep("petición firmada rechazada", data.error || "401");
      forgetKey();
      showPin(data.error || "El PC ya no reconoce este móvil: vuelve a emparejar");
    }
    throw new Error(data.error || "PIN");
  }
  if (!res.ok) throw new Error(data.error || "No se pudo");
  if (data.detail) say(data.detail);
  else if (data.label) say(data.label);
  return data;
}

let missedPolls = 0;

function avisarLlamadas(on) {
  try {
    if (window.LaZooApp && typeof window.LaZooApp.vigilarLlamada === "function")
      window.LaZooApp.vigilarLlamada(!!on);
  } catch (err) { /* APK vieja o navegador */ }
}

function setLink(mode, text) {
  statusBar.dataset.link = mode;
  linkLabel.textContent = text || (mode === "on" ? (wireKey ? "Conectado · cifrado" : "Conectado") : "Sin conexión");
  avisarLlamadas(mode === "on");
}

// 0.80: la APK avisa cuando el móvil entra o sale de una llamada (AudioManager).
window.lazooLlamada = function (on) {
  api("/api/llamada", { on: !!on, desde: "movil" }).catch(() => {});
};

function showPin(reason) {
  const msg = document.querySelector("#pin-msg");
  if (msg) {
    const extra = versionProblem();
    msg.textContent = [reason || "", extra].filter(Boolean).join(" ");
    msg.hidden = !msg.textContent;
  }
  if (reason) say(reason);
  connStep("pantalla de emparejamiento", reason || "");
  window.clearInterval(waitTimer);
  waitPanel.hidden = true;
  waitNotice(false);
  stopTimers();
  pinPanel.hidden = false;
  app.hidden = true;
  dock.hidden = true;
  setLink("off");
  window.clearInterval(poll);
  window.clearInterval(clipsTimer);
  window.clearInterval(caretTimer);
  fetch("/api/bye?i=" + deviceId, { method: "POST", headers: authHeaders() }).catch(() => {});
}

/* 0.69: varios PC. El botón de arriba enseña el nombre del PC; su hoja deja salir de este PC
   (siempre) y, con la App 3, cambiar a otro PC guardado o añadir uno. Cada PC tiene su propia
   clave (localStorage es por dirección), así que cambiar de PC no empareja de nuevo. */
const pcsBox = document.querySelector("#pcs");
let pcInfo = { nombre: "", sistema: "", avisado: 0, apodos: {}, movil: "" };
function pcBridge(name) {
  const b = window.LaZooApp;
  return b && typeof b[name] === "function" ? b : null;
}
function pcSistema(platform) {
  return { Windows: "Windows", Linux: "Linux", Darwin: "Mac" }[platform] || platform || "";
}
/* 0.72: nombre que se enseña de cada PC: el puesto con «Renombrar» en el Panel (el propio,
   pc_nombre, y los de «Controlar otro PC», pcs_apodos por IP:puerto) o, si no, el del sistema. */
function pcNombreDe(pc) {
  const host = String(pc.url || "").replace(/^https?:\/\//, "").replace(/\/.*$/, "");
  return (pcInfo.apodos && pcInfo.apodos[host]) || pc.nombre || host;
}
function pcSeen(data) {
  if (!data || !data.pc) return;
  const sistema = pcSistema(data.platform);
  const nombre = String(data.pc_nombre || data.pc);
  const apodos = data.pcs_apodos && typeof data.pcs_apodos === "object" ? data.pcs_apodos : {};
  pcInfo.movil = String(data.movil_nombre || "");  // 0.76: el nombre común de este móvil
  const firma = JSON.stringify(apodos);
  const cambio = pcInfo.nombre !== nombre || pcInfo.sistema !== sistema || pcInfo.firma !== firma;
  if (cambio) {
    pcInfo.nombre = nombre;
    pcInfo.sistema = sistema;
    pcInfo.apodos = apodos;
    pcInfo.firma = firma;
  }
  if (cambio || !pcBar.childElementCount) pcBarPinta();
  const b = pcBridge("recordarPc");
  if (b && (cambio || Date.now() - pcInfo.avisado > 60000)) {
    pcInfo.avisado = Date.now();
    try { b.recordarPc(location.origin, nombre, sistema); } catch (_e) { /* APK sin lista */ }
  }
}
const pcBar = document.querySelector("#pc-bar");
/* Antes de irse a otro PC de la lista, avisa a este (firmado) para que se quede en naranja
   («el móvil está en otro PC») y no en rojo. Si no contesta en 0,8 s, se va igual. */
async function pcIrA(url) {
  const b = pcBridge("open");
  if (!b) { say("No puedo abrir esa dirección"); return; }
  try {
    await Promise.race([api("/api/ausente", {}).catch(() => {}), new Promise((ok) => window.setTimeout(ok, 800))]);
  } catch (_e) { /* un PC viejo no lo conoce: da igual */ }
  if (!b.open(url)) say("No puedo abrir esa dirección");
}
function pcChip(nombre, sistema, activo) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "pc-chip" + (activo ? " activo" : "");
  const n = document.createElement("span");
  n.className = "pc-chip-nombre";
  n.textContent = nombre;
  b.append(n);
  if (sistema) {
    const s = document.createElement("small");
    s.textContent = sistema;
    b.append(s);
  }
  b.title = [nombre, sistema].filter(Boolean).join(" · ");
  return b;
}
function pcBarPinta() {
  const este = pcChip(pcInfo.nombre || "Este PC", pcInfo.sistema, true);
  este.setAttribute("aria-current", "true");
  este.setAttribute("aria-haspopup", "dialog");
  este.setAttribute("aria-label", `${pcInfo.nombre || "Este PC"}: este PC. Toca para salir o cambiar`);
  este.addEventListener("click", () => { pcsPinta(); pcsBox.hidden = false; });
  const otros = pcGuardados().filter((pc) => pc && pc.url && pc.url !== location.origin).map((pc) => {
    const b = pcChip(pcNombreDe(pc), pc.sistema, false);
    b.title = "Cambiar a " + pcNombreDe(pc);
    b.addEventListener("click", () => pcIrA(pc.url));
    return b;
  });
  const extra = [];
  if (pcBridge("anadirPc")) {
    const mas = document.createElement("button");
    mas.type = "button";
    mas.className = "pc-chip pc-mas";
    mas.textContent = "+";
    mas.setAttribute("aria-label", "Añadir otro PC (escanear su QR)");
    mas.addEventListener("click", () => { const b = pcBridge("anadirPc"); if (b) b.anadirPc(); });
    extra.push(mas);
  }
  pcBar.replaceChildren(este, ...otros, ...extra);
  pcBar.scrollLeft = 0;
}
function pcGuardados() {
  const b = pcBridge("pcs");
  if (!b) return [];
  try {
    const list = JSON.parse(b.pcs() || "[]");
    return Array.isArray(list) ? list : [];
  } catch (_e) {
    return [];
  }
}
/* 0.76: renombrar desde el móvil (este PC, otro PC o este móvil) con un cuadro propio (en la
   App, window.prompt no siempre sale). El nombre es común: el PC lo pasa a todos los demás. */
function pideNombre(titulo, actual, guardar) {
  const box = document.querySelector("#nombre-dlg");
  const input = document.querySelector("#nombre-dlg-input");
  const error = document.querySelector("#nombre-dlg-error");
  document.querySelector("#nombre-dlg-title").textContent = titulo;
  input.value = actual || "";
  error.hidden = true;
  box.hidden = false;
  window.setTimeout(() => { input.focus(); input.select(); }, 50);
  const ok = document.querySelector("#nombre-dlg-ok");
  const no = document.querySelector("#nombre-dlg-no");
  const cerrar = () => { box.hidden = true; ok.onclick = no.onclick = box.onclick = input.onkeydown = null; };
  ok.onclick = async () => {
    ok.disabled = true;
    try { await guardar(input.value.trim()); cerrar(); }
    catch (err) { error.textContent = (err && err.message) || "No se pudo renombrar"; error.hidden = false; }
    finally { ok.disabled = false; }
  };
  no.onclick = cerrar;
  box.onclick = (event) => { if (event.target === box) cerrar(); };
  input.onkeydown = (event) => { if (event.key === "Enter") ok.onclick(); };
}
async function renombrarYRefrescar(cuerpo) {
  await api("/api/nombre", cuerpo);
  try { pcSeen(await api("/api/status", null, "GET")); } catch (_e) { /* se verá en el siguiente estado */ }
  pcsPinta();
  pcBarPinta();
  say("Renombrado en todos tus dispositivos");
}
document.querySelector("#pcs-este-lapiz").addEventListener("click", () => {
  pideNombre("Renombrar este PC", pcInfo.nombre, (nombre) => renombrarYRefrescar({ este: true, nombre }));
});
document.querySelector("#pcs-movil-lapiz").addEventListener("click", () => {
  pideNombre("Renombrar este móvil", pcInfo.movil, (nombre) => renombrarYRefrescar({ yo: true, nombre }));
});
function pcsPinta() {
  document.querySelector("#pcs-este").textContent =
    [pcInfo.nombre || "Este PC", pcInfo.sistema, location.host].filter(Boolean).join(" · ");
  document.querySelector("#pcs-movil").textContent = "Este móvil: " + (pcInfo.movil || "sin nombre");
  const otros = pcGuardados().filter((pc) => pc && pc.url && pc.url !== location.origin);
  const lista = document.querySelector("#pcs-otros");
  lista.replaceChildren(...otros.map((pc) => {
    const li = document.createElement("li");
    const ir = document.createElement("button");
    ir.type = "button";
    ir.className = "ir";
    ir.textContent = pcNombreDe(pc);
    const sub = document.createElement("small");
    sub.textContent = [pc.sistema, pc.url.replace(/^https?:\/\//, ""),
      pc.visto ? "visto " + seenText(Math.max(0, (Date.now() - pc.visto) / 1000)) : ""].filter(Boolean).join(" · ");
    ir.append(sub);
    ir.addEventListener("click", () => { pcsBox.hidden = true; pcIrA(pc.url); });
    const quitar = document.createElement("button");
    quitar.type = "button";
    quitar.className = "quitar";
    quitar.textContent = "✕";
    quitar.setAttribute("aria-label", "Quitar " + (pc.nombre || pc.url) + " de la lista");
    quitar.addEventListener("click", async () => {
      if (!(await askConfirm("¿Quitar este PC de la lista?", "Para volver a usarlo tendrás que escanear su QR.", "Quitar"))) return;
      const b = pcBridge("olvidarPc");
      if (b) b.olvidarPc(pc.url);
      pcsPinta();
      pcBarPinta();
    });
    const lapiz = document.createElement("button");
    lapiz.type = "button";
    lapiz.className = "lapiz";
    lapiz.textContent = "✎";
    lapiz.setAttribute("aria-label", "Renombrar " + pcNombreDe(pc));
    lapiz.addEventListener("click", () => {
      const host = String(pc.url || "").replace(/^https?:\/\//, "").replace(/\/.*$/, "");
      pideNombre("Renombrar " + pcNombreDe(pc), pcNombreDe(pc), (nombre) => renombrarYRefrescar({ host, nombre }));
    });
    li.append(ir, lapiz, quitar);
    return li;
  }));
  document.querySelector("#pcs-otros-box").hidden = !otros.length;
  document.querySelector("#pcs-anadir").hidden = !pcBridge("anadirPc");
  document.querySelector("#pcs-solo-app").hidden = Boolean(pcBridge("pcs"));
}
document.querySelector("#pcs-cerrar").addEventListener("click", () => { pcsBox.hidden = true; });
pcsBox.addEventListener("click", (event) => { if (event.target === pcsBox) pcsBox.hidden = true; });
document.querySelector("#pcs-anadir").addEventListener("click", () => {
  const b = pcBridge("anadirPc");
  if (b) b.anadirPc();
});
document.querySelector("#pcs-salir").addEventListener("click", async () => {
  pcsBox.hidden = true;
  const ok = await askConfirm("¿Salir de este PC?",
    "Este móvil dejará de controlar " + (pcInfo.nombre || "este PC") + ". Para volver tendrás que escanear el QR o poner el PIN.", "Salir");
  if (!ok) return;
  try {
    await api("/api/dispositivos/expulsar", { id: deviceId });
  } catch (_err) { /* aunque el PC no conteste, este móvil olvida su clave */ }
  const b = pcBridge("olvidarPc");
  if (b) { try { b.olvidarPc(location.origin); } catch (_e) { /* sigue */ } }
  forgetKey();
  showPin("Has salido de este PC.");
});

function showHome() {
  openCube("mouse");
}

function openCube(id) {
  tab = id;
  Object.entries(views).forEach(([name, view]) => {
    view.hidden = name !== id;
  });
  dock.querySelectorAll("button").forEach((button) => {
    button.classList.toggle("on", button.dataset.cube === id);
  });
  if (id === "windows") loadWindows();
  if (id === "system") loadSystem();
  if (id === "spotify") refreshStatus();
  if (id === "bridge") syncClipboard();
  if (id === "about") aboutOpen();
  mkMirar(id === "milkilla");
  mediaWatch(id === "youtube" || id === "spotify");
  if (id === "youtube" || id === "spotify") {
    const el = document.querySelector(id === "youtube" ? "#yt-title" : "#sp-title");
    if (el && el.title) fitWords(el, el.title);  // al estar oculta no se pudo medir
  }
}

/* ---- Milkilla VJ, pastilla v2 (0.105): en directo, juzgar un evento, nota para Claude y reporte de sesión ----
   El móvil solo habla con LaZoo (/api/milkilla); LaZoo habla con Milkilla dentro del PC. Todo lo que viene de
   Milkilla se pinta con textContent, nunca como HTML. */
const mk = (id) => document.querySelector(id);
const mkBotones = document.querySelectorAll("[data-mk]");
const MK_CADA = 1000;        // la t141 da la pastilla por abierta (y pregunta) con 3 /estado en 5 s
const MK_NOTAS = "lazo-mk-notas";
const MK_REPORTE = "lazo-mk-reporte";
let mkTimer = 0;
let mkRed = 0;               // ms que tarda en llegar un toque (mitad de la última ida y vuelta)
let mkLeyendo = false;       // una consulta cada vez: si el PC tarda, no se amontonan
let mkAhora = {};            // el último /estado
let mkAbierta = false;
let mkPantalla = "directo";  // directo | hoja | nota | reporte
let mkDichoT = 0;
const mkJuicios = {};        // lo juzgado desde este móvil: id -> estrellas | "ok" | "reves"
let mkAjustesAbierto = false;
let mkHayPreguntas = false;

function mkGuardado(clave, defecto) {
  try { return JSON.parse(localStorage.getItem(clave)) || defecto; } catch (_err) { return defecto; }
}
function mkGuardar(clave, valor) {
  try { localStorage.setItem(clave, JSON.stringify(valor)); } catch (_err) { /* sin almacenamiento */ }
}
function mkUid() {
  const b = new Uint8Array(12);
  (window.crypto || {}).getRandomValues ? window.crypto.getRandomValues(b) : b.forEach((_, i) => { b[i] = Math.random() * 256; });
  return Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
}
function mkToque() {
  try { if (navigator.vibrate) navigator.vibrate(15); } catch (_err) { /* sin vibración */ }
}
/* Confirmación pequeña que se va sola. */
function mkDicho(texto) {
  mk("#mk-dicho").textContent = texto || "";
  window.clearTimeout(mkDichoT);
  if (texto) mkDichoT = window.setTimeout(() => { mk("#mk-dicho").textContent = ""; }, 2500);
}
function mkHace(s) {
  s = Math.max(0, Math.round(s));
  return s < 90 ? `hace ${s} s` : `hace ${Math.round(s / 60)} min`;
}
function mkEl(tag, clase, texto) {
  const el = document.createElement(tag);
  if (clase) el.className = clase;
  if (texto !== undefined) el.textContent = texto;
  return el;
}

function mkIr(pantalla) {
  mkPantalla = pantalla;
  mk("#mk-directo").hidden = pantalla !== "directo" && pantalla !== "mandos";
  mkRollo.hidden = pantalla === "mandos";   // 0.114: los faders ocupan su sitio; la pregunta sigue saliendo abajo
  mk("#mk-mandos").hidden = pantalla !== "mandos";
  document.querySelectorAll("[data-mk-vista]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.mkVista === pantalla ? "true" : "false"));
  mk("#mk-hoja").hidden = pantalla !== "hoja";
  mk("#mk-nota-pantalla").hidden = pantalla !== "nota";
  mk("#mk-pendientes-pantalla").hidden = pantalla !== "pendientes";
  mk("#mk-reporte-pantalla").hidden = pantalla !== "reporte";
  const vista = mk({ hoja: "#mk-hoja", nota: "#mk-nota-pantalla", reporte: "#mk-reporte-pantalla", pendientes: "#mk-pendientes-pantalla" }[pantalla] || "#mk-directo");
  if (vista && pantalla !== "directo" && pantalla !== "mandos") vista.scrollTop = 0;
}

/* ---- 0.108: nada se mueve bajo el dedo ----
   La pregunta sale abajo, fuera de lo que se desliza: lo de arriba no cambia de sitio. Lo que aparece o se mueve no
   hace caso a los toques durante MK_GUARDA ms: un toque que ya iba en camino no puntúa otra cosa. Y con el dedo
   puesto no se cambia nada: la pregunta o el evento nuevo espera a la consulta siguiente. */
const MK_GUARDA = 700;
const mkGuarda = { pregunta: 0, eventos: 0, rollo: 0, desdeY: 0, tapado: false, dedo: 0 };
const mkRollo = mk("#mk-rollo");
let mkArrastre = null;       // 0.114: el eje o fader que se está deslizando

function mkDedoPuesto() {  // con límite: si el navegador se come el «pointerup», no se queda esperando
  return mkArrastre !== null || (mkGuarda.dedo > 0 && performance.now() - mkGuarda.dedo < 3000);
}
mk("#view-milkilla").addEventListener("pointerdown", (event) => {
  const ahora = performance.now();
  mkGuarda.dedo = ahora;
  const en = (id) => !!event.target.closest(id);
  mkGuarda.tapado = (ahora < mkGuarda.pregunta && en("#mk-pregunta"))
    || (ahora < mkGuarda.eventos && (en("#mk-eventos") || en(".mk-nav")))
    || (ahora < mkGuarda.rollo && (en("#mk-rollo") || en("#mk-mandos")) && event.clientY >= mkGuarda.desdeY);
}, true);
["pointerup", "pointercancel"].forEach((tipo) => window.addEventListener(tipo, () => { mkGuarda.dedo = 0; }, true));
mk("#view-milkilla").addEventListener("click", (event) => {
  if (!mkGuarda.tapado || event.detail === 0) return;  // detail 0: teclado o lector de pantalla
  event.preventDefault();
  event.stopPropagation();
}, true);

/* Pantalla completa dentro de LaZoo: se esconden su cabecera y su barra de abajo mientras la pastilla está abierta.
   Si se corta la conexión, la cabecera vuelve sola (app.css). Se recuerda en este móvil. */
const MK_LLENA = "lazo-mk-llena";
function mkLlena() {
  const on = tab === "milkilla" && mkGuardado(MK_LLENA, false) === true;
  document.body.classList.toggle("mk-llena", on);
  mk("#mk-llena").setAttribute("aria-pressed", on ? "true" : "false");
  mk("#mk-llena").setAttribute("aria-label", on ? "Salir de pantalla completa" : "Pantalla completa");
}
mk("#mk-llena").addEventListener("click", () => {
  mkGuardar(MK_LLENA, mkGuardado(MK_LLENA, false) !== true);
  mkLlena();
});
/* Tocar la canción enseña u oculta el detalle: tiempo, quién decidió el mood, distorsión, partir y rutas. */
mk("#mk-mas-boton").addEventListener("click", () => {
  const on = mk("#mk-mas").hidden;
  mk("#mk-mas").hidden = !on;
  mk("#mk-directo").classList.toggle("mk-abierto", on);
  mk("#mk-mas-boton").setAttribute("aria-expanded", on ? "true" : "false");
});

function mkMirar(on) {
  window.clearInterval(mkTimer);
  mkTimer = 0;
  mkLlena();
  mkDespierta(on);
  if (!on) return;
  mkLeer();
  mkTimer = window.setInterval(mkLeer, MK_CADA);
}

async function mkLeer() {
  if (document.hidden || app.hidden || tab !== "milkilla" || mkLeyendo) return;
  let data;
  const t0 = performance.now();
  mkLeyendo = true;
  try { data = await api("/api/milkilla", {}); } catch (_err) { return; } finally { mkLeyendo = false; }
  mkRed = (performance.now() - t0) / 2;
  const abierta = !!data.abierta;
  const volvio = abierta && !mkAbierta;
  mkAbierta = abierta;
  mkAhora = abierta ? data : {};
  mkBotones.forEach((button) => { button.disabled = !abierta; });
  mk("#mk-aviso").hidden = abierta;
  mk("#mk-rec").hidden = !(abierta && data.grabando === true);
  mk("#mk-cab-texto").textContent = abierta
    ? [data.grabando === true ? "Grabando" : data.grabando === false ? "Sin grabar" : "", data.version,
       data.bpm ? `${Math.round(data.bpm)} BPM` : ""].filter(Boolean).join(" · ") || "Abierta"
    : "Cerrada";
  const seg = Number(data.segundo);
  mk("#mk-min").textContent = abierta && seg >= 0
    ? `Ahora suena · ${Math.floor(seg / 60)}:${String(Math.floor(seg % 60)).padStart(2, "0")}` : "Ahora suena";
  mk("#mk-cancion").textContent = abierta ? data.cancion || "Milkilla" : "Milkilla está cerrada";
  mk("#mk-deck1").textContent = abierta ? data.deck1 || "—" : "—";
  mk("#mk-deck2").textContent = abierta ? data.deck2 || "—" : "—";
  const xf = Math.max(0, Math.min(127, Number(data.crossfade) || 0));
  mk("#mk-xf").firstElementChild.style.width = `${abierta ? Math.round((xf / 127) * 100) : 0}%`;
  mk("#mk-fijo").hidden = !(abierta && data.fijo === true);
  mk("#mk-fijo").textContent = data.fijoVisuales === false ? "FIJADO · la mezcla sigue" : "FIJADO";
  mkDetalles(mkAhora);
  mkEfectos(mkAhora);
  mkPuede(mkAhora);
  mkMandos(mkAhora);
  mkPendAviso(mkAhora);
  mkPreguntas(mkAhora);
  mkEventos(mkAhora);
  if (mkPantalla === "nota") mkSobrePintar();
  if (volvio) mkPendientes();
}

/* Mood (t139), distorsión, «partir» y rutas (t140). Cada cosa sale solo si Milkilla la manda. */
function mkDetalles(data) {
  const ver = (id, nombre, valor) => {
    const el = mk(id);
    const hay = typeof valor === "number" || (typeof valor === "string" && valor !== "");
    el.hidden = !hay;
    el.textContent = hay ? (nombre ? `${nombre}: ${valor}` : valor) : "";
    return hay;
  };
  const mood = ver("#mk-ver-mood", "", data.mood);
  mk("#mk-fuente").textContent = mood && data.moodFuente ? `lo decidió: ${data.moodFuente}` : "";
  const dist = ver("#mk-ver-distorsion", "Distorsión", data.distorsion);
  const partir = ver("#mk-ver-partir", "Partir", data.partir);
  const rutas = ver("#mk-ver-rutas", "Ruta", Array.isArray(data.rutas) ? data.rutas.join(" · ") : "");
  mk("#mk-detalles").hidden = !(dist || partir || rutas);
  mk("#mk-mood").hidden = !mood;  // sin mood no hay «al revés» ni «Auto»
  // Su fila guarda el sitio mientras sea la misma Milkilla: entre canciones el mood puede faltar un momento.
  const sitio = mk("#mk-mood-sitio");
  if (mood) sitio.dataset.version = data.version || "";
  sitio.classList.toggle("mk-guardado", sitio.dataset.version !== undefined && sitio.dataset.version === (data.version || ""));
}

/* 0.107: «Parar efectos» solo sale si Milkilla dice que sabe hacerlo («puede», t148). */
function mkPuede(data) {
  const puede = Array.isArray(data.puede) ? data.puede : [];
  const parar = mk('[data-mk="parar"]');
  parar.hidden = !puede.includes("parar");
  parar.textContent = data.parado ? "Efectos parados · soltar" : "Parar efectos";
}

/* El botón de ajustes guarda el interruptor de las preguntas. Sin preguntas (Milkilla anterior a la t141), no sale. */
function mkAjustes(hay) {
  mkHayPreguntas = hay;
  if (!hay) mkAjustesAbierto = false;
  mk("#mk-ajustes").hidden = !hay;
  mk("#mk-ajustes").setAttribute("aria-expanded", mkAjustesAbierto ? "true" : "false");
  mk("#mk-preguntas").hidden = !(hay && mkAjustesAbierto);
}
mk("#mk-ajustes").addEventListener("click", () => { mkAjustesAbierto = !mkAjustesAbierto; mkAjustes(mkHayPreguntas); });

async function mkReporte(que, nota) {
  const pulsado = performance.now();
  mkToque();
  try {
    const data = await api("/api/milkilla", { que, nota: nota || "", hace: Math.round(mkRed + performance.now() - pulsado) });
    mkDicho(data.detail || "Guardado");
    return true;
  } catch (err) {
    mkDicho(err.message);
    say(err.message);
    return false;
  }
}

mkBotones.forEach((button) => button.addEventListener("click", () => mkReporte(button.dataset.mk)));
/* «Mood al revés»: el PC lee el mood en ese momento y pide el contrario. «Auto» lo deja otra vez en manos de Milkilla. */
[["#mk-reves", "mood_reves"], ["#mk-auto", "auto"]].forEach(([id, que]) => {
  mk(id).addEventListener("click", async () => {
    if (await mkReporte(que)) mkLeer();
  });
});

/* ---- 0.114: mando de reporte (Milkilla t155). Ejes de más y menos, faders y «Estoy probando».
   Todo sale de "mandos" en /estado: sin esa clave, la pastilla se queda como en la 0.108. ---- */
const MK_EJE_TOQUE = 40;     // lo que vale tocar un lado sin deslizar
const MK_EJE_MIN = 8;
const MK_FADER_CADA = 80;    // ms entre dos envíos del mismo fader
const MK_FADER_QUIETO = 1500; // ms tras soltar en los que manda el móvil y no /estado
const MK_SUSTITUYEN = ["mas_mov", "menos_mov", "menos_parpadeo", "mas_distorsion"];
const MK_GRUPOS = ["", "Deck 1", "Deck 2", "Vídeo"];
const mkFaders = new Map();  // id -> {v, hasta, cola, enviando, reloj, ultimo, enviado}
let mkMandosFirma = "";
let mkEjesFirma = "";
let mkProbandoHasta = 0;

/* Arrastre en horizontal, relativo: agarrar no hace saltar el valor. En vertical, la lista se desliza como siempre.
   `h`: {vivo(), empieza(), mueve(fracción del ancho), suelta(cancelado), toca()} */
function mkDeslizar(el, h) {
  let desde = null;
  const fin = (event, cancelado) => {
    if (!desde || (event && event.pointerId !== undefined && event.pointerId !== desde.id)) return;
    const movido = desde.movido;
    desde = null;
    if (mkArrastre === el) mkArrastre = null;
    if (movido) h.suelta(cancelado); else if (!cancelado && h.toca) h.toca();
  };
  el.addEventListener("pointerdown", (event) => {
    if (desde || mkGuarda.tapado || event.button > 0 || !h.vivo()) return;
    desde = { id: event.pointerId, x: event.clientX, y: event.clientY, movido: false, ancho: el.offsetWidth || 1 };
  });
  el.addEventListener("pointermove", (event) => {
    if (!desde || event.pointerId !== desde.id) return;
    const dx = event.clientX - desde.x;
    if (!desde.movido) {
      if (Math.abs(dx) < 6 || Math.abs(dx) < Math.abs(event.clientY - desde.y)) return;
      desde.movido = true;
      desde.x = event.clientX;
      mkArrastre = el;
      try { el.setPointerCapture(event.pointerId); } catch (_err) { /* el dedo ya no está */ }
      h.empieza();
      return;
    }
    h.mueve(dx / desde.ancho);
  });
  el.addEventListener("pointerup", (event) => fin(event, false));
  el.addEventListener("pointercancel", (event) => fin(event, true));
  el.addEventListener("lostpointercapture", (event) => fin(event, true));
  el.addEventListener("pointerleave", (event) => { if (desde && !desde.movido) fin(event, true); });
}

function mkEjeFila(e) {
  const fila = mkEl("div", "mk-eje");
  fila.dataset.eje = e.id;
  const barra = mkEl("i");
  const nombre = mkEl("b", "", e.nombre);
  let v = 0;
  const pinta = () => {
    barra.style.left = `${50 + Math.min(0, v) / 2}%`;
    barra.style.width = `${Math.abs(v) / 2}%`;
    fila.classList.toggle("on", Math.abs(v) >= MK_EJE_MIN);
    nombre.textContent = Math.abs(v) >= MK_EJE_MIN ? `${v > 0 ? "+" : "−"}${Math.abs(v)}` : e.nombre;
  };
  const lado = (texto, valor, clase) => {
    const b = mkEl("button", clase, texto);
    b.type = "button";
    b.addEventListener("click", () => mkEje(e.id, valor));
    return b;
  };
  fila.append(barra, lado(e.menos, -MK_EJE_TOQUE, "mk-menos"), nombre, lado(e.mas, MK_EJE_TOQUE, "mk-mas-lado"));
  mkDeslizar(fila, {
    vivo: () => mkAbierta,
    empieza: () => { v = 0; pinta(); },
    // Medio ancho de recorrido es el tope.
    mueve: (f) => { v = Math.max(-100, Math.min(100, Math.round(f * 200))); pinta(); },
    suelta: (cancelado) => {
      const valor = v;
      v = 0;
      pinta();
      if (!cancelado && Math.abs(valor) >= MK_EJE_MIN) mkEje(e.id, valor);
    },
  });
  return fila;
}

async function mkEje(id, v) {
  const soltado = performance.now();
  mkToque();
  try {
    const data = await api("/api/milkilla", { eje: { id, v, hace: Math.round(mkRed + performance.now() - soltado) } });
    mkDicho(data.detail || "Apuntado");
  } catch (err) {
    mkDicho(err.message);
    say(err.message);
  }
}

function mkFaderDe(id) {
  if (!mkFaders.has(id)) mkFaders.set(id, { v: 0, hasta: 0, cola: null, enviando: false, reloj: 0, ultimo: 0, enviado: null, fallos: 0 });
  return mkFaders.get(id);
}
function mkFaderPinta(id) {
  const v = mkFaderDe(id).v;
  document.querySelectorAll(".mk-fader").forEach((el) => {
    if (el.dataset.fader !== id) return;
    el.querySelector("i").style.width = `${(v / 127) * 100}%`;
    el.querySelector("output").textContent = String(Math.round((v / 127) * 100));
    el.setAttribute("aria-valuenow", String(v));
  });
}
/* Lo que dice Milkilla, salvo que el dedo esté puesto, acabe de soltar o quede algo por mandar. */
function mkFaderLlega(id, v) {
  const f = mkFaderDe(id);
  if (performance.now() < f.hasta || f.cola || f.enviando) return;
  if (f.v !== v) { f.v = v; mkFaderPinta(id); }
}
function mkFaderPon(id, v, fin) {
  const f = mkFaderDe(id);
  v = Math.max(0, Math.min(127, Math.round(v)));
  const cambia = f.v !== v;
  f.v = v;
  if (f.local) { if (cambia) mkFaderPinta(id); return; }  // el de una pregunta pendiente: no mueve nada en Milkilla
  f.hasta = fin ? performance.now() + MK_FADER_QUIETO : Infinity;
  if (cambia) mkFaderPinta(id);
  if (!fin && (!cambia || f.enviado === v)) return;
  f.cola = { v, fin };
  f.fallos = 0;
  mkFaderBomba(id);
}
/* Un envío a la vez por fader y siempre el último valor: no llegan desordenados. El de soltar («fin») se reintenta. */
async function mkFaderBomba(id) {
  const f = mkFaderDe(id);
  if (f.enviando || !f.cola || f.reloj) return;
  const espera = f.ultimo + MK_FADER_CADA - performance.now();
  if (espera > 0) {
    f.reloj = window.setTimeout(() => { f.reloj = 0; mkFaderBomba(id); }, espera);
    return;
  }
  const orden = f.cola;
  f.cola = null;
  f.enviando = true;
  f.ultimo = performance.now();
  try {
    const data = await api("/api/milkilla", { fader: { id, v: orden.v, fin: orden.fin } });
    f.enviado = orden.fin ? null : orden.v;
    f.fallos = 0;
    if (data.fader === "no") {
      mkDicho(data.motivo || "Ahora no se puede mover");
      if (orden.fin) f.hasta = 0;  // vuelve a donde está de verdad
    }
  } catch (err) {
    f.enviado = null;
    if (orden.fin && !f.cola) {
      f.fallos += 1;
      if (f.fallos < 4) {
        f.cola = orden;
        f.ultimo = performance.now() + 400;
      } else {
        f.hasta = 0;
        mkDicho(err.message);
      }
    }
  } finally {
    f.enviando = false;
  }
  if (f.hasta !== Infinity && f.hasta) f.hasta = Math.max(f.hasta, performance.now() + (orden.fin ? MK_FADER_QUIETO : 0));
  mkFaderBomba(id);
}

/* `d`: {id, nombre, neutro}; `alMover`, para la pregunta que se contesta con él. */
function mkFaderFila(d, alMover) {
  const el = mkEl("div", "mk-fader");
  el.dataset.fader = d.id;
  el.tabIndex = 0;
  Object.entries({ role: "slider", "aria-valuemin": "0", "aria-valuemax": "127", "aria-label": d.nombre }).forEach(([k, v]) => el.setAttribute(k, v));
  el.append(mkEl("i"));
  if (d.neutro !== null && d.neutro !== undefined) {
    const marca = mkEl("u");
    marca.style.left = `${(d.neutro / 127) * 100}%`;
    el.append(marca);
  }
  el.append(mkEl("span", "", d.nombre), mkEl("output"));
  const vivo = () => mkAbierta && el.getAttribute("aria-disabled") !== "true";
  const pon = (v, fin) => { mkFaderPon(d.id, v, fin); if (alMover) alMover(mkFaderDe(d.id).v); };
  let base = 0;
  let toque = 0;
  mkDeslizar(el, {
    vivo,
    empieza: () => { base = mkFaderDe(d.id).v; mkFaderDe(d.id).hasta = Infinity; },
    mueve: (f) => pon(base + f * 127, false),
    suelta: () => pon(mkFaderDe(d.id).v, true),
    toca: () => {
      const ahora = performance.now();
      const doble = ahora - toque < 350;
      toque = doble ? 0 : ahora;
      if (doble && d.neutro !== null && d.neutro !== undefined) { mkToque(); pon(d.neutro, true); }
    },
  });
  el.addEventListener("keydown", (event) => {
    const paso = { ArrowLeft: -4, ArrowDown: -4, ArrowRight: 4, ArrowUp: 4 }[event.key];
    if (!paso || !vivo()) return;
    event.preventDefault();
    pon(mkFaderDe(d.id).v + paso, true);
  });
  return el;
}

function mkMandos(data) {
  const m = data.mandos || null;
  const ejes = m ? m.ejes : [];
  const faders = m ? m.faders : [];
  // Lo que cambie de sitio no hace caso a los toques un momento; con el dedo puesto, espera a la consulta siguiente.
  const cambio = () => { mkGuarda.rollo = performance.now() + MK_GUARDA; mkGuarda.desdeY = 0; };
  const firmaEjes = JSON.stringify(ejes);
  if (firmaEjes !== mkEjesFirma && !(ejes.length && mkDedoPuesto())) {
    if (mkEjesFirma) cambio();
    mkEjesFirma = firmaEjes;
    const caja = mk("#mk-ejes");
    caja.textContent = "";
    ejes.forEach((e) => caja.append(mkEjeFila(e)));
    caja.hidden = !ejes.length;
    MK_SUSTITUYEN.forEach((que) => { mk(`[data-mk="${que}"]`).hidden = ejes.length > 0; });
    mk(".mk-votos").classList.toggle("mk-con-ejes", ejes.length > 0);
  }
  const firma = JSON.stringify(faders.map((f) => [f.id, f.grupo, f.nombre, f.neutro]));
  if (firma !== mkMandosFirma && !(faders.length && mkDedoPuesto())) {
    if (mkMandosFirma) cambio();
    mkMandosFirma = firma;
    const caja = mk("#mk-mandos");
    caja.textContent = "";
    const grupos = [...new Set(faders.map((f) => f.grupo))]
      .sort((a, b) => (MK_GRUPOS.indexOf(a) + 1 || 99) - (MK_GRUPOS.indexOf(b) + 1 || 99));
    grupos.forEach((g) => {
      const parte = mkEl("section", "mk-grupo");
      if (g) parte.append(mkEl("h3", "", g));
      faders.filter((f) => f.grupo === g).forEach((f) => parte.append(mkFaderFila(f)));
      caja.append(parte);
    });
    caja.append(mkEl("p", "mk-tenue", "Desliza a los lados. Dos toques: vuelve a la marca."));
    faders.forEach((f) => mkFaderPinta(f.id));
  }
  document.querySelectorAll("#mk-mandos .mk-fader").forEach((el) => {
    const f = faders.find((x) => x.id === el.dataset.fader);
    if (!f) return;
    mkFaderLlega(f.id, f.v);
    el.setAttribute("aria-disabled", f.vivo ? "false" : "true");
  });
  mk("#mk-pie").hidden = !m;
  mk('[data-mk-vista="mandos"]').hidden = !faders.length;
  if (!faders.length && mkPantalla === "mandos" && !mkArrastre) mkIr("directo");
  if (m && performance.now() >= mkProbandoHasta) mkProbandoPinta(m.probando);
}

function mkProbandoPinta(modo) {
  const b = mk("#mk-probando");
  b.dataset.modo = modo;
  b.setAttribute("aria-pressed", modo === "no" ? "false" : "true");
  b.textContent = { tu: "Probando", solo: "Probando (auto)" }[modo] || "Estoy probando";
}
mk("#mk-probando").addEventListener("click", async () => {
  const antes = mk("#mk-probando").dataset.modo || "no";
  const si = antes === "no";
  mkToque();
  mkProbandoHasta = Infinity;
  mkProbandoPinta(si ? "tu" : "no");
  try {
    const data = await api("/api/milkilla", { probando: si });
    mkProbandoPinta(data.probando);
    mkDicho(data.probando === "no" ? "Vuelve a contar lo que cambies" : "Lo que cambies no cuenta como rechazo");
  } catch (err) {
    mkProbandoPinta(antes);
    mkDicho(err.message);
    say(err.message);
  }
  mkProbandoHasta = performance.now() + 1500;
});

/* Preguntas que se pasaron («pendientes»): Milkilla las guarda y aquí se contestan luego. Contestarlas no cambia lo que
   se ve. Una contestada se queda en su sitio, apagada: las demás no se mueven bajo el dedo. */
function mkPendAviso(data) {
  const n = Number(data.pendientes) || 0;
  const b = mk("#mk-pend-boton");
  b.hidden = n < 1;
  b.textContent = `${n} ?`;
  b.setAttribute("aria-label", n === 1 ? "1 pregunta sin contestar" : `${n} preguntas sin contestar`);
}
/* ---- 0.115: miniaturas de los visuales en las preguntas (Milkilla t172). La pregunta trae {deck, nombre, mini}; la
   imagen se pide una vez por referencia, de una en una, y su hueco ya está reservado: al llegar no mueve nada. ---- */
const mkMiniVistas = new Map();   // referencia → data:… (las últimas 80)
let mkMiniCola = Promise.resolve();
function mkMiniPide(ref) {
  if (mkMiniVistas.has(ref)) return Promise.resolve(mkMiniVistas.get(ref));
  const turno = mkMiniCola.then(async () => {
    if (mkMiniVistas.has(ref)) return mkMiniVistas.get(ref);
    const data = await api("/api/milkilla", { mini: ref });
    if (!data.jpg) return null;
    if (mkMiniVistas.size >= 80) mkMiniVistas.delete(mkMiniVistas.keys().next().value);
    mkMiniVistas.set(ref, `data:image/jpeg;base64,${data.jpg}`);
    return mkMiniVistas.get(ref);
  }).catch(() => null);
  mkMiniCola = turno;
  return turno;
}
function mkMinis(caja, minis) {
  const lista = Array.isArray(minis) ? minis : [];
  const igual = caja.children.length === lista.length && lista.every((m, i) => caja.children[i].dataset.visual === `${m.deck} ${m.nombre}`);
  if (!igual) {
    caja.textContent = "";
    lista.forEach((m) => {
      const f = mkEl("figure", "mk-mini");
      f.dataset.visual = `${m.deck} ${m.nombre}`;
      f.append(mkEl("figcaption", "", `${m.deck} · ${m.nombre || "—"}`));
      caja.append(f);
    });
  }
  lista.forEach((m, i) => {
    const f = caja.children[i];
    if (!m.mini || f.dataset.mini === m.mini) return;
    f.dataset.mini = m.mini;
    mkMiniPide(m.mini).then((src) => {
      if (f.dataset.mini !== m.mini) return;
      if (!src) { delete f.dataset.mini; return; }   // no llegó: se vuelve a pedir en la siguiente consulta
      const img = f.querySelector("img") || document.createElement("img");
      img.alt = "";
      img.src = src;
      f.prepend(img);
    });
  });
}

/* ---- 0.116: previsualizaciones en movimiento (Milkilla t176). Una tira de 4×4 imágenes que mueve el CSS: «el efecto solo»
   (las 4 primeras, sin él) y «así se vio». Mismo trato que las miniaturas: el hueco está puesto antes de que llegue la imagen.
   Tocarla la agranda; no cuenta como respuesta. ---- */
const mkMuestraVistas = new Map();   // referencia → blob:… (las últimas 24)
let mkMuestraCola = Promise.resolve();
function mkMuestraPide(ref) {
  const turno = mkMuestraCola.then(async () => {
    if (mkMuestraVistas.has(ref)) return mkMuestraVistas.get(ref);
    const data = await api("/api/milkilla", { muestra: ref });
    if (!data.jpg) return null;
    if (mkMuestraVistas.size >= 24) {
      const vieja = mkMuestraVistas.keys().next().value;
      URL.revokeObjectURL(mkMuestraVistas.get(vieja));
      mkMuestraVistas.delete(vieja);
    }
    const bytes = Uint8Array.from(atob(data.jpg), (c) => c.charCodeAt(0));
    mkMuestraVistas.set(ref, URL.createObjectURL(new Blob([bytes], { type: "image/jpeg" })));
    return mkMuestraVistas.get(ref);
  }).catch(() => null);
  mkMuestraCola = turno;
  return turno;
}
function mkTira(src, antes) {
  const t = mkEl("div", "mk-tira");
  t.style.backgroundImage = `url(${src})`;
  if (antes) t.append(mkEl("span", "mk-sin", "sin"), mkEl("span", "mk-con", "con"));
  return t;
}
function mkMuestras(caja, muestras) {
  const lista = Array.isArray(muestras) ? muestras : [];
  const igual = caja.children.length === lista.length && lista.every((m, i) => caja.children[i].dataset.titulo === m.titulo);
  if (!igual) {
    caja.textContent = "";
    lista.forEach((m) => {
      const f = mkEl("button", "mk-mini mk-muestra");
      f.type = "button";
      f.dataset.titulo = m.titulo;
      f.setAttribute("aria-label", `Ampliar: ${m.titulo}`);
      f.append(mkEl("span", "mk-aviso", "Preparando…"), mkEl("span", "mk-rotulo", m.titulo));
      f.addEventListener("click", () => { if (f.dataset.src) mkAgranda(f.dataset.src, Number(f.dataset.antes), m.titulo); });
      caja.append(f);
    });
  }
  lista.forEach((m, i) => {
    const f = caja.children[i];
    const aviso = f.querySelector(".mk-aviso");
    if (m.falla && aviso) aviso.textContent = "Sin imagen";
    if (!m.ref || f.dataset.ref === m.ref) return;
    f.dataset.ref = m.ref;
    mkMuestraPide(m.ref).then((src) => {
      if (f.dataset.ref !== m.ref) return;
      if (!src) {   // en vivo se vuelve a pedir en la siguiente consulta; una pendiente se queda así
        delete f.dataset.ref;
        if (aviso) aviso.textContent = "Sin imagen";
        return;
      }
      f.dataset.src = src;
      f.dataset.antes = m.antes;
      if (aviso) aviso.remove();
      f.prepend(mkTira(src, m.antes));
    });
  });
}
function mkAgranda(src, antes, titulo) {
  const g = document.querySelector("#mk-grande");
  g.textContent = "";
  g.append(mkTira(src, antes), mkEl("span", "", titulo), mkEl("span", "mk-tenue", "Toca para cerrar"));
  g.hidden = false;
}
function mkAgrandaFuera() {
  const g = document.querySelector("#mk-grande");
  g.hidden = true;
  g.textContent = "";
}
document.querySelector("#mk-grande").addEventListener("click", mkAgrandaFuera);

async function mkPendLeer() {
  const lista = mk("#mk-pend-lista");
  lista.textContent = "";
  lista.append(mkEl("p", "mk-tenue", "Buscando…"));
  let data;
  try { data = await api("/api/milkilla", { pide: "pendientes" }); } catch (err) { data = { error: err.message }; }
  const hay = Array.isArray(data.pendientes) ? data.pendientes : [];
  lista.textContent = "";
  if (!hay.length) {
    lista.append(mkEl("p", "mk-tenue", data.error || (data.cerrada ? "Milkilla está cerrada" : "No queda ninguna.")));
    return;
  }
  hay.forEach((p) => lista.append(mkPendCaja(p)));
  lista.querySelectorAll(".mk-fader").forEach((el) => mkFaderPinta(el.dataset.fader));
}
function mkPendCaja(p) {
  const caja = mkEl("article", "mk-ev");
  const r = { estrellas: null, opcion: null, mood: null, etiquetas: [], valor: null };
  const vista = performance.now();
  const guardar = mkEl("button", "mk-claro", "Guardar");
  const saltar = mkEl("button", "", "Descartar");
  const listo = () => {
    guardar.disabled = r.estrellas === null && r.opcion === null && r.mood === null && !r.etiquetas.length && r.valor === null;
  };
  // Un grupo de botones; `elige(valor)` cambia `r` y `puesto(valor)` dice si está marcado.
  const grupo = (clase, valores, elige, puesto) => {
    const fila = mkEl("div", clase);
    const botones = valores.map(([valor, texto]) => {
      const b = mkEl("button", "", texto);
      b.type = "button";
      b.addEventListener("click", () => { elige(valor); botones.forEach((x, i) => x.classList.toggle("on", puesto(valores[i][0]))); listo(); });
      fila.append(b);
      return b;
    });
    caja.append(fila);
  };
  caja.append(mkEl("p", "mk-tenue", [p.cuando, p.cancion].filter(Boolean).join(" · ")), mkEl("p", "mk-ev-texto", p.texto));
  if (p.sobre) caja.append(mkEl("p", "mk-tenue", p.sobre));
  if (p.minis) {
    const minis = mkEl("div", "mk-minis");
    mkMinis(minis, p.minis);
    caja.append(minis);
  }
  if (p.muestras) {
    const muestras = mkEl("div", "mk-minis mk-muestras");
    mkMuestras(muestras, p.muestras);
    caja.append(muestras);
  }
  if (p.tipo === "opcion") {
    grupo("mk-p-opciones", p.opciones.map((o) => [o, o]), (v) => { r.opcion = v; }, (v) => r.opcion === v);
  } else if (p.tipo === "deslizador") {
    const id = `pendiente:${p.id}`;
    Object.assign(mkFaderDe(id), { v: p.fader.v, local: true });
    r.valor = p.fader.v;
    const hueco = mkEl("div", "mk-p-fader");
    const lados = mkEl("div", "mk-linea");
    lados.append(mkEl("span", "", p.fader.menos), mkEl("span", "", p.fader.mas));
    const fila = mkFaderFila({ id, nombre: "", neutro: p.fader.neutro }, (v) => { r.valor = v; });
    fila.setAttribute("aria-label", p.texto);
    hueco.append(lados, fila);
    caja.append(hueco);
  } else {
    grupo("mk-p-estrellas", [1, 2, 3, 4, 5].map((n) => [n, "★"]), (n) => { r.estrellas = n; }, (n) => r.estrellas !== null && n <= r.estrellas);
    caja.lastElementChild.querySelectorAll("button").forEach((b, i) => b.setAttribute("aria-label", i ? `${i + 1} estrellas` : "1 estrella"));
    if ((p.etiquetas || []).length) {
      grupo("mk-p-etiquetas", p.etiquetas.map((e) => [e, e]), (e) => {
        if (r.etiquetas.includes(e)) r.etiquetas = r.etiquetas.filter((x) => x !== e);
        else if (r.etiquetas.length < 5) r.etiquetas.push(e);
        else mkDicho("Cinco etiquetas como mucho");
      }, (e) => r.etiquetas.includes(e));
    }
    if (p.tipo === "cancion") {
      caja.append(mkEl("p", "mk-tenue", p.mood ? `¿Acertó el mood? (${p.mood})` : "¿Acertó el mood?"));
      grupo("mk-ev-mood", [["ok", "Sí"], ["reves", "Era al revés"]], (v) => { r.mood = r.mood === v ? null : v; }, (v) => r.mood === v);
    }
  }
  const mandar = async (saltada) => {
    mkToque();
    guardar.disabled = saltar.disabled = true;
    const cuerpo = { id: p.id, luego: true, saltada, tarda: Math.round(performance.now() - vista), cambialo: false,
                     estrellas: saltada ? null : r.estrellas, etiquetas: saltada ? [] : r.etiquetas, mood: saltada ? null : r.mood };
    if (!saltada && r.opcion !== null) cuerpo.opcion = r.opcion;
    if (!saltada && r.valor !== null) cuerpo.valor = r.valor;
    try {
      const data = await api("/api/milkilla", { respuesta: cuerpo });
      const texto = { ok: saltada ? "Descartada" : "Guardada", contestada: "Ya estaba contestada", caducada: "Ya no está" }[data.pregunta] || "Esta Milkilla no la admite";
      caja.classList.add("mk-juzgado", "mk-hecha");
      caja.querySelectorAll("button").forEach((b) => { b.disabled = true; });
      caja.querySelectorAll(".mk-fader").forEach((f) => f.setAttribute("aria-disabled", "true"));
      saltar.textContent = "";
      guardar.textContent = texto;
    } catch (err) {
      saltar.disabled = false;
      listo();
      mkDicho(err.message);
    }
  };
  guardar.type = saltar.type = "button";
  guardar.addEventListener("click", () => mandar(false));
  saltar.addEventListener("click", () => mandar(true));
  const pie = mkEl("div", "mk-ev-mood");
  pie.append(saltar, guardar);
  caja.append(pie);
  listo();
  return caja;
}
mk("#mk-pend-boton").addEventListener("click", () => { mkIr("pendientes"); mkPendLeer(); });
document.querySelectorAll("[data-mk-vista]").forEach((b) => b.addEventListener("click", () => mkIr(b.dataset.mkVista)));

/* ---- Efectos (0.106, Milkilla t143): un toque dura unos compases; con «Fijar» encendido, el que toques se queda.
   Tocar uno que ya está fijo lo quita. Sin la clave "efectos" en /estado, la sección no aparece. ---- */
const MK_FX = { onda: "Onda", caleido: "Caleido", infinito: "Infinito", mosaico: "Mosaico", rebanadas: "Rebanadas",
  remolino: "Remolino", rasgado: "Rasgado", lente: "Lente", flor: "Flor", torsion: "Torsión", derretir: "Derretir" };
let mkFxFijar = false;
let mkFxFirma = "";

function mkEfectos(data) {
  const lista = Array.isArray(data.efectos) ? data.efectos.filter((e) => Object.prototype.hasOwnProperty.call(MK_FX, e)) : [];
  const fijos = Array.isArray(data.efectosFijos) ? data.efectosFijos : [];
  mk("#mk-efectos").hidden = !lista.length;
  if (!lista.length) { mkFxFirma = ""; return; }
  const firma = `${lista.join(",")}|${fijos.join(",")}|${mkFxFijar}`;
  if (firma === mkFxFirma) return;  // sin cambios no se repinta: un toque no se pierde a medias
  mkFxFirma = firma;
  const caja = mk("#mk-fx-lista");
  caja.textContent = "";
  lista.forEach((fx) => {
    const b = mkEl("button", "", MK_FX[fx]);
    b.type = "button";
    b.dataset.fx = fx;
    b.setAttribute("aria-pressed", fijos.includes(fx) ? "true" : "false");
    caja.appendChild(b);
  });
  mk("#mk-fx-fijar").setAttribute("aria-pressed", mkFxFijar ? "true" : "false");
  mk("#mk-fx-ayuda").textContent = mkFxFijar
    ? "Fijar encendido: el que toques se queda. Toca uno fijo para quitarlo."
    : fijos.length ? "Un toque dura unos compases. Toca uno fijo para quitarlo."
    : "Un toque dura unos compases. Con «Fijar», se quedan.";
  mk("#mk-fx-fuera").hidden = !fijos.length;
}

async function mkEfecto(cuerpo) {
  mkToque();
  try {
    const data = await api("/api/milkilla", { efecto: cuerpo });
    mkDicho(data.detail || "Hecho");
    if (Array.isArray(data.efectosFijos)) {
      mkAhora.efectosFijos = data.efectosFijos;
      mkEfectos(mkAhora);
    }
  } catch (err) {
    mkDicho(err.message);
    say(err.message);
  }
}

mk("#mk-fx-lista").addEventListener("click", (event) => {
  const b = event.target.closest("button[data-fx]");
  if (!b) return;
  mkEfecto(b.getAttribute("aria-pressed") === "true" ? { fx: b.dataset.fx, quita: true } : { fx: b.dataset.fx, fijar: mkFxFijar });
});
mk("#mk-fx-fijar").addEventListener("click", () => {
  mkFxFijar = !mkFxFijar;
  mkToque();
  mkEfectos(mkAhora);
});
mk("#mk-fx-fuera").addEventListener("click", () => mkEfecto({ fuera: true }));

/* ---- «Acaba de pasar»: los eventos de /estado (t141). Sin la clave "eventos", la sección no aparece. ---- */
function mkEstrellasPintar(botones, n) {
  botones.forEach((b, i) => b.classList.toggle("on", typeof n === "number" && i < n));
}

function mkEventos(data) {
  const hay = Array.isArray(data.eventos);
  mk("#mk-eventos").hidden = !hay;
  if (!hay) return;
  const firma = JSON.stringify([data.eventos, mkJuicios]);
  const lista = mk("#mk-ev-lista");
  if (lista.dataset.firma === firma) return;  // nada cambió: no se repinta (no se pierde un toque a medias)
  const quieta = JSON.stringify([data.eventos.map((e) => [e.id, e.juicio]), mkJuicios]);
  if (lista.dataset.quieta === quieta) {      // solo corrió el tiempo: se actualiza «hace X s» sin rehacer los botones
    data.eventos.forEach((e, i) => { const c = lista.children[i] && lista.children[i].querySelector(".mk-ev-cuando"); if (c) c.textContent = e.sonando ? "sonando" : mkHace(e.hace); });
    lista.dataset.firma = firma;
    return;
  }
  const ids = data.eventos.map((e) => String(e.id));
  const antes = [...lista.children].map((c) => c.dataset.id);
  const cambian = antes.length > 0 && ids.join("|") !== antes.join("|");
  if (cambian && mkDedoPuesto()) return;  // con el dedo puesto no se mueve la lista: en la próxima consulta
  // Si la lista ya sube por encima de lo que se ve, lo que se está mirando se queda en su sitio.
  const borde = mkRollo.getBoundingClientRect().top + mk(".mk-cab-fija").offsetHeight;
  const ancla = cambian && lista.getBoundingClientRect().top < borde
    ? [...lista.children].find((c) => ids.includes(c.dataset.id) && c.getBoundingClientRect().bottom > borde) : null;
  const anclaId = ancla ? ancla.dataset.id : null;
  const anclaY = ancla ? ancla.getBoundingClientRect().top : 0;
  lista.dataset.firma = firma;
  lista.dataset.quieta = quieta;
  lista.textContent = "";
  data.eventos.forEach((e) => {
    const juicio = mkJuicios[e.id] !== undefined ? mkJuicios[e.id] : e.juicio;
    const caja = mkEl("article", "mk-ev" + (juicio !== null && juicio !== undefined ? " mk-juzgado" : ""));
    caja.dataset.id = String(e.id);
    const cab = mkEl("div");
    const tipo = mkEl("span", "mk-tipo", e.titulo);
    tipo.dataset.tipo = e.tipo;
    cab.append(tipo, " ", mkEl("span", "mk-tenue mk-ev-cuando", e.sonando ? "sonando" : mkHace(e.hace)));
    caja.append(cab, mkEl("div", "mk-ev-texto", e.texto));
    if (e.tipo === "mood") {
      const fila = mkEl("div", "mk-ev-mood");
      [["ok", "Acertó"], ["reves", "Era al revés"]].forEach(([valor, texto]) => {
        const b = mkEl("button", juicio === valor ? "on" : "", texto);
        b.type = "button";
        b.addEventListener("click", () => mkJuzgar(e, { mood: valor }));
        fila.append(b);
      });
      caja.append(fila);
    } else {
      const fila = mkEl("div", "mk-ev-fila");
      const molde = mk("[data-h-estrella]");
      for (let n = 1; n <= 5; n += 1) {
        const b = molde.cloneNode(true);
        b.removeAttribute("data-h-estrella");
        b.dataset.evEstrella = String(n);
        b.classList.toggle("on", typeof juicio === "number" && n <= juicio);
        b.addEventListener("click", () => mkJuzgar(e, { estrellas: n, etiquetas: [], nota: "", cambialo: false }));
        fila.append(b);
      }
      const lapiz = mk("#mk-ir-nota svg").cloneNode(true);
      const abrir = mkEl("button", "mk-icono");
      abrir.type = "button";
      abrir.setAttribute("aria-label", "Añadir etiquetas o nota a este evento");
      abrir.append(lapiz);
      abrir.addEventListener("click", () => mkHojaAbrir(e));
      fila.append(abrir);
      caja.append(fila);
    }
    lista.append(caja);
  });
  if (!cambian) return;
  const misma = anclaId === null ? null : [...lista.children].find((c) => c.dataset.id === anclaId);
  if (misma) mkRollo.scrollTop += misma.getBoundingClientRect().top - anclaY;
  if (!misma || Math.abs(misma.getBoundingClientRect().top - anclaY) > 2) mkGuarda.eventos = performance.now() + MK_GUARDA;
}

async function mkJuzgar(e, juicio) {
  mkToque();
  const visto = performance.now();
  try {
    const data = await api("/api/milkilla", { evento: { id: e.id, tarda: Math.round(mkRed + performance.now() - visto), ...juicio } });
    if (data.evento === "ok") {
      mkJuicios[e.id] = juicio.mood || juicio.estrellas;
      mkDicho(data.detail || "Guardado");
    } else {
      mkDicho(data.evento === "sin_ruta" ? "Esta Milkilla no admite juicios" : "Ese evento ya no está");
      mkJuicios[e.id] = undefined;
    }
    mkEventos(mkAhora);
    return data.evento === "ok";
  } catch (err) {
    mkDicho(err.message);
    say(err.message);
    return false;
  }
}

/* ---- Juzgar un evento (la hoja): estrellas grandes, etiquetas, nota y «Cámbialo» ---- */
const mkH = { evento: null, estrellas: null, etiquetas: new Set() };
const mkHEstrellas = document.querySelectorAll("[data-h-estrella]");

function mkHojaPintar() {
  mkEstrellasPintar(mkHEstrellas, mkH.estrellas);
  mk("#mk-h-estrellas").classList.toggle("mk-bien", mkH.estrellas !== null && mkH.estrellas >= 3);
  mk("#mk-h-cambialo").hidden = !(mkH.estrellas === 1 || mkH.estrellas === 2);
  mk("#mk-h-enviar").disabled = mkH.estrellas === null;
}

function mkHojaAbrir(e) {
  Object.assign(mkH, { evento: e, estrellas: typeof mkJuicios[e.id] === "number" ? mkJuicios[e.id] : (typeof e.juicio === "number" ? e.juicio : null) });
  mkH.etiquetas = new Set();
  mk("#mk-h-tipo").textContent = e.titulo;
  mk("#mk-h-tipo").dataset.tipo = e.tipo;
  mk("#mk-h-cuando").textContent = mkHace(e.hace) + (e.sonando ? " · sigue sonando" : "");
  mk("#mk-h-pregunta").textContent = e.pregunta || e.texto;
  mk("#mk-h-nota").value = "";
  const caja = mk("#mk-h-etiquetas");
  caja.textContent = "";
  mk("#mk-h-porque").hidden = !e.etiquetas.length;
  e.etiquetas.forEach((nombre) => {
    const b = mkEl("button", "", nombre);
    b.type = "button";
    b.setAttribute("aria-pressed", "false");
    b.addEventListener("click", () => {
      if (!mkH.etiquetas.has(nombre) && mkH.etiquetas.size >= 5) { mkDicho("Cinco etiquetas como mucho"); return; }
      if (mkH.etiquetas.has(nombre)) mkH.etiquetas.delete(nombre); else mkH.etiquetas.add(nombre);
      b.setAttribute("aria-pressed", mkH.etiquetas.has(nombre) ? "true" : "false");
    });
    caja.append(b);
  });
  mkHojaPintar();
  mkIr("hoja");
}

mkHEstrellas.forEach((b) => b.addEventListener("click", () => { mkH.estrellas = Number(b.dataset.hEstrella); mkHojaPintar(); }));
async function mkHojaEnviar(cambialo) {
  if (!mkH.evento || mkH.estrellas === null) return;
  const ok = await mkJuzgar(mkH.evento, { estrellas: mkH.estrellas, etiquetas: [...mkH.etiquetas], nota: mk("#mk-h-nota").value.trim(), cambialo });
  if (ok || !mkAhora.eventos || !mkAhora.eventos.some((e) => e.id === mkH.evento.id)) mkIr("directo");
}
mk("#mk-h-enviar").addEventListener("click", () => mkHojaEnviar(false));
mk("#mk-h-cambialo").addEventListener("click", () => mkHojaEnviar(true));
mk("#mk-h-cerrar").addEventListener("click", () => mkIr("directo"));
document.querySelectorAll(".mk-volver").forEach((b) => b.addEventListener("click", () => mkIr("directo")));

/* ---- Nota para Claude. Ninguna nota se pierde: si Milkilla (o el PC) no contesta, se queda en este móvil
   como «pendiente» y se reenvía sola cuando vuelve. Cada nota lleva su uid: no se duplica. ---- */
const mkN = { sobre: "momento", atajos: [] };

function mkSobrePintar() {
  const ultimo = Array.isArray(mkAhora.eventos) && mkAhora.eventos[0];
  const detalle = {
    momento: "ahora mismo",
    evento: ultimo ? `${ultimo.titulo} · ${ultimo.sonando ? "sonando" : mkHace(ultimo.hace)}` : "no hay ninguno",
    cancion: mkAhora.cancion || "—",
    sesion: mkAhora.sesion && mkAhora.sesion.desde ? `desde las ${mkAhora.sesion.desde}` : "entera",
  };
  if (mkN.sobre === "evento" && !ultimo) mkN.sobre = "momento";
  document.querySelectorAll("[data-sobre]").forEach((b) => {
    b.setAttribute("aria-pressed", b.dataset.sobre === mkN.sobre ? "true" : "false");
    b.disabled = b.dataset.sobre === "evento" && !ultimo;
    b.lastElementChild.textContent = detalle[b.dataset.sobre];
  });
}

function mkNotasPintar(deMilkilla) {
  const pendientes = mkGuardado(MK_NOTAS, []);
  const sesion = (mkAhora.sesion && mkAhora.sesion.id) || "";
  const mias = pendientes.filter((n) => n.pendiente || !sesion || !n.sesion || n.sesion === sesion);
  const lista = mk("#mk-n-lista");
  lista.textContent = "";
  const filas = (deMilkilla || mias.filter((n) => !n.pendiente).map((n) => ({ hora: n.hora, sobre: n.sobre, cancion: n.cancion, texto: n.texto })))
    .concat(mias.filter((n) => n.pendiente).map((n) => ({ hora: n.hora, sobre: n.sobre, cancion: n.cancion, texto: n.texto, pendiente: true })));
  mk("#mk-n-titulo").textContent = `Notas de esta sesión (${filas.length})`;
  filas.slice().reverse().forEach((n) => {
    const caja = mkEl("div", "mk-nota" + (n.pendiente ? " mk-pendiente" : ""));
    caja.append(mkEl("div", "mk-tenue", [n.hora, n.sobre, n.cancion, n.pendiente ? "pendiente" : ""].filter(Boolean).join(" · ")), mkEl("div", "", n.texto));
    lista.append(caja);
  });
}

async function mkNotasLeer() {
  mkNotasPintar();
  try {
    const data = await api("/api/milkilla", { pide: "notas" });
    if (Array.isArray(data.notas)) mkNotasPintar(data.notas);  // si Milkilla no tiene /notas, se quedan las de este móvil
  } catch (_err) { /* se quedan las de este móvil */ }
}

/* Manda una nota guardada. Devuelve true si ya no hay que reintentarla. */
async function mkNotaMandar(n) {
  let data;
  try {
    data = await api("/api/milkilla", { nota_claude: { uid: n.uid, texto: n.texto, sobre: n.sobre, evento: n.evento, atajos: n.atajos, hace: Math.max(0, Date.now() - n.t) } });
  } catch (err) {
    if (/Sin conexión|tarda demasiado|no está abierta/.test(err.message)) return false;  // el PC o Milkilla no contestan: se reintenta
    n.error = err.message;  // no la entiende: reintentar no lo arregla, pero el texto no se borra
    return true;
  }
  return !data.pendiente;
}

let mkMandando = false;
async function mkPendientes() {
  if (mkMandando) return;
  mkMandando = true;
  try {
    const notas = mkGuardado(MK_NOTAS, []);
    for (const n of notas.filter((x) => x.pendiente && !x.error)) {
      if (!(await mkNotaMandar(n))) break;
      n.pendiente = !!n.error;
      mkGuardar(MK_NOTAS, mkGuardado(MK_NOTAS, []).map((x) => (x.uid === n.uid ? n : x)));
    }
    const rep = mkGuardado(MK_REPORTE, null);
    if (rep && rep.pendiente && await mkReporteMandar(rep)) mkGuardar(MK_REPORTE, { ...rep, pendiente: false });
  } finally {
    mkMandando = false;
  }
  if (mkPantalla === "nota") mkNotasLeer();
}

mk("#mk-ir-nota").addEventListener("click", () => { mkIr("nota"); mkSobrePintar(); mkNotasLeer(); });
document.querySelectorAll("[data-sobre]").forEach((b) => b.addEventListener("click", () => { mkN.sobre = b.dataset.sobre; mkSobrePintar(); }));
document.querySelectorAll("[data-atajo]").forEach((b) => b.addEventListener("click", () => {
  const caja = mk("#mk-n-texto");
  const texto = b.dataset.atajo + ".";
  if ((caja.value + " " + texto).trim().length > 1000) { mkDicho("No cabe: 1000 caracteres como mucho"); return; }
  caja.value = (caja.value.trim() ? caja.value.trimEnd() + " " : "") + texto;
  if (!mkN.atajos.includes(b.dataset.atajo)) mkN.atajos.push(b.dataset.atajo);
  caja.dispatchEvent(new Event("input"));
}));
mk("#mk-n-texto").addEventListener("input", () => { mk("#mk-n-cuenta").textContent = `${mk("#mk-n-texto").value.length} / 1000`; });
mk("#mk-n-guardar").addEventListener("click", async () => {
  const caja = mk("#mk-n-texto");
  const texto = caja.value.trim();
  if (!texto) { mkDicho("Escribe algo en la nota"); return; }
  mkToque();
  const ahora = new Date();
  const ultimo = Array.isArray(mkAhora.eventos) && mkAhora.eventos[0];
  const nota = { uid: mkUid(), texto, sobre: mkN.sobre, evento: mkN.sobre === "evento" && ultimo ? ultimo.id : null,
                 atajos: mkN.atajos.filter((a) => texto.includes(a)).slice(0, 6), t: Date.now(), pendiente: true,
                 hora: `${String(ahora.getHours()).padStart(2, "0")}:${String(ahora.getMinutes()).padStart(2, "0")}`,
                 cancion: mkAhora.cancion || "", sesion: (mkAhora.sesion && mkAhora.sesion.id) || "" };
  mkGuardar(MK_NOTAS, mkGuardado(MK_NOTAS, []).concat(nota).slice(-60));  // primero al móvil; luego se intenta mandar
  caja.value = "";
  mkN.atajos = [];
  caja.dispatchEvent(new Event("input"));
  mkNotasPintar();
  const llego = await mkNotaMandar(nota);
  nota.pendiente = !llego || !!nota.error;
  mkGuardar(MK_NOTAS, mkGuardado(MK_NOTAS, []).map((x) => (x.uid === nota.uid ? nota : x)));
  mkDicho(nota.error ? nota.error : llego ? "Guardado" : "Pendiente: se enviará cuando Milkilla responda");
  mkNotasLeer();
});

/* ---- Reporte de sesión ---- */
const mkR = { estrellas: null };
const mkREstrellas = document.querySelectorAll("[data-r-estrella]");

function mkResumenPintar(r) {
  mk("#mk-r-resumen-caja").hidden = !r;
  const caja = mk("#mk-r-resumen");
  caja.textContent = "";
  if (!r) return;
  const par = (p, a, b, sep) => (p ? `${p[a]}${sep}${p[b]}` : null);
  [[par(r.votos, "si", "no", " · "), "me gusta · no me gusta"], [par(r.rutas, "si", "total", " / "), "rutas con «sí»"],
   [par(r.partir, "si", "total", " / "), "«partir» con «sí»"], [par(r.cargas, "tapadas", "total", " / "), "parones tapados"],
   [r.emergencias, "pasos de emergencia (REC)"], [r.notas, "notas tuyas"]].forEach(([valor, rotulo]) => {
    if (valor === null || valor === undefined) return;
    const celda = mkEl("div");
    celda.append(mkEl("b", "", String(valor)), mkEl("span", "mk-tenue", rotulo));
    caja.append(celda);
  });
  const horas = [r.desde, r.hasta].filter(Boolean).join("–");
  mk("#mk-r-fecha").textContent = [horas, r.minutos ? `${Math.floor(r.minutos / 60)} h ${r.minutos % 60} min` : ""].filter(Boolean).join(" · ") || mk("#mk-r-fecha").textContent;
}

async function mkReporteMandar(rep) {
  let data;
  try {
    data = await api("/api/milkilla", { reporte_sesion: { uid: rep.uid, estrellas: rep.estrellas, mejor: rep.mejor, peor: rep.peor, probar: rep.probar, nota: rep.nota } });
  } catch (err) {
    if (/Sin conexión|tarda demasiado|no está abierta/.test(err.message)) return false;
    mkDicho(err.message);
    say(err.message);
    return true;
  }
  return !data.pendiente;
}

mk("#mk-ir-reporte").addEventListener("click", async () => {
  mkIr("reporte");
  const hoy = new Date();
  mk("#mk-r-fecha").textContent = `${String(hoy.getDate()).padStart(2, "0")}-${String(hoy.getMonth() + 1).padStart(2, "0")}` +
    (mkAhora.sesion && mkAhora.sesion.desde ? ` · desde las ${mkAhora.sesion.desde}` : "");
  mkResumenPintar(null);
  try {
    const data = await api("/api/milkilla", { pide: "resumen" });
    if (data.resumen) mkResumenPintar(data.resumen);  // sin /resumen (Milkilla anterior), el reporte sale sin ese bloque
  } catch (_err) { /* sin resumen */ }
});
mkREstrellas.forEach((b) => b.addEventListener("click", () => { mkR.estrellas = Number(b.dataset.rEstrella); mkEstrellasPintar(mkREstrellas, mkR.estrellas); }));
document.querySelectorAll("[data-tema]").forEach((b) => b.addEventListener("click", () => {
  b.setAttribute("aria-pressed", b.getAttribute("aria-pressed") === "true" ? "false" : "true");
}));
mk("#mk-r-enviar").addEventListener("click", async () => {
  if (mkR.estrellas === null) { mkDicho("Pon las estrellas de la sesión"); return; }
  mkToque();
  const temas = (id) => [...document.querySelectorAll(`${id} [aria-pressed="true"]`)].map((b) => b.dataset.tema);
  const rep = { uid: mkUid(), estrellas: mkR.estrellas, mejor: temas("#mk-r-mejor"), peor: temas("#mk-r-peor"),
                probar: mk("#mk-r-probar").value.trim(), nota: mk("#mk-r-nota").value.trim(), pendiente: true };
  mkGuardar(MK_REPORTE, rep);
  const llego = await mkReporteMandar(rep);
  mkGuardar(MK_REPORTE, { ...rep, pendiente: !llego });
  if (llego && !mk("#mk-dicho").textContent) mkDicho("Guardado");
  if (!llego) mkDicho("Pendiente: se enviará cuando Milkilla responda");
});

/* ---- 0.104: Milkilla pregunta (t141 o posterior) ----
   /estado trae "pregunta" (null o una pregunta). Si no trae esa clave (Milkilla anterior), ni tarjeta ni interruptor.
   Se elige (estrellas, etiquetas, mood) y la respuesta sale sola MK_P_ESPERA ms después del último toque,
   o al momento con «Enviar», «Cámbialo» o «Saltar». Una pregunta, una respuesta. */
const MK_P_ESPERA = 4000;
const mkP = {
  actual: null,      // la pregunta que se ve
  llegada: 0,        // cuándo se vio por primera vez (performance.now)
  total: 0,          // ms de vida que le quedaban al llegar: el largo de la barra
  caducaEn: 0,
  estrellas: null,
  opcion: null,      // 0.107: la elegida en una pregunta con opciones
  valor: null,       // 0.114: dónde está el deslizador de la pregunta
  etiquetas: new Set(),
  mood: null,
  toque: 0,          // último toque: de ahí sale «tarda»
  enviarEn: 0,       // 0 = nada elegido todavía
  hechas: new Set(), // ids ya contestados o caducados: Milkilla puede seguir mandándolos un momento
  sinRutas: false,   // Milkilla contestó «no está» a /respuesta o /preguntas
  version: undefined,
  tic: 0,
};
const mkPCaja = document.querySelector("#mk-pregunta");
const mkPModos = document.querySelectorAll("[data-preguntas]");

function mkPreguntas(data) {
  if (data.version !== mkP.version) {  // otra Milkilla (o se cerró): se vuelve a mirar si tiene preguntas
    mkP.version = data.version;
    mkP.sinRutas = false;
  }
  const hay = !mkP.sinRutas && Object.prototype.hasOwnProperty.call(data, "pregunta");
  mkAjustes(hay);
  if (hay) {
    mkPModos.forEach((button) => {
      const mio = button.dataset.preguntas === data.preguntas;
      button.classList.toggle("on", mio);
      button.setAttribute("aria-pressed", mio ? "true" : "false");
      if (button.dataset.preguntas === "silencio") {
        const min = Math.ceil((Number(data.silencioQueda) || 0) / 60);
        button.textContent = mio && min > 0 ? `Silencio · ${min} min` : "Silencio 10 min";
      }
    });
  }
  const p = hay ? data.pregunta : null;
  if (!p || data.preguntas === "no" || data.preguntas === "silencio") {
    if (mkP.actual) mkPQuitar();  // Milkilla ya no la ofrece (caducó o se apagaron las preguntas)
    return;
  }
  if (mkP.hechas.has(String(p.id))) return;
  if (mkP.actual && String(mkP.actual.id) === String(p.id)) {
    // Misma pregunta: solo se ajusta lo que le queda, y nunca para alargarlo.
    mkP.caducaEn = Math.min(mkP.caducaEn, performance.now() + p.caduca * 1000);
    mkPImagenes(p);   // una imagen puede llegar unos segundos después
    return;
  }
  if (mkDedoPuesto()) return;  // con el dedo puesto no aparece ni cambia: sale en la próxima consulta
  if (mkP.actual && mkP.enviarEn) mkPEnviar({});  // llega otra: lo elegido en la anterior no se pierde
  mkPMostrar(p);
}

function mkPImagenes(p) {   // con previsualizaciones sobran las miniaturas: no caben las dos en un móvil
  const muestras = p.muestras && p.muestras.length ? p.muestras : null;
  mkMinis(document.querySelector("#mk-p-minis"), muestras ? null : p.minis);
  mkMuestras(document.querySelector("#mk-p-muestras"), muestras);
}

function mkPMostrar(p) {
  const ahora = performance.now();
  Object.assign(mkP, { actual: p, llegada: ahora, total: p.caduca * 1000, caducaEn: ahora + p.caduca * 1000,
                       estrellas: null, opcion: null, valor: null, mood: null, toque: ahora, enviarEn: 0 });
  mkP.etiquetas = new Set();
  document.querySelector("#mk-p-texto").textContent = p.texto;
  document.querySelector("#mk-p-sobre").textContent = p.sobre || "";
  document.querySelector("#mk-p-minis").textContent = "";
  document.querySelector("#mk-p-muestras").textContent = "";
  mkPImagenes(p);
  const caja = document.querySelector("#mk-p-etiquetas");
  caja.textContent = "";
  (p.etiquetas || []).forEach((nombre) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = nombre;
    button.setAttribute("aria-pressed", "false");
    button.addEventListener("click", () => {
      if (!mkP.etiquetas.has(nombre) && mkP.etiquetas.size >= 5) { say("Cinco etiquetas como mucho"); return; }
      if (mkP.etiquetas.has(nombre)) mkP.etiquetas.delete(nombre); else mkP.etiquetas.add(nombre);
      button.classList.toggle("on", mkP.etiquetas.has(nombre));
      button.setAttribute("aria-pressed", mkP.etiquetas.has(nombre) ? "true" : "false");
      mkPToque();
    });
    caja.appendChild(button);
  });
  document.querySelector("#mk-p-estrellas").hidden = p.tipo === "opcion" || p.tipo === "deslizador";
  const hueco = document.querySelector("#mk-p-fader");
  hueco.textContent = "";
  if (p.tipo === "deslizador") {
    // Se mueve de verdad mientras se contesta. No sale sola a los 4 s: «Así», o justo antes de caducar si se movió.
    const lados = mkEl("div", "mk-linea");
    lados.append(mkEl("span", "", p.fader.menos), mkEl("span", "", p.fader.mas));
    hueco.append(lados, mkFaderFila({ id: p.fader.id, nombre: "", neutro: p.fader.neutro }, (v) => {
      mkP.valor = v;
      mkP.toque = performance.now();
      mkP.enviarEn = Infinity;
    }));
    hueco.querySelector(".mk-fader").setAttribute("aria-label", p.texto);
    mkFaderLlega(p.fader.id, p.fader.v);
    mkFaderPinta(p.fader.id);
    mkP.valor = mkFaderDe(p.fader.id).v;
  }
  const opciones = document.querySelector("#mk-p-opciones");
  opciones.textContent = "";
  (p.tipo === "opcion" ? p.opciones || [] : []).forEach((nombre) => {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = nombre;
    button.addEventListener("click", () => {
      mkP.opcion = mkP.opcion === nombre ? null : nombre;
      mkPToque();
    });
    opciones.appendChild(button);
  });
  document.querySelector("#mk-p-mood").hidden = p.tipo !== "cancion";
  document.querySelector("#mk-p-mood-texto").textContent = p.mood ? `¿Acertó el mood? (${p.mood})` : "¿Acertó el mood?";
  mkPPintar();
  mkPCaja.classList.toggle("mk-con-cambialo", !!p.cambialo);
  mkPCaja.classList.toggle("mk-con-minis", !!((p.minis && p.minis.length) || (p.muestras && p.muestras.length)));
  mkPCaja.style.transform = mkPCaja.style.transition = "";
  mkPCaja.hidden = true;   // aunque ya hubiera otra: vuelve a aparecer poco a poco
  void mkPCaja.offsetHeight;
  mkPCaja.hidden = false;
  mkPCaja.scrollTop = 0;
  mkGuarda.pregunta = performance.now() + MK_GUARDA;
  try { if (navigator.vibrate) navigator.vibrate([70, 90, 70]); } catch (_err) { /* sin vibración */ }
  window.clearInterval(mkP.tic);
  mkP.tic = window.setInterval(mkPTic, 250);
  mkPTic();
}

function mkPPintar() {
  document.querySelectorAll("[data-estrella]").forEach((button) => {
    button.classList.toggle("on", mkP.estrellas !== null && Number(button.dataset.estrella) <= mkP.estrellas);
  });
  document.querySelectorAll("[data-p-mood]").forEach((button) => {
    button.classList.toggle("on", button.dataset.pMood === mkP.mood);
    button.setAttribute("aria-pressed", button.dataset.pMood === mkP.mood ? "true" : "false");
  });
  document.querySelectorAll("#mk-p-opciones button").forEach((button) => {
    const mia = button.textContent === mkP.opcion;
    button.classList.toggle("on", mia);
    button.setAttribute("aria-pressed", mia ? "true" : "false");
  });
  const p = mkP.actual;
  document.querySelector("#mk-p-cambialo").hidden = !(p && p.cambialo && (mkP.estrellas === 1 || mkP.estrellas === 2));
  document.querySelector("#mk-p-enviar").hidden = !mkP.enviarEn && !(p && p.tipo === "deslizador");
  if (p && p.tipo === "deslizador") document.querySelector("#mk-p-enviar").textContent = "Así";
}

function mkPToque() {
  mkP.toque = performance.now();
  const algo = mkP.estrellas !== null || mkP.etiquetas.size > 0 || mkP.mood !== null || mkP.opcion !== null;
  mkP.enviarEn = algo ? mkP.toque + MK_P_ESPERA : 0;
  mkPPintar();
  mkPTic();
}

function mkPTic() {
  const p = mkP.actual;
  if (!p) return;
  const ahora = performance.now();
  const queda = mkP.caducaEn - ahora;
  document.querySelector("#mk-p-queda").style.width = `${Math.max(0, Math.min(100, (queda / mkP.total) * 100))}%`;
  const hace = Math.round(p.hace + (ahora - mkP.llegada) / 1000);
  document.querySelector("#mk-p-hace").textContent = hace < 90 ? `hace ${hace} s` : `hace ${Math.round(hace / 60)} min`;
  if (mkP.enviarEn) {
    // Si caduca antes de que acabe la espera, se manda un poco antes de caducar.
    const en = Math.min(mkP.enviarEn, mkP.caducaEn - 800) - ahora;
    if (en <= 0) { mkPEnviar({}); return; }
    if (p.tipo !== "deslizador") document.querySelector("#mk-p-enviar").textContent = `Enviar (${Math.ceil(en / 1000)})`;
  }
  if (queda <= 0) {
    mkP.hechas.add(String(p.id));
    mkPQuitar();
  }
}

function mkPQuitar() {
  window.clearInterval(mkP.tic);
  mkP.tic = 0;
  if (mkArrastre && mkPCaja.contains(mkArrastre)) mkArrastre.dispatchEvent(new Event("lostpointercapture"));  // el dedo seguía puesto: se da por soltado
  mkP.actual = null;
  mkP.enviarEn = 0;
  mkPBaja.y = null;
  mkPCaja.style.transform = "";
  mkAgrandaFuera();
  if (mkPCaja.hidden) return;
  const y = mkPCaja.getBoundingClientRect().top;
  const rollo = mkRollo.scrollTop;
  mkPCaja.hidden = true;
  mkGuarda.rollo = performance.now() + MK_GUARDA;  // lo que estaba tapado, un momento sin hacer caso
  mkGuarda.desdeY = mkRollo.scrollTop === rollo ? y : 0;
}

async function mkPEnviar(extra) {
  const p = mkP.actual;
  if (!p) return;
  const cuerpo = { id: p.id, estrellas: mkP.estrellas, saltada: false, etiquetas: [...mkP.etiquetas], mood: mkP.mood,
                   tarda: Math.max(0, Math.round(mkP.toque - mkP.llegada)), cambialo: false, ...extra };
  if (cuerpo.saltada) Object.assign(cuerpo, { estrellas: null, etiquetas: [], mood: null, cambialo: false });
  if (p.tipo === "opcion" && !cuerpo.saltada) cuerpo.opcion = mkP.opcion;
  if (p.tipo === "deslizador" && !cuerpo.saltada) cuerpo.valor = mkP.valor;
  mkP.hechas.add(String(p.id));
  mkPQuitar();  // la tarjeta se va al momento; si caducó (404) o ya estaba contestada (409), no se dice nada
  const dicho = document.querySelector("#mk-dicho");
  try {
    const data = await api("/api/milkilla", { respuesta: cuerpo });
    if (data.pregunta === "sin_ruta") {
      mkP.sinRutas = true;
      mkAjustes(false);
    } else if (data.pregunta === "ok") {
      mkDicho(data.detail || "Guardado");
    }
  } catch (err) {
    mkP.hechas.delete(String(p.id));  // no llegó al PC: si Milkilla sigue preguntándolo, vuelve a salir
    mkDicho(err.message);
    say(err.message);
  }
}

document.querySelectorAll("[data-estrella]").forEach((button) => button.addEventListener("click", () => {
  mkP.estrellas = Number(button.dataset.estrella);
  mkPToque();
}));
document.querySelectorAll("[data-p-mood]").forEach((button) => button.addEventListener("click", () => {
  mkP.mood = mkP.mood === button.dataset.pMood ? null : button.dataset.pMood;
  mkPToque();
}));
document.querySelector("#mk-p-enviar").addEventListener("click", () => { mkP.toque = performance.now(); mkPEnviar({}); });
document.querySelector("#mk-p-cambialo").addEventListener("click", () => { mkP.toque = performance.now(); mkPEnviar({ cambialo: true }); });
document.querySelector("#mk-p-saltar").addEventListener("click", () => { mkP.toque = performance.now(); mkPEnviar({ saltada: true }); });

/* 0.116: deslizar la tarjeta hacia abajo = «Saltar»: no contesta, y lo que estuviera marcado no se manda. Solo desde arriba del
   todo (si la tarjeta está deslizada por dentro, el gesto es el de siempre) y nunca moviendo su deslizador. */
const mkPBaja = { y: null, x: 0, cuando: 0, va: false, px: 0 };
function mkPVuelve() {
  mkPBaja.y = null;
  if (!mkPBaja.va) return;
  mkPBaja.va = false;
  mkPCaja.style.transition = "transform 0.18s ease-out";
  mkPCaja.style.transform = "";
}
mkPCaja.addEventListener("touchstart", (event) => {
  if (event.touches.length > 1) { mkPVuelve(); return; }
  if (!mkP.actual || performance.now() < mkGuarda.pregunta || mkPCaja.scrollTop > 0 || event.target.closest(".mk-fader")) { mkPBaja.y = null; return; }
  const t = event.touches[0];
  Object.assign(mkPBaja, { y: t.clientY, x: t.clientX, cuando: event.timeStamp, va: false, px: 0 });
  mkPCaja.style.transition = "none";
}, { passive: true });
mkPCaja.addEventListener("touchmove", (event) => {
  if (mkPBaja.y === null) return;
  const t = event.touches[0];
  const dy = t.clientY - mkPBaja.y;
  if (!mkPBaja.va) {
    if (Math.abs(dy) < 8 && Math.abs(t.clientX - mkPBaja.x) < 8) return;
    if (dy < 8 || Math.abs(t.clientX - mkPBaja.x) > dy) { mkPBaja.y = null; return; }   // hacia arriba o de lado: no es esto
    mkPBaja.va = true;
  }
  if (event.cancelable) event.preventDefault();   // ni desliza la página ni acaba en un toque
  mkPBaja.px = Math.max(0, dy);
  mkPCaja.style.transform = `translateY(${mkPBaja.px}px)`;
}, { passive: false });
mkPCaja.addEventListener("touchend", (event) => {
  const { y, va, px, cuando } = mkPBaja;
  const rapido = px > 40 && px / (event.timeStamp - cuando) > 0.5;   // px por ms, a la hora del dedo: que el móvil vaya cargado no lo frena
  if (y === null || !va || (!rapido && px < Math.min(90, mkPCaja.offsetHeight / 4))) { mkPVuelve(); return; }
  mkPBaja.va = false;
  mkP.toque = performance.now();
  mkPEnviar({ saltada: true });
});
mkPCaja.addEventListener("touchcancel", mkPVuelve);

mkPModos.forEach((button) => button.addEventListener("click", async () => {
  try {
    const data = await api("/api/milkilla", { preguntas: button.dataset.preguntas });
    if (data.sin_ruta) {
      mkP.sinRutas = true;
      mkAjustes(false);
      mkPQuitar();
      return;
    }
    mkLeer();
  } catch (err) {
    mkDicho(err.message);
    say(err.message);
  }
}));

/* Pantalla encendida mientras la pastilla está abierta. navigator.wakeLock solo existe en un «contexto seguro»
   (https o el propio PC): con LaZoo por http en la Wi-Fi no está, y entonces esto no hace nada. */
let mkLuz = null;
async function mkDespierta(on) {
  try {
    if (!on) {
      const luz = mkLuz;
      mkLuz = null;
      if (luz) await luz.release();
      return;
    }
    if (mkLuz || !navigator.wakeLock || document.hidden) return;
    const luz = await navigator.wakeLock.request("screen");
    if (tab !== "milkilla") { luz.release(); return; }  // se cerró la pastilla mientras se pedía
    mkLuz = luz;
    luz.addEventListener("release", () => { if (mkLuz === luz) mkLuz = null; });
  } catch (_err) {
    mkLuz = null;  // el navegador o el ahorro de batería no lo dejan: la pantalla se apaga como siempre
  }
}
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && tab === "milkilla" && !app.hidden) mkDespierta(true);  // al volver, el sistema ya lo había soltado
});

/* Aprobación en el PC: la primera vez, el móvil espera a que lo acepten allí. */
const waitPanel = document.querySelector("#wait");
let waitTimer = 0;

function stopTimers() {
  window.clearInterval(poll);
  window.clearInterval(clipsTimer);
  window.clearInterval(caretTimer);
  try {  // 0.57: try también por showPin() al arrancar, antes de declarar pointerSocket
    if (pointerSocket) pointerSocket.close();
  } catch (_err) { /* ya cerrado o aún sin declarar */ }
}

/* 0.54: mientras espera, el móvil se ve DESCONECTADO y avisa arriba (y en la barra de
   notificaciones del teléfono con la APK; en el navegador, Notification si está permitido). */
const WAIT_LABEL = "Desconectado · falta aceptarlo en el PC";
const waitBanner = document.querySelector("#wait-banner");
let waitWhere = "en el aviso de Windows o en el icono de LaZoo de la bandeja";

function phoneNotify(on, title, text) {
  const appBridge = window.LaZooApp;
  try {
    if (appBridge && typeof appBridge.waitNote === "function") {
      if (on) appBridge.waitNote(title, text);
      else if (typeof appBridge.clearNote === "function") appBridge.clearNote();
      return "apk";
    }
  } catch (_err) { /* APK vieja sin avisos */ }
  if (!("Notification" in window) || !window.isSecureContext) return "banner";
  try {
    if (!on) {
      if (phoneNotify.last) phoneNotify.last.close();
      phoneNotify.last = null;
      return "web";
    }
    if (Notification.permission === "granted") {
      phoneNotify.last = new Notification(title, { body: text, tag: "lazo-espera", requireInteraction: true });
      return "web";
    }
    if (Notification.permission === "default") Notification.requestPermission().catch(() => {});
  } catch (_err) { /* sin avisos del navegador */ }
  return "banner";
}

function waitNotice(on, rejected) {
  if (!waitBanner) return;
  waitBanner.hidden = !on;
  if (!on) {
    if (waitNotice.shown) phoneNotify(false);
    waitNotice.shown = null;
    return;
  }
  const title = rejected ? "LaZoo: El PC rechazó este móvil" : "LaZoo: Valida este móvil en el PC";
  const text = rejected ? "Puedes volver a intentarlo dentro de 5 minutos." : `Acéptalo ${waitWhere}. Hasta entonces no está conectado.`;
  waitBanner.querySelector("strong").textContent = title.replace("LaZoo: ", "");
  waitBanner.querySelector("span").textContent = text;
  waitBanner.dataset.state = rejected ? "rechazado" : "pendiente";
  if (waitNotice.shown !== waitBanner.dataset.state) {
    waitNotice.shown = waitBanner.dataset.state;
    phoneNotify(true, title, text);
  }
}

function showWait(state) {
  const rejected = state === "rechazado";
  document.querySelector("#wait-title").textContent = rejected ? "El PC rechazó este dispositivo" : "Esperando aprobación en el PC…";
  document.querySelector("#wait-text").textContent = rejected
    ? "Puedes volver a intentarlo dentro de 5 minutos. Si fue un error, pide que lo acepten en el PC."
    : `En el PC sale un aviso para aceptar este móvil: ${waitWhere}.${pairing && pairing.fp ? ` Comprueba que la huella es ${pairing.fp}.` : ""} La clave de conexión solo llega al móvil cuando lo aceptas. Si nadie responde en 60 s, se rechaza.${conn.error && conn.phase.startsWith("espera") ? ` Último problema: ${conn.error}.` : ""}`;
  connStep(rejected ? "rechazado por el PC" : "esperando aprobación");
  waitPanel.dataset.state = rejected ? "rechazado" : "pendiente";
  setLink("off", rejected ? "Desconectado · rechazado por el PC" : WAIT_LABEL);
  say(rejected ? "El PC dijo que no" : "Acéptalo en el PC");
  waitNotice(true, rejected);
  pinPanel.hidden = true;
  app.hidden = true;
  dock.hidden = true;
  if (!waitPanel.hidden) return;
  waitPanel.hidden = false;
  stopTimers();
  window.clearInterval(waitTimer);
  waitTimer = window.setInterval(checkApproval, 1500);
}

/* Saludo de emparejamiento (protocol.py): QR o PIN solo identifican y piden permiso.
   La clave larga llega sellada con una clave del saludo, y solo tras aceptar en el PC. */
let pairing = null;
const X_BASE = (() => { const b = new Uint8Array(32); b[0] = 9; return b; })();

async function pairPost(path, body) {
  const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  return { res, data };
}

async function pairStart(mode, secretText) {
  const secret = mode === "qr" ? b64urlToBytes(secretText) : new TextEncoder().encode("pin:" + secretText);
  const priv = crypto.getRandomValues(new Uint8Array(32));
  const pub = x25519(priv, X_BASE);
  connStep(`saludo (${mode})`);
  let hello;
  try {
    hello = await pairPost("/api/pair/hello", { id: deviceId, mode, pub: bytesToB64url(pub) });
  } catch (_err) {
    connStep("saludo", "sin respuesta del PC");
    throw new Error("Paso 1 (saludo): el PC no contesta. ¿LaZoo abierto y misma Wi-Fi?");
  }
  if (hello.res.status === 404) {
    connStep("saludo", "404");
    throw new Error("El PC tiene un LaZoo antiguo (antes de 0.54): actualízalo");
  }
  if (!hello.res.ok) {
    connStep("saludo", hello.data.error || hello.res.status);
    throw new Error("Paso 1 (saludo): " + (hello.data.error || "el PC no contesta al emparejar"));
  }
  if (hello.data.version) { conn.pc = hello.data.version; conn.proto = hello.data.proto || PAGE_PROTO; }
  if (versionProblem()) throw new Error(versionProblem());
  const pcPub = b64urlToBytes(hello.data.pub || "");
  const shared = x25519(priv, pcPub);
  const hk = pairHandshakeKey(secret, mode, deviceId, pub, pcPub, shared);
  const proof = pairProof(hk, "movil");
  connStep("prueba QR/PIN");
  let claim;
  try {
    claim = await pairPost("/api/pair/claim", { sid: hello.data.sid, proof });
  } catch (_err) {
    connStep("prueba QR/PIN", "sin respuesta del PC");
    throw new Error("Paso 2 (QR/PIN): el PC no contesta");
  }
  if (!claim.res.ok) {
    connStep("prueba QR/PIN", claim.data.error || claim.res.status);
    throw new Error(claim.data.error || (mode === "pin" ? "PIN incorrecto" : "Ese QR ya no vale: escanea el de ahora"));
  }
  if (claim.data.proof !== pairProof(hk, "pc")) {
    connStep("prueba QR/PIN", "el PC no demostró conocer el QR/PIN");
    throw new Error("Ese PC no es el del QR/PIN. No sigo.");
  }
  if (claim.data.where) waitWhere = claim.data.where;
  pairing = { sid: hello.data.sid, proof, hk, fp: claim.data.fp || "" };
  return pairWait();
}

/* 0.56: una sola consulta de espera a la vez. Antes, con Wi-Fi lenta, dos consultas se
   cruzaban: la primera recibía la clave y la segunda (ya sin sesión en el PC) devolvía 401,
   y el móvil volvía al PIN justo después de entrar («hace un amago de entrar pero no»). */
let pairInFlight = null;
let pairFail = "";

function pairWait() {
  if (!pairInFlight) pairInFlight = pairWaitOnce().finally(() => { pairInFlight = null; });
  return pairInFlight;
}

async function pairWaitOnce() {
  const mine = pairing;
  if (!mine) return authKey ? "aprobado" : "pin";
  let got;
  try {
    got = await pairPost("/api/pair/wait", { sid: mine.sid, proof: mine.proof });
  } catch (_err) {
    connStep("espera de la clave", "sin respuesta del PC (corte o Wi-Fi)");
    return "error";
  }
  if (pairing !== mine) return authKey ? "aprobado" : "pendiente";  // ya lo resolvió otra consulta
  if (got.res.status === 401) {
    pairing = null;
    if (!authKey) pairFail = got.data.error || "La espera caducó: empareja otra vez";
    return authKey ? "aprobado" : "pin";
  }
  if (!got.res.ok) {
    connStep("espera de la clave", got.data.error || `error ${got.res.status} del PC`);
    return "error";
  }
  if (got.data.state === "aprobado" && got.data.box) {
    let key;
    try {
      key = openText(b64urlToBytes(got.data.box), deriveKey(mine.hk, "lazo/pair/box/1"));
      if (!key) throw new Error("vacía");
      b64urlToBytes(key);
    } catch (_err) {
      connStep("abrir la clave", "la clave llegó dañada");
      return "error";
    }
    pairing = null;
    connStep("clave recibida");
    setMasterKey(key);
    localStorage.setItem("lazo-key", key);
    await syncClock();
    return "aprobado";
  }
  return got.data.state || "pendiente";
}

function showPaired(state) {
  if (state === "aprobado") {
    waitPanel.hidden = true;
    waitNotice(false);
    say("Aceptado en el PC. Conectado y cifrado");
    enterApp();
  } else if (state === "pin") {
    showPin(pairFail);
    pairFail = "";
  } else {
    showWait(state === "rechazado" ? "rechazado" : "pendiente");
  }
}

async function approvalState() {
  try {
    const res = await lzFetch("/api/aprobacion", { method: "GET", headers: {} });
    if (res.status === 401) {
      const why = await res.json().catch(() => ({}));
      pairFail = why.error || "El PC ya no reconoce este móvil: vuelve a emparejar";
      connStep("aprobación", pairFail);
      forgetKey();
      return "pin";
    }
    const data = await readBody(res);
    return data.state || "pendiente";
  } catch (_err) {
    return "error";
  }
}

let approvalBusy = false;

async function checkApproval() {
  if (approvalBusy) return;  // 0.56: sin consultas solapadas
  approvalBusy = true;
  let state;
  try {
    state = pairing ? await pairWait() : await approvalState();
  } finally {
    approvalBusy = false;
  }
  if (state === "aprobado" && !app.hidden) {
    window.clearInterval(waitTimer);
    return;  // ya dentro
  }
  if (state === "aprobado") {
    window.clearInterval(waitTimer);
    waitPanel.hidden = true;
    waitNotice(false);
    enterApp();
  } else if (state === "pin") {
    window.clearInterval(waitTimer);
    waitPanel.hidden = true;
    waitNotice(false);
    showPin(pairFail);
    pairFail = "";
  } else if (state === "error") {
    showWait("pendiente");  // repinta el texto con el último problema y sigue intentando
  } else if (state === "rechazado" || state === "pendiente") {
    waitPanel.hidden = false;
    showWait(state);
  }
}

async function showApp() {
  const state = await approvalState();
  if (state === "pendiente" || state === "rechazado") {
    showWait(state);
    return;
  }
  enterApp();
}

document.querySelector("#wait-retry").addEventListener("click", checkApproval);

function enterApp() {
  connStep("conectado");
  conn.error = "";
  window.clearInterval(waitTimer);
  window.clearInterval(poll);  // 0.56: entrar dos veces no duplica los temporizadores
  window.clearInterval(clipsTimer);
  window.clearInterval(caretTimer);
  waitPanel.hidden = true;
  waitNotice(false);
  pinPanel.hidden = true;
  app.hidden = false;
  dock.hidden = false;
  setLink("on");
  openCube("mouse");
  if (visor.textContent === "Conectando…") say("Listo");
  refreshStatus();
  poll = window.setInterval(refreshStatus, 4000);
  syncClipboard();
  clipsTimer = window.setInterval(syncClipboard, 2500);
  caretTimer = window.setInterval(watchCaret, 700);
  connectPointer();
  loadWindows();
  pushMousePrefs();
  if (!localStorage.getItem("lazo-hint")) {
    localStorage.setItem("lazo-hint", "1");
    window.setTimeout(() => say("Mantén pulsada una pastilla y arrástrala para ordenar"), 900);
  }
}

async function refreshStatus() {
  if (document.hidden) return;
  try {
    const data = await api("/api/status", null, "GET");
    milkillaAbierta(data.milkilla);
    applyPlatform(data.platform);
    pcSeen(data);
    document.querySelectorAll("[data-cursor]").forEach((button) => {
      button.classList.toggle("on", button.dataset.cursor === data.cursor);
    });
    if (tab === "spotify" && data.spotify) setMediaTitle("sp", data.spotify);
    if (missedPolls >= 2) {
      setLink("on");
      say("LaZoo ha vuelto");
    }
    missedPolls = 0;
  } catch (_err) {
    if (pinPanel.hidden === false) return;
    missedPolls += 1;
    if (missedPolls === 2) {
      setLink("off", "LaZoo cerrado en el PC");
      say("LaZoo se ha cerrado en el PC");
    }
  }
}

function clipTime(at) {
  if (!at) return "";
  const d = new Date(at * 1000);
  const two = (n) => String(n).padStart(2, "0");
  return `${two(d.getDate())}/${two(d.getMonth() + 1)}/${two(d.getFullYear() % 100)} · ${two(d.getHours())}:${two(d.getMinutes())}`;
}

async function copyToPhone(text, okMsg = "Nota copiada") {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      say(okMsg);
      return;
    }
  } catch (_err) {
    /* la Wi-Fi es http y el móvil no deja el portapapeles seguro */
  }
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.opacity = "0";
  document.body.append(area);
  area.focus();
  area.select();
  const ok = document.execCommand("copy");
  area.remove();
  say(ok ? okMsg : "Mantén pulsado el texto para copiarlo");
}

let clipsShown = "";

function renderClips(items) {
  const sig = JSON.stringify(items);
  if (sig === clipsShown) return;
  clipsShown = sig;
  const list = document.querySelector("#clips");
  if (!list) return;
  list.replaceChildren();
  const clear = document.querySelector("#clips-clear");
  if (clear) clear.hidden = !items.length;
  if (!items.length) {
    const empty = document.createElement("li");
    empty.className = "hint";
    empty.textContent = "Sin notas";
    list.append(empty);
    return;
  }
  for (const item of items) {
    const row = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "clip";
    const title = document.createElement("b");
    title.textContent = item.text;
    const when = document.createElement("small");
    when.textContent = clipTime(item.at);
    button.append(title, when);
    button.addEventListener("click", () => copyToPhone(item.text));
    const copy = document.createElement("button");
    copy.type = "button";
    copy.className = "copy copy-pill";
    copy.textContent = "Copiar";
    copy.addEventListener("click", () => copyToPhone(item.text));
    const trash = document.createElement("button");
    trash.type = "button";
    trash.className = "clip-trash";
    trash.setAttribute("aria-label", "Borrar esta nota");
    trash.textContent = "🗑";
    trash.addEventListener("click", async () => {
      if (!(await askConfirm("¿Borrar esta nota?", "Se borra del móvil y del PC.", "Borrar"))) return;
      try {
        renderClips((await api("/api/clipboard/borrar", { id: item.id })).items || []);
        say("Nota borrada");
      } catch (err) {
        say(err.message);
      }
    });
    row.className = "clip-row";
    row.append(button, copy, trash);
    list.append(row);
  }
}

let filesShown = "";

function renderFiles(items) {
  const list = document.querySelector("#files");
  if (!list) return;
  const sig = JSON.stringify(items);
  if (sig === filesShown && list.childElementCount) return;
  if (list.querySelector("[data-busy]")) return;
  filesShown = sig;
  list.replaceChildren();
  if (!items.length) {
    const empty = document.createElement("li");
    empty.className = "hint";
    empty.textContent = "Nada todavía. Desde el PC, abre el puente y suelta archivos.";
    list.append(empty);
  }
  for (const item of items) {
    const row = document.createElement("li");
    row.className = "file-row";
    const link = document.createElement("a");
    link.href = "#";
    link.addEventListener("click", async (event) => {
      event.preventDefault();
      if (link.dataset.busy) return;
      link.dataset.busy = "1";
      try {
        await receiveChunked("nube", item.id, item.name, (got, size) => {
          link.textContent = `${item.name} · ${Math.round((got / Math.max(1, size)) * 100)}%`;
        });
        say("Guardado en el móvil");
      } catch (err) {
        say(err.message);
      } finally {
        delete link.dataset.busy;
        link.textContent = item.name + " · " + formatSize(item.size);
      }
    });
    link.textContent = item.name + " · " + formatSize(item.size);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "Quitar";
    remove.addEventListener("click", async () => {
      await lzFetch("/api/files/" + item.id, { method: "DELETE" });
      syncClipboard();
    });
    if (item.de) {  // 0.113: llegó de otro de tus PC; está en su carpeta de recibidos y se borra en el Panel
      const de = document.createElement("small");
      de.textContent = "de " + item.de;
      row.append(link, de);
    } else {
      row.append(link, remove);
    }
    list.append(row);
  }
}

async function syncClipboard() {
  if (document.hidden || tab !== "bridge") return;
  try {
    const res = await lzFetch("/api/clipboard");
    if (res.status === 401) return;
    const data = await readBody(res);
    renderClips(data.items || []);
    const files = await lzFetch("/api/files");
    if (files.status === 401) return;
    const listed = await readBody(files);
    renderFiles(listed.files || []);
  } catch (_err) {}
}

document.querySelector("#clips-clear").addEventListener("click", async () => {
  if (!(await askConfirm("¿Borrar todas las notas?", "Se borran del móvil y del PC. No se puede deshacer.", "Borrar todas"))) return;
  try {
    renderClips((await api("/api/clipboard/borrar", { all: true })).items || []);
    say("Notas borradas");
  } catch (err) {
    say(err.message);
  }
});

document.querySelector("#clip-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = document.querySelector("#clip-input");
  const text = input.value;
  if (!text.trim()) return;
  try {
    await api("/api/clipboard", { text });
    input.value = "";
    syncClipboard();
    say("Nota guardada");
  } catch (err) {
    say(err.message);
  }
});

document.querySelector("#clip-to-pc").addEventListener("click", async () => {
  const input = document.querySelector("#clip-input");
  const button = document.querySelector("#clip-to-pc");
  const text = input.value;
  if (!text.trim()) {
    say("Escribe una nota primero");
    return;
  }
  if (button.disabled) return;
  button.disabled = true;
  try {
    const data = await api("/api/clipboard", { text, to_system: true });
    input.value = "";
    syncClipboard();
    say(data && data.to_system === false ? "Guardada, pero el PC no dejó escribir en su portapapeles" : "Enviado al portapapeles del PC");
  } catch (err) {
    say(err.message);
  } finally {
    button.disabled = false;
  }
});

function formatSpeed(bytesPerSecond) {
  if (bytesPerSecond < 1024) return Math.max(0, Math.round(bytesPerSecond)) + " B/s";
  if (bytesPerSecond < 1024 * 1024) return (bytesPerSecond / 1024).toFixed(1).replace(".", ",") + " KB/s";
  return (bytesPerSecond / (1024 * 1024)).toFixed(1).replace(".", ",") + " MB/s";
}

function formatSize(bytes) {
  if (bytes >= 1073741824) return (bytes / 1073741824).toFixed(2).replace(".", ",") + " GB";
  if (bytes >= 1048576) return (bytes / 1048576).toFixed(1).replace(".", ",") + " MB";
  if (bytes >= 1024) return Math.round(bytes / 1024) + " KB";
  return bytes + " B";
}

/* --- Puente por trozos ---------------------------------------------------
   Cada archivo va en trozos de 4 MB leídos con File.slice(): sellados (LZ2), firmados y con
   índice en la ruta. Si un trozo falla se reintenta; si el PC ya tenía trozos (corte, PC
   reiniciado), se sigue desde ahí. Al final el PC comprueba el SHA-256 de todo el archivo. */
const XFER_PARALLEL = 2;
const XFER_RETRIES = 8;
const xferJobs = [];
let xferSeq = 0;
let cryptoWorker = null;
let cryptoBroken = false;
const cryptoWaits = new Map();
const localHashes = new Map();

function cryptoCall(msg, transfer) {
  if (!cryptoWorker && !cryptoBroken) {
    try {
      cryptoWorker = new Worker("/puente-worker.js?v=0.48");
      cryptoWorker.onmessage = (event) => {
        const wait = cryptoWaits.get(event.data.seq);
        if (!wait) return;
        cryptoWaits.delete(event.data.seq);
        if (event.data.error) wait.reject(new Error(event.data.error));
        else wait.resolve(event.data);
      };
      cryptoWorker.onerror = () => {
        cryptoBroken = true;
        cryptoWorker = null;
        cryptoWaits.forEach((wait) => wait.reject(new Error("worker")));
        cryptoWaits.clear();
      };
    } catch (_err) {
      cryptoBroken = true;
    }
  }
  if (cryptoBroken || !cryptoWorker) return Promise.resolve(cryptoLocal(msg));
  xferSeq += 1;
  const seq = xferSeq;
  return new Promise((resolve, reject) => {
    cryptoWaits.set(seq, { resolve, reject });
    cryptoWorker.postMessage({ ...msg, seq }, transfer || []);
  });
}

function cryptoLocal(msg) {
  const { op, tid, buf, key } = msg;
  if (!localHashes.has(tid)) localHashes.set(tid, new Sha256());
  const hash = localHashes.get(tid);
  if (op === "seal") {
    const plain = new Uint8Array(buf);
    hash.update(plain);
    return { buf: (key ? sealBytes(plain, key) : plain).buffer };
  }
  if (op === "hash") {
    hash.update(new Uint8Array(buf));
    return {};
  }
  if (op === "open") {
    const plain = key ? openSeal(new Uint8Array(buf), key) : new Uint8Array(buf);
    hash.update(plain);
    return { buf: plain.buffer };
  }
  localHashes.delete(tid);
  return op === "digest" ? { hex: toHex(hash.digest()) } : {};
}

const sleep = (ms) => new Promise((resolve) => window.setTimeout(resolve, ms));

function xferStop(job) {
  if (job.cancelled) throw new Error("Cancelado");
}

function postChunk(job, url, body) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    job.xhr = xhr;
    xhr.open("POST", url);
    xhr.responseType = "arraybuffer";
    xhr.timeout = 120000;
    const headers = { ...authHeaders({ "Content-Type": "application/octet-stream" }), ...signHeaders("POST", url, body.length) };
    Object.entries(headers).forEach(([name, value]) => xhr.setRequestHeader(name, value));
    xhr.upload.onprogress = (event) => {
      job.inFlight = event.loaded;
      paintXfers();
    };
    const fail = (text) => {
      const err = new Error(text);
      err.retry = true;
      reject(err);
    };
    xhr.onload = () => {
      job.xhr = null;
      job.inFlight = 0;
      const blob = new Uint8Array(xhr.response || []);
      let data = {};
      try {
        const text = blob[0] === 76 && wireKey ? openText(blob, wireKey) : new TextDecoder().decode(blob);
        data = JSON.parse(text || "{}");
      } catch (_err) {}
      if (xhr.status === 200) resolve(data);
      else if (xhr.status === 401) {
        const err = new Error(data.error || "Entra con el QR");
        err.auth = true;
        err.retry = true;
        reject(err);
      } else if (xhr.status >= 500 || xhr.status === 0) fail(data.error || "El PC no contestó");
      else reject(new Error(data.error || "No se pudo enviar"));
    };
    xhr.onerror = () => fail("Se cortó la red");
    xhr.ontimeout = () => fail("La red va muy lenta");
    xhr.onabort = () => reject(new Error("Cancelado"));
    xhr.send(body);
  });
}

async function withRetry(job, label, fn) {
  for (let attempt = 1; ; attempt += 1) {
    xferStop(job);
    try {
      return await fn();
    } catch (err) {
      xferStop(job);
      if (!err.retry || attempt >= XFER_RETRIES) throw err;
      if (err.auth) await syncClock();
      const wait = Math.min(15000, 800 * 2 ** (attempt - 1));
      job.state = `${err.message}. Reintento ${attempt} de ${XFER_RETRIES - 1}…`;
      paintXfers();
      await sleep(wait);
    }
  }
}

async function apiRetry(job, path, body) {
  return withRetry(job, path, async () => {
    try {
      return await api(path, body);
    } catch (err) {
      if (/Sin conexión|tarda demasiado/.test(err.message)) err.retry = true;
      throw err;
    }
  });
}

// Carpeta relativa de un archivo elegido con «Carpeta» (webkitdirectory): «Viaje/fotos/a.jpg» -> «Viaje/fotos».
// El PC la vuelve a sanear (sin «..», sin raíz).
function relDir(file) {
  const rel = String(file.webkitRelativePath || "");
  if (!rel.includes("/")) return "";
  return rel
    .split("/")
    .slice(0, -1)
    .filter((p) => p && p !== "." && p !== "..")
    .join("/");
}

async function sendFile(job) {
  const file = job.file;
  const start = await apiRetry(job, "/api/up/start", {
    name: file.name,
    dir: relDir(file),
    size: file.size,
    key: `${file.webkitRelativePath || file.name}|${file.size}|${file.lastModified || 0}`,
  });
  if (start.skip) {
    job.state = "Ya estaba en el PC";
    job.done = file.size;
    job.status = "skip";
    return;
  }
  job.upId = start.id;
  const have = new Set(start.have || []);
  if (have.size) job.state = `Retomo: ya había ${have.size} de ${start.total} trozos`;
  const tid = "up-" + start.id + "-" + job.n;
  try {
    // Mientras sube un trozo, el worker ya prepara (lee, resume y cifra) el siguiente.
    const prepare = async (index) => {
      const from = index * start.chunk;
      const buf = await file.slice(from, Math.min(file.size, from + start.chunk)).arrayBuffer();
      if (have.has(index)) {
        await cryptoCall({ op: "hash", tid, buf }, [buf]);
        return null;
      }
      return new Uint8Array((await cryptoCall({ op: "seal", tid, buf, key: wireKey }, [buf])).buf);
    };
    let next = start.total ? prepare(0) : null;
    for (let index = 0; index < start.total; index += 1) {
      xferStop(job);
      const sealed = await next;
      next = index + 1 < start.total ? prepare(index + 1) : null;
      if (next) next.catch(() => {});
      if (sealed) {
        await withRetry(job, "trozo", () => postChunk(job, `/api/up/${start.id}/${index}`, sealed));
        if (!job.state.startsWith("Retomo")) job.state = "";
      }
      job.done = Math.min(file.size, (index + 1) * start.chunk);
      job.inFlight = 0;
      paintXfers();
    }
    if (next) await next;
    const { hex } = await cryptoCall({ op: "digest", tid });
    job.state = "Comprobando…";
    paintXfers();
    const end = await apiRetry(job, `/api/up/${start.id}/done`, { sha256: hex });
    job.status = "ok";
    job.state = end.name && end.name !== file.name ? `En el PC como «${end.name}» ✓` : "En el PC ✓";
  } catch (err) {
    cryptoCall({ op: "drop", tid }).catch(() => {});
    throw err;
  }
}

async function xferWorker() {
  for (;;) {
    const job = xferJobs.find((item) => item.status === "wait");
    if (!job) return;
    job.status = "run";
    job.started = performance.now();
    paintXfers();
    try {
      await sendFile(job);
    } catch (err) {
      job.status = job.cancelled ? "cancel" : "error";
      job.state = job.cancelled ? "Cancelado" : err.message;
      if (job.upId && job.cancelled) api(`/api/up/${job.upId}/cancel`, {}).catch(() => {});
      if (err.auth) job.state = "El PC se reinició: vuelve a escanear el QR y elige el archivo otra vez; seguirá donde se quedó";
    }
    paintXfers();
  }
}

let xferRunners = 0;

function queueFiles(input) {
  const files = [...(input.files || [])];
  input.value = "";
  if (!files.length) return;
  xferJobs.splice(0, xferJobs.length, ...xferJobs.filter((job) => job.status === "wait" || job.status === "run"));
  for (const file of files) {
    xferJobs.push({ n: xferJobs.length + Math.random(), file, status: "wait", state: "", done: 0, inFlight: 0, cancelled: false });
  }
  xferStarted = xferStarted && xferJobs.some((job) => job.status === "run") ? xferStarted : performance.now();
  paintXfers(true);
  while (xferRunners < XFER_PARALLEL) {
    xferRunners += 1;
    xferWorker().finally(() => {
      xferRunners -= 1;
      paintXfers(true);
      if (!xferRunners) finishXfers();
    });
  }
}

function finishXfers() {
  const ok = xferJobs.filter((job) => job.status === "ok").length;
  const skip = xferJobs.filter((job) => job.status === "skip").length;
  const bad = xferJobs.filter((job) => job.status === "error").length;
  const text = `En el PC: ${ok} nuevos, ${skip} ya estaban${bad ? `, ${bad} con fallo` : ""}`;
  document.querySelector("#photo-progress").textContent = text;
  say(text);
  document.querySelector("#xfer-cancel").hidden = true;
}

function cancelJob(job) {
  job.cancelled = true;
  if (job.status === "wait") {
    job.status = "cancel";
    job.state = "Cancelado";
  }
  if (job.xhr) job.xhr.abort();
  paintXfers(true);
}

let xferStarted = 0;
let xferPaint = 0;
const xferRows = new WeakMap();

function paintXfers(force) {
  const now = performance.now();
  if (!force && now - xferPaint < 150) return;
  xferPaint = now;
  const box = document.querySelector("#xfer");
  const list = document.querySelector("#xfers");
  if (!xferJobs.length) {
    box.hidden = true;
    list.replaceChildren();
    return;
  }
  box.hidden = false;
  let total = 0;
  let done = 0;
  for (const job of xferJobs) {
    total += job.file.size;
    done += job.status === "ok" || job.status === "skip" ? job.file.size : Math.min(job.file.size, job.done + job.inFlight);
  }
  const ratio = total ? done / total : 1;
  document.querySelector("#xfer-bar").style.width = Math.round(ratio * 100) + "%";
  document.querySelector(".xfer-track").setAttribute("aria-valuenow", String(Math.round(ratio * 100)));
  const running = xferJobs.filter((job) => job.status === "run" || job.status === "wait").length;
  const seconds = (now - xferStarted) / 1000;
  const speed = seconds > 0.5 ? done / seconds : 0;
  document.querySelector("#xfer-stat").textContent = `${formatSize(done)} de ${formatSize(total)} · ${Math.round(ratio * 100)}% · ${formatSpeed(speed)} · pendientes ${running}`;
  document.querySelector("#xfer-cancel").hidden = !running;
  const wanted = new Set();
  for (const job of xferJobs) {
    let row = xferRows.get(job);
    if (!row) {
      row = document.createElement("li");
      row.className = "xfer-row";
      const name = document.createElement("b");
      name.textContent = job.file.name || "archivo";
      const track = document.createElement("div");
      track.className = "xfer-track";
      const bar = document.createElement("div");
      bar.className = "xfer-fill";
      track.append(bar);
      const note = document.createElement("small");
      const stop = document.createElement("button");
      stop.type = "button";
      stop.className = "xfer-x";
      stop.textContent = "✕";
      stop.setAttribute("aria-label", "Cancelar " + (job.file.name || "archivo"));
      stop.addEventListener("click", () => cancelJob(job));
      row.append(name, stop, track, note);
      xferRows.set(job, row);
    }
    wanted.add(row);
    const part = job.status === "ok" || job.status === "skip" ? 1 : job.file.size ? Math.min(1, (job.done + job.inFlight) / job.file.size) : 0;
    row.querySelector(".xfer-fill").style.width = Math.round(part * 100) + "%";
    row.dataset.state = job.status;
    const label = { wait: "En cola", run: Math.round(part * 100) + "%", ok: "", skip: "", cancel: "", error: "" }[job.status];
    row.querySelector("small").textContent = [formatSize(job.file.size), label, job.state].filter(Boolean).join(" · ");
    row.querySelector(".xfer-x").hidden = !(job.status === "wait" || job.status === "run");
  }
  if (list.children.length !== wanted.size || [...list.children].some((row) => !wanted.has(row))) {
    list.replaceChildren(...xferJobs.map((job) => xferRows.get(job)));
  }
}

document.querySelector("#send-input").addEventListener("change", (event) => queueFiles(event.target));
document.querySelector("#send-media").addEventListener("change", (event) => queueFiles(event.target));
/* En el móvil elegir carpeta no funciona (Android/iOS no lo dejan): se oculta. */
(function () {
  const warn = document.querySelector("#send-dir-warn");
  if (!("webkitdirectory" in document.createElement("input"))) {
    warn.textContent = "Este navegador no permite elegir carpetas. Usa «Archivos» y marca varios.";
    warn.hidden = false;
  }
})();
document.querySelector("#send-dir").addEventListener("change", (event) => {
  const files = Array.from(event.target.files || []);
  const warn = document.querySelector("#send-dir-warn");
  if (files.length && !files.some((f) => relDir(f))) {
    warn.textContent = "Tu navegador no dejó elegir la carpeta; se envían como archivos sueltos.";
    warn.hidden = false;
  }
  queueFiles(event.target);
});
document.querySelector("#xfer-cancel").addEventListener("click", () => {
  xferJobs.forEach((job) => {
    if (job.status === "wait" || job.status === "run") cancelJob(job);
  });
});

/* PC -> móvil por trozos: el móvil pide cada trozo, lo abre y lo guarda como Blob. */
async function receiveChunked(kind, id, fallbackName, onProgress) {
  const info = await api(`/api/get/${kind}/${id}/info`, null, "GET");
  const tid = `down-${kind}-${id}-${Date.now()}`;
  const parts = [];
  const job = { cancelled: false, state: "" };
  for (let index = 0; index < info.total; index += 1) {
    const buf = await withRetry(job, "trozo", async () => {
      let res;
      try {
        res = await lzFetch(`/api/get/${kind}/${id}/${index}`);
      } catch (_err) {
        const err = new Error("Se cortó la red");
        err.retry = true;
        throw err;
      }
      if (!res.ok) {
        const data = await readBody(res);
        const err = new Error(data.error || "No se pudo recibir");
        err.retry = res.status >= 500 || res.status === 401;
        err.auth = res.status === 401;
        throw err;
      }
      return res.arrayBuffer();
    });
    const plain = (await cryptoCall({ op: "open", tid, buf, key: wireKey }, [buf])).buf;
    parts.push(new Blob([plain]));
    if (onProgress) onProgress(Math.min(info.size, (index + 1) * info.chunk), info.size);
  }
  const { hex } = await cryptoCall({ op: "digest", tid });
  if (info.sha256 && hex !== info.sha256) throw new Error("El archivo llegó dañado. Vuelve a intentarlo.");
  const url = URL.createObjectURL(new Blob(parts));
  const temp = document.createElement("a");
  temp.href = url;
  temp.download = info.name || fallbackName || "archivo";
  document.body.append(temp);
  temp.click();
  temp.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 600000);
  info.blobUrl = url;
  return info;
}

async function login() {
  const pin = document.querySelector("#pin-input").value.trim();
  if (!/^\d{6}$/.test(pin)) {
    say("El PIN tiene 6 números");
    return;
  }
  try {
    say("Pidiendo permiso al PC…");
    showPaired(await pairStart("pin", pin));
  } catch (err) {
    showPin(err.message || "Sin respuesta del PC");
  }
}

let order = loadOrder();

function loadOrder() {
  let saved = [];
  try {
    saved = JSON.parse(localStorage.getItem("lazo-order") || "[]");
  } catch (_err) {
    saved = [];
  }
  const known = TOOLS.map((tool) => tool.id);
  const RENAMED = { volume: "system" };
  if (!Array.isArray(saved)) saved = [];
  if (saved.some((id) => RENAMED[id])) {
    saved = saved.map((id) => RENAMED[id] || id).filter((id, i, all) => all.indexOf(id) === i);
    try {
      localStorage.setItem("lazo-order", JSON.stringify(saved));
    } catch (_err) {
      /* sin almacenamiento: vale el orden de esta visita */
    }
  }
  try {
    // 0.42: la pastilla de descargas ya no existe. Se quita del orden guardado.
    if (saved.includes("dl")) {
      saved = saved.filter((id) => id !== "dl");
      localStorage.setItem("lazo-order", JSON.stringify(saved));
    }
    localStorage.removeItem("lazo-order-dl");
    if (!localStorage.getItem("lazo-order-about") && saved.includes("about")) {
      saved = [...saved.filter((id) => id !== "about"), "about"];
      localStorage.setItem("lazo-order", JSON.stringify(saved));
    }
    localStorage.setItem("lazo-order-about", "1");
  } catch (_err) {
    /* sin almacenamiento */
  }
  const rest = saved.filter((id) => known.includes(id) && !PINNED.includes(id));
  known.forEach((id) => {
    if (!PINNED.includes(id) && !rest.includes(id)) rest.push(id);
  });
  return [...PINNED, ...rest];
}

/* Reordenar el dock: un deslizamiento normal mueve la barra; solo tras mantener
   pulsada una pastilla (~0,4 s) se entra en «modo reordenar». */
const LONG_PRESS = 400;
let arrange = null;
let clickBlockUntil = 0;

function arrangeBanner(show) {
  const banner = document.querySelector("#dock-banner");
  if (!banner) return;
  if (show) {
    const top = dock.getBoundingClientRect().top;
    banner.style.bottom = `${Math.max(8, window.innerHeight - top + 8)}px`;
  }
  banner.hidden = !show;
}

function arrangeStart(button, x) {
  const scroller = button.parentElement;
  arrange = { button, scroller, x, lastX: x, moved: false, raf: 0 };
  if (navigator.vibrate) navigator.vibrate(18);
  button.classList.add("lifting");
  dock.classList.add("arranging");
  arrangeBanner(true);
  const tick = () => {
    if (!arrange) return;
    const edge = scroller.getBoundingClientRect();
    if (arrange.lastX > edge.right - 36) scroller.scrollLeft += 8;
    else if (arrange.lastX < edge.left + 36) scroller.scrollLeft -= 8;
    arrangeMove(arrange.lastX, true);
    arrange.raf = window.requestAnimationFrame(tick);
  };
  arrange.raf = window.requestAnimationFrame(tick);
}

function arrangeMove(x, fromTick) {
  if (!arrange) return;
  const { button, scroller } = arrange;
  if (!fromTick) {
    if (Math.abs(x - arrange.x) > 6) arrange.moved = true;
    arrange.lastX = x;
  }
  const next = button.nextElementSibling;
  const prev = button.previousElementSibling;
  if (next) {
    const box = next.getBoundingClientRect();
    if (x > box.left + box.width / 2) {
      scroller.insertBefore(next, button);
      arrange.moved = true;
      return;
    }
  }
  if (prev) {
    const box = prev.getBoundingClientRect();
    if (x < box.left + box.width / 2) {
      scroller.insertBefore(button, prev);
      arrange.moved = true;
    }
  }
}

function arrangeEnd() {
  if (!arrange) return;
  const { button, scroller, moved, raf } = arrange;
  window.cancelAnimationFrame(raf);
  arrange = null;
  button.classList.remove("lifting");
  dock.classList.remove("arranging");
  arrangeBanner(false);
  clickBlockUntil = Date.now() + 450; /* soltar no abre la pastilla */
  if (!moved) return;
  const fixed = dock.querySelector(".dock-fixed");
  order = [...fixed.querySelectorAll("button"), ...scroller.querySelectorAll("button")].map((item) => item.dataset.cube);
  order = [...order, ...[...hiddenTools].filter((id) => !order.includes(id))];  // 0.68: las ocultas no se pierden
  try {
    localStorage.setItem("lazo-order", JSON.stringify(order));
  } catch (_err) {
    /* sin almacenamiento: vale el orden de esta visita */
  }
  say("Orden guardado");
}

function armTouch(button) {
  let timer = 0;
  let startX = 0;
  let startY = 0;
  button.addEventListener("touchstart", (ev) => {
    if (ev.touches.length !== 1) return;
    startX = ev.touches[0].clientX;
    startY = ev.touches[0].clientY;
    window.clearTimeout(timer);
    timer = window.setTimeout(() => {
      timer = 0;
      arrangeStart(button, startX);
    }, LONG_PRESS);
  }, { passive: true });
  button.addEventListener("touchmove", (ev) => {
    const t = ev.touches[0];
    if (arrange && arrange.button === button) {
      if (ev.cancelable) ev.preventDefault(); /* en modo reordenar la barra no se desplaza */
      arrangeMove(t.clientX, false);
      return;
    }
    if (timer && Math.hypot(t.clientX - startX, t.clientY - startY) > 10) {
      window.clearTimeout(timer); /* era un deslizamiento: la barra se mueve sola */
      timer = 0;
    }
  }, { passive: false });
  const done = () => {
    window.clearTimeout(timer);
    timer = 0;
    if (arrange && arrange.button === button) arrangeEnd();
  };
  button.addEventListener("touchend", done);
  button.addEventListener("touchcancel", done);
}

function armMouse(button) {
  button.addEventListener("pointerdown", (ev) => {
    if (ev.pointerType === "touch" || ev.button !== 0) return;
    const pointerId = ev.pointerId;
    const x0 = ev.clientX;
    let timer = window.setTimeout(() => {
      timer = 0;
      try {
        button.setPointerCapture(pointerId);
      } catch (_err) {
        /* sin captura sigue valiendo */
      }
      arrangeStart(button, x0);
    }, LONG_PRESS);
    const move = (e) => {
      if (e.pointerId !== pointerId) return;
      if (arrange && arrange.button === button) arrangeMove(e.clientX, false);
      else if (timer && Math.abs(e.clientX - x0) > 10) {
        window.clearTimeout(timer);
        timer = 0;
      }
    };
    const up = (e) => {
      if (e.pointerId !== pointerId) return;
      window.clearTimeout(timer);
      if (arrange && arrange.button === button) arrangeEnd();
      button.removeEventListener("pointermove", move);
      button.removeEventListener("pointerup", up);
      button.removeEventListener("pointercancel", up);
    };
    button.addEventListener("pointermove", move);
    button.addEventListener("pointerup", up);
    button.addEventListener("pointercancel", up);
  });
}

function renderDock() {
  const fixed = document.createElement("div");
  const scroller = document.createElement("div");
  fixed.className = "dock-fixed";
  scroller.className = "dock-scroll";
  order.filter((id) => !hiddenTools.has(id)).forEach((id) => {
    const tool = TOOLS.find((item) => item.id === id);
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.cube = id;
    button.classList.toggle("on", id === tab);
    const label = document.createElement("span");
    label.textContent = tool.name;
    button.append(label);
    button.addEventListener("click", (event) => {
      if (Date.now() < clickBlockUntil) {
        event.preventDefault();
        return;
      }
      openCube(id);
    });
    if (!PINNED.includes(id)) {
      armTouch(button);
      armMouse(button);
      button.addEventListener("contextmenu", (event) => event.preventDefault());
    }
    (PINNED.includes(id) ? fixed : scroller).append(button);
  });
  dock.replaceChildren(fixed, scroller);
}

window.addEventListener("pagehide", () => {
  if (navigator.sendBeacon) navigator.sendBeacon("/api/bye");
});

renderDock();

const hash = new URLSearchParams(location.hash.replace(/^#/, ""));
const fromQr = hash.get("p") || "";
const keyFromLink = localStorage.getItem("lazo-key") || "";
// 0.63: «notas» y «puente» viven ahora en «Portapapeles Wifi».
const fromTray = ({ notes: "bridge", notas: "bridge", puente: "bridge" })[hash.get("pastilla") || ""] || hash.get("pastilla") || "";
const onThisPc = ["127.0.0.1", "localhost", "[::1]"].includes(location.hostname);
if (fromQr || fromTray) history.replaceState(null, "", location.pathname);
if (keyFromLink) {
  try {
    setMasterKey(keyFromLink);
    localStorage.setItem("lazo-key", keyFromLink);
  } catch (_err) {
    wireKey = null;
    authKey = null;
  }
}
if (fromQr && !(onThisPc && fromTray)) {
  // 0.54: el QR trae una ficha para pedir permiso, no la clave.
  pinPanel.hidden = true;
  say("Pidiendo permiso al PC…");
  syncClock().then(() => pairStart("qr", fromQr)).then(showPaired).catch(async (err) => {
    // 0.56: un QR viejo (p. ej. la APK reabre la última dirección) no debe tirar una clave buena.
    if (authKey && (await approvalState()) === "aprobado") {
      enterApp();
      return;
    }
    showPin(err.message || "Sin respuesta del PC");
  });
} else if (onThisPc && fromTray && !authKey) {
  // Abierto desde el icono de la bandeja en este mismo PC: el PC se fía de sí mismo.
  // Tras cargar todo el script (el ratón usa variables que se declaran más abajo).
  window.setTimeout(() => {
    enterApp();
    if (views[fromTray]) openCube(fromTray);
  }, 0);
} else if (authKey) {
  pinPanel.hidden = true;
  say("Conectando…");
  syncClock().then(() => lzFetch("/api/status")).then(async (res) => {
    const data = await readBody(res).catch(() => ({}));
    if (res.status === 403 && (data.pending || data.rejected)) {
      // QR válido pero dispositivo nuevo: se queda la clave y se espera al PC, sin PIN.
      showWait(data.rejected ? "rechazado" : "pendiente");
      return;
    }
    if (res.status === 401 || !data.platform) {
      forgetKey();
      showPin(data.error || (res.ok ? "Respuesta rara del PC: vuelve a emparejar" : "Escanea el QR de nuevo"));
      return;
    }
    showApp();
    applyPlatform(data.platform);
    say("Listo");
  }).catch(() => {
    // 0.57: sin red no se borra la clave (puede ser el PC apagado); se reintenta solo.
    connStep("reconectar", "sin respuesta del PC");
    showPin("Sin respuesta del PC. ¿LaZoo abierto y misma Wi-Fi? Reintento solo cada 5 s.");
    retryBoot();
  });
} else {
  say("Escanea el QR");
  showPin();
}

document.querySelector("#pin-go").addEventListener("click", login);
document.querySelectorAll(".conn-diag").forEach((button) => button.addEventListener("click", () => {
  copyToPhone(connDiagText(), "Diagnóstico copiado: pégalo en el chat");
}));

/* 0.57: si al abrir no contestaba el PC y hay clave guardada, reintenta cada 5 s. */
let bootRetry = 0;
function retryBoot() {
  window.clearTimeout(bootRetry);
  bootRetry = window.setTimeout(async () => {
    if (!authKey || pairing || pinPanel.hidden) return;
    try {
      await syncClock();
      const res = await lzFetch("/api/status");
      const data = await readBody(res).catch(() => ({}));
      if (res.ok && data.platform) { enterApp(); say("Conectado otra vez"); return; }
      if (res.status === 403 && (data.pending || data.rejected)) { showWait(data.rejected ? "rechazado" : "pendiente"); return; }
      if (res.status === 401) { forgetKey(); showPin(data.error || "El PC ya no reconoce este móvil: vuelve a emparejar"); return; }
    } catch (_err) { /* sigue sin red */ }
    retryBoot();
  }, 5000);
}

document.querySelectorAll("[data-cursor]").forEach((button) => {
  button.addEventListener("click", async () => {
    try {
      const data = await api("/api/cursor", { mode: button.dataset.cursor });
      say(button.dataset.cursor === "large" ? "Cursor grande" : button.dataset.cursor === "huge" ? "Cursor enorme" : "Cursor normal");
      document.querySelectorAll("[data-cursor]").forEach((item) => {
        item.classList.toggle("on", item === button);
      });
    } catch (err) {
      say(err.message);
    }
  });
});

const pad = document.querySelector("#pad");
const trail = document.querySelector("#trail");
const trailCtx = trail.getContext("2d");
const crumbs = [];
let trailFrame = 0;

function fitTrail() {
  const box = pad.getBoundingClientRect();
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  trail.width = Math.max(1, Math.round(box.width * dpr));
  trail.height = Math.max(1, Math.round(box.height * dpr));
  trailCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
}

function paintTrail() {
  const box = pad.getBoundingClientRect();
  trailCtx.clearRect(0, 0, box.width, box.height);
  for (const crumb of crumbs) {
    trailCtx.beginPath();
    trailCtx.fillStyle = `rgba(224,122,61,${crumb.a})`;
    trailCtx.arc(crumb.x, crumb.y, crumb.r, 0, Math.PI * 2);
    trailCtx.fill();
    crumb.a *= 0.87;
    crumb.r *= 0.96;
  }
  while (crumbs.length && crumbs[0].a < 0.04) crumbs.shift();
  if (crumbs.length) trailFrame = requestAnimationFrame(paintTrail);
  else trailFrame = 0;
}

function leaveCrumb(x, y) {
  crumbs.push({ x, y, r: 8, a: 0.55 });
  if (crumbs.length > 48) crumbs.shift();
  if (!trailFrame) trailFrame = requestAnimationFrame(paintTrail);
}

fitTrail();
window.addEventListener("resize", fitTrail);
const pointers = new Map();
let gesture = "tap";
let travel = 0;
let acc = { x: 0, y: 0 };
let moveFlight = false;
let lastSample = 0;
let pointerSocket = null;

let raw = { x: 0, y: 0 };
let aimFrame = 0;

let smoothSpeed = 0;

/* 0.47: ganancia según velocidad. Muy despacio ~1 (píxel a píxel); desde ~0,3 px/ms
   igual que antes (2,2 → 5,7). «Precisión» cambia los extremos y se guarda en el móvil. */
const AIM_LEVELS = { fina: { lo: 0.8, k: 0.8 }, normal: { lo: 1.0, k: 1.0 }, rapida: { lo: 1.6, k: 1.2 } };
let aimLevel = AIM_LEVELS[localStorage.getItem("lazo-aim")] ? localStorage.getItem("lazo-aim") : "normal";

function gainFor(dx, dy) {
  const now = performance.now();
  const dt = Math.min(32, Math.max(8, lastSample ? now - lastSample : 16));
  lastSample = now;
  const speed = Math.hypot(dx, dy) / dt;
  smoothSpeed = smoothSpeed * 0.72 + speed * 0.28;
  const lvl = AIM_LEVELS[aimLevel];
  const s = Math.min(1, Math.max(0, (smoothSpeed - 0.02) / 0.28));
  const slow = s * s * (3 - 2 * s);
  const t = Math.min(1, Math.max(0, (smoothSpeed - 0.02) / 0.8));
  const curve = t * t * (3 - 2 * t);
  return (lvl.lo + (2.2 - lvl.lo) * slow + 3.5 * curve) * lvl.k;
}

/* 0.47-0.49: diagnóstico del ratón («Ajuste fino / stats» en Ratón desde 0.53). */
const diag = { frames: 0, ws: 0, http: 0, rtt: [], net: [], proc: [], log: [], fps: 0, big: 0, sealSum: 0, sealN: 0, seal: null, lagMax: 0, lagSum: 0, lagN: 0, lag: null, lagPeak: null, pc: null, lastMove: 0, hist: [], frozen: null, merged: 0, mergedS: 0 };
window.__lzDiag = diag;
function diagNote(dx, dy, via) {
  diag.frames += 1;
  diag[via] += 1;
  diag.lastMove = performance.now();
  diag.log.push([dx, dy]);
  if (diag.log.length > 400) diag.log.shift();
}
const avg = (list) => (list.length ? list.reduce((a, b) => a + b, 0) / list.length : null);
const fmt = (v, d = 0) => (v === null || v === undefined ? "—" : Number(v).toFixed(d));
/* Retraso del hilo principal: un reloj que debería saltar cada 16 ms. Solo con Pruebas abierta. */
let lagTimer = 0;
let lagLast = 0;
function lagWatch(on) {
  if (on && !lagTimer) {
    lagLast = performance.now();
    lagTimer = window.setInterval(() => {
      const now = performance.now();
      const late = Math.max(0, now - lagLast - 16);
      lagLast = now;
      diag.lagSum += late;
      diag.lagN += 1;
      if (late > diag.lagMax) diag.lagMax = late;
    }, 16);
  } else if (!on && lagTimer) {
    window.clearInterval(lagTimer);
    lagTimer = 0;
  }
}
function diagVerdict(phoneFps, pc, rtt, net, proc) {
  const out = [];
  const moving = performance.now() - diag.lastMove < 1500;
  if (diag.lag !== null && (diag.lag > 8 || diag.lagPeak > 50)) out.push("El móvil va justo: su navegador tarda en atender (cierra otras apps o pestañas).");
  if (pc && moving && phoneFps > 10) {
    const ratio = pc.fps / Math.max(1, phoneFps);
    if (pc.burst > 0.25) out.push("Llegan a ráfagas al PC → la Wi-Fi o el móvil las retienen y las sueltan de golpe.");
    else if (pc.gaps100 > 0) out.push("Llegan con huecos de más de 100 ms → si no paraste el dedo, la Wi-Fi o el móvil los retienen.");
    else if (ratio < 0.7) out.push("Al PC llegan menos de las que manda el móvil → se pierden o se juntan en el camino.");
    else out.push("Llegan bien al PC → si aun así va a saltos, el problema está en el PC.");
  }
  if (rtt !== null && pc && pc.median_ms && rtt > pc.median_ms * 3 && rtt > 40) out.push("El eco tarda mucho más que el ritmo de llegada → eco lento en la red, no tiene por qué notarse en el ratón.");
  if (proc !== null && proc > 5) out.push("El PC tarda en contestar.");
  return out.length ? out.join("\n") : moving ? "Todo bien" : "Mueve el dedo unos segundos para medir.";
}
/* 0.49: historial de 15 s (una muestra por segundo) para copiar después de soltar el dedo. */
const DIAG_KEEP = 15;
function diagSample(rtt, net, proc, pc, vig) {
  diag.hist.push({ t: Date.now(), fps: diag.fps, seal: diag.seal, lag: diag.lag, lagPeak: diag.lagPeak, rtt, net, proc,
    pcFps: pc ? pc.fps : null, med: pc ? pc.median_ms : null, p95: pc ? pc.p95_ms : null,
    g50: pc ? pc.gaps50 : null, g100: pc ? pc.gaps100 : null, g250: pc ? pc.gaps250 : null,
    burst: pc ? pc.burst : null, burstMax: pc ? pc.burst_max : null, merged: diag.mergedS,
    cont: diag.pc && diag.pc.continuo ? diag.pc.continuo : null,
    buf: diag.pc && diag.pc.continuo ? diag.pc.continuo.colchon_ms : null,
    steps: diag.pc && diag.pc.continuo ? diag.pc.continuo.pasos_s : null,
    qmax: diag.pc && diag.pc.continuo ? diag.pc.continuo.cola_max_ms : null,
    predPx: diag.pc && diag.pc.continuo ? diag.pc.continuo.predichos_px_s : null,
    errMed: diag.pc && diag.pc.continuo ? diag.pc.continuo.error_medio_px : null,
    errMax: diag.pc && diag.pc.continuo ? diag.pc.continuo.error_max_px : null,
    drift: diag.pc && diag.pc.continuo ? diag.pc.continuo.deriva_px : null,
    corr: diag.pc && diag.pc.continuo ? diag.pc.continuo.correcciones_s : null,
    corrSteps: diag.pc && diag.pc.continuo ? diag.pc.continuo.pasos_corr_s : null,
    interp: diag.pc && diag.pc.continuo ? diag.pc.continuo.interpolados_s : null,
    vig: vig && vig.available ? (vig.enabled ? (vig.installed ? "encendido y activo" : "encendido, en espera") : "apagado") : "no disponible",
    ws: !!(pointerSocket && pointerSocket.readyState === 1) });
  while (diag.hist.length > DIAG_KEEP) diag.hist.shift();
}
function diagStats(list) {
  const v = list.filter((x) => x !== null && x !== undefined && !Number.isNaN(x)).sort((a, b) => a - b);
  if (!v.length) return null;
  return { min: v[0], avg: v.reduce((a, b) => a + b, 0) / v.length, max: v[v.length - 1], p95: v[Math.min(v.length - 1, Math.ceil(v.length * 0.95) - 1)] };
}
const FINE_NAMES = { equilibrado: "Equilibrado", fluidez: "Máxima fluidez", retraso: "Mínimo retraso", como050: "Como 0.50", personalizado: "Personalizado" };
const FINE_TEXT = ["colchon_modo"];
function fineText(c) {
  if (!c || !c.opciones) return "?";
  const o = c.opciones;
  const yes = (v) => (v ? "sí" : "no");
  return `${FINE_NAMES[c.preset] || c.preset} · corrección ${o.correccion_pasos ? `${o.correccion_pasos} pasos` : "no"} · mezcla ${o.mezcla_ms} ms · interpolación ${yes(o.interpolacion)}` +
    ` · ${o.frecuencia_hz} Hz · predicción ${yes(o.prediccion)} (${o.pred_max_ms} ms, frenado ${o.pred_frenado_ms} ms) · sub-píxel ${yes(o.subpixel)}` +
    ` · cola ${o.cola_max_ms} ms · reciente primero ${yes(o.reciente_primero)} · alta resolución ${yes(o.alta_resolucion)} · envíos ${o.tasa_envio}/s · inercia ${o.inercia || "no"}`;
}
function diagSummary(hist, secs, meta = {}) {
  const rows = hist.slice(-secs);
  const moving = rows.filter((r) => r.fps > 0);
  const use = moving.length ? moving : rows;
  const line = (name, key, d = 0, unit = "") => {
    const s = diagStats(use.map((r) => r[key]));
    return `${name}: ${s ? `mín ${fmt(s.min, d)} · media ${fmt(s.avg, d)} · máx ${fmt(s.max, d)} · p95 ${fmt(s.p95, d)}${unit}` : "—"}`;
  };
  const sum = (key) => use.reduce((a, r) => a + (r[key] || 0), 0);
  const last = rows[rows.length - 1] || {};
  return [
    `LaZoo ${meta.version || "?"} · stats del ratón · últimos ${rows.length} s (${moving.length} con movimiento)`,
    `Precisión: ${meta.aim || "?"} · Vigilante: ${last.vig || "?"} · Conexión: ${last.ws ? "directa (WebSocket)" : "lenta (HTTP)"}`,
    line("Móvil, movimientos/s", "fps"),
    line("PC, recibidos/s", "pcFps"),
    line("Eco total (RTT)", "rtt", 0, " ms"),
    line("Red", "net", 0, " ms"),
    line("PC contesta", "proc", 2, " ms"),
    line("Entre uno y otro (mediana)", "med", 0, " ms"),
    line("Entre uno y otro (p95)", "p95", 0, " ms"),
    line("Retraso del navegador", "lag", 1, " ms"),
    line("Pico del navegador", "lagPeak", 0, " ms"),
    line("Cifrar cada uno", "seal", 2, " ms"),
    `Huecos (suma por segundo): ${sum("g50")} >50 ms · ${sum("g100")} >100 ms · ${sum("g250")} >250 ms`,
    line("Ráfagas (% pegados)", "burst", 2),
    line("Ráfaga más larga", "burstMax"),
    `Movimiento continuo: ${last.cont ? (last.cont.on ? "sí" : "no") : "?"}`,
    line("Colchón del PC", "buf", 0, " ms"),
    line("Pasos aplicados/s en el PC", "steps"),
    line("Cola pendiente máx.", "qmax", 0, " ms"),
    line("Fusionados en el móvil/s", "merged"),
    `Predicción de movimiento: ${last.cont ? (last.cont.prediccion ? "sí" : "no") : "?"} · Inercia al soltar: ${last.cont ? (last.cont.inercia || "no") : "?"}`,
    line("Píxeles predichos/s", "predPx"),
    line("Error de predicción medio", "errMed", 1, " px"),
    line("Error de predicción máx.", "errMax", 1, " px"),
    `Deriva acumulada: ${last.drift ?? "—"} px (debe ser ~0)`,
    `Ajuste fino: ${fineText(last.cont)}`,
    `Colchón rango: ${last.cont ? `${last.cont.colchon_modo || "?"} ${last.cont.colchon_min_ms ?? "?"}-${last.cont.colchon_max_ms ?? "?"} ms` : "?"}`,
    line("Correcciones suaves/s", "corr"),
    line("Pasos de corrección/s", "corrSteps"),
    line("Pasos interpolados/s", "interp"),
    "",
    "Por segundo (móvil/s, PC/s, eco ms, huecos>100):",
    rows.map((r) => `${r.fps}/${fmt(r.pcFps)}/${fmt(r.rtt)}/${r.g100 ?? "—"}`).join("  "),
  ].join("\n");
}
window.__lzDiagSummary = diagSummary;
window.setInterval(() => {
  diag.fps = diag.frames;
  diag.frames = 0;
  diag.mergedS = diag.merged;
  diag.merged = 0;
  diag.seal = diag.sealN ? diag.sealSum / diag.sealN : diag.seal;
  diag.sealSum = 0;
  diag.sealN = 0;
  diag.lag = diag.lagN ? diag.lagSum / diag.lagN : null;
  diag.lagPeak = diag.lagN ? diag.lagMax : null;
  diag.lagSum = 0;
  diag.lagN = 0;
  diag.lagMax = 0;
  const box = document.querySelector("#diag-out");
  const visible = !!box && !box.hidden && box.offsetParent !== null;
  lagWatch(visible);
  if (!visible) return;
  const sock = pointerSocket && pointerSocket.readyState === 1;
  const rtt = avg(diag.rtt);
  const net = avg(diag.net);
  const proc = avg(diag.proc);
  const pc = diag.pc && diag.pc.llegada;
  const vig = diag.pc && diag.pc.vigilante;
  diagSample(rtt, net, proc, pc, vig);
  if (diag.frozen) return;
  box.textContent =
    `Conexión del ratón: ${sock ? "directa (WebSocket)" : "lenta (HTTP)"}${sock ? "" : " — irá a saltos"}\n` +
    `\nMÓVIL (lo que envía)\n` +
    `Movimientos por segundo: ${diag.fps}\n` +
    `Preparar y cifrar cada uno: ${fmt(diag.seal, 2)} ms\n` +
    `Retraso del navegador: ${fmt(diag.lag, 1)} ms de media, pico ${fmt(diag.lagPeak, 0)} ms\n` +
    `Enviados: ${diag.ws} directos · ${diag.http} lentos\n` +
    `\nPC (lo que recibe, últimos 3 s)\n` +
    (pc
      ? `Recibidos por segundo: ${fmt(pc.fps, 0)}\n` +
        `Entre uno y otro: ${fmt(pc.median_ms, 0)} ms normal, ${fmt(pc.p95_ms, 0)} ms en los peores\n` +
        `Huecos: ${pc.gaps50} >50 ms · ${pc.gaps100} >100 ms · ${pc.gaps250} >250 ms\n` +
        `Ráfagas: ${Math.round(pc.burst * 100)} % pegados, hasta ${pc.burst_max} juntos\n` +
        (diag.pc.continuo ? `Movimiento continuo: ${diag.pc.continuo.on ? "sí" : "no"} · colchón ${fmt(diag.pc.continuo.colchon_ms, 0)} ms · ${diag.pc.continuo.pasos_s} pasos/s · cola máx ${fmt(diag.pc.continuo.cola_max_ms, 0)} ms\n` +
          `Predicción de movimiento: ${diag.pc.continuo.prediccion ? "sí" : "no"} · Inercia al soltar: ${diag.pc.continuo.inercia || "no"}\n` +
          `Píxeles predichos/s: ${diag.pc.continuo.predichos_px_s ?? "—"} · Error de predicción: ${fmt(diag.pc.continuo.error_medio_px, 1)} px medio, ${fmt(diag.pc.continuo.error_max_px, 1)} px máx · Deriva acumulada: ${diag.pc.continuo.deriva_px ?? "—"} px\n` +
          `Ajuste fino: ${fineText(diag.pc.continuo)}\n` +
          `Colchón ${diag.pc.continuo.colchon_modo || "?"} ${diag.pc.continuo.colchon_min_ms ?? "?"}-${diag.pc.continuo.colchon_max_ms ?? "?"} ms · correcciones suaves ${diag.pc.continuo.correcciones_s ?? "—"}/s (${diag.pc.continuo.pasos_corr_s ?? "—"} pasos) · interpolados ${diag.pc.continuo.interpolados_s ?? "—"}/s\n` : "")
      : "Sin datos del PC todavía\n") +
    `\nECO (ida y vuelta)\n` +
    `Total: ${fmt(rtt, 0)} ms = red ${fmt(net, 0)} ms + PC ${fmt(proc, 2)} ms\n` +
    (vig && vig.available ? `Vigilante del ratón del PC: ${vig.enabled ? (vig.installed ? "encendido y activo" : "encendido, en espera") : "apagado"}${vig.avg_us !== null ? ` (${fmt(vig.avg_us, 0)} µs por evento, máx ${fmt(vig.max_us, 0)})` : ""}\n` : "") +
    `\n` + diagVerdict(diag.fps, pc, rtt, net, proc);
  api("/api/diag/raton", null, "GET").then((data) => {
    diag.pc = data;
    const vigBox = document.querySelector("#diag-vigilante");
    if (vigBox && data.vigilante) {
      vigBox.disabled = !data.vigilante.available;
      if (document.activeElement !== vigBox) vigBox.checked = !!data.vigilante.enabled;
    }
  }).catch(() => {});
  if (sock) {
    const view = new DataView(new ArrayBuffer(12));
    [80, 73, 78, 50].forEach((c, i) => view.setUint8(i, c)); // "PIN2": el PC añade sus horas
    view.setFloat64(4, performance.now(), true);
    const frame = new Uint8Array(view.buffer);
    pointerSocket.send(wireKey ? sealBytes(frame, wireKey) : frame);
  }
}, 1000);
const diagOn = document.querySelector("#diag-on");
const diagFreezeBtn = document.querySelector("#diag-freeze");
function diagShow(on) {
  const box = document.querySelector("#diag-out");
  if (box) box.hidden = !on;
  document.querySelector("#diag-tools").hidden = !on;
  document.querySelector("#diag-extra").hidden = !on;
  if (!on) { diag.hist = []; diag.frozen = null; }
  try { localStorage.setItem("lazo-fino", on ? "1" : "0"); } catch (_e) { /* sin almacenamiento */ }
}
function diagFreeze(on) {
  diag.frozen = on ? diag.hist.slice() : null;
  const box = document.querySelector("#diag-out");
  if (box) box.classList.toggle("frozen", !!on);
  if (diagFreezeBtn) diagFreezeBtn.textContent = on ? "Seguir" : "Congelar";
  if (on && box) box.textContent = "CONGELADO\n" + diagSummary(diag.frozen, Number(document.querySelector("#diag-win").value) || 10, diagMeta());
}
function diagMeta() {
  let aim = "normal";
  try { aim = localStorage.getItem("lazo-aim") || "normal"; } catch (_e) { /* nada */ }
  return { version: (document.querySelector("#about-version") || {}).textContent || window.LAZO_VERSION || "0.54", aim };
}
if (diagOn) {
  try {
    // 0.53: el antiguo modo de stats pasa a «Ajuste fino / stats»; se migra la clave antigua
    const old = localStorage.getItem("lazo-diag");
    if (old !== null && localStorage.getItem("lazo-fino") === null) localStorage.setItem("lazo-fino", old);
    localStorage.removeItem("lazo-diag");
    diagOn.checked = localStorage.getItem("lazo-fino") === "1";
  } catch (_e) { /* nada */ }
  diagShow(diagOn.checked);
  diagOn.addEventListener("change", () => diagShow(diagOn.checked));
  diagFreezeBtn.addEventListener("click", () => diagFreeze(!diag.frozen));
  document.querySelector("#diag-copy").addEventListener("click", () => {
    const secs = Number(document.querySelector("#diag-win").value) || 10;
    copyToPhone(diagSummary(diag.frozen || diag.hist, secs, diagMeta()), "Stats copiadas");
  });
  document.querySelector("#pad").addEventListener("pointerup", () => {
    const auto = document.querySelector("#diag-autofreeze");
    if (diagOn.checked && auto && auto.checked && !diag.frozen) window.setTimeout(() => diagFreeze(true), 1100);
  });
}
const vigBox = document.querySelector("#diag-vigilante");
if (vigBox) {
  vigBox.addEventListener("change", () => {
    api("/api/vigilante", { on: vigBox.checked }).then((st) => {
      if (diag.pc) diag.pc.vigilante = st;
    }).catch(() => {});
  });
}

function queueMove(dx, dy) {
  raw.x += dx;
  raw.y += dy;
  if (!aimFrame) aimFrame = requestAnimationFrame(applyAim);
}

function applyAim() {
  aimFrame = 0;
  const dx = raw.x;
  const dy = raw.y;
  raw = { x: 0, y: 0 };
  if (!dx && !dy) return;
  const gain = gainFor(dx, dy);
  acc.x += dx * gain;
  acc.y += dy * gain;
  flushPointer();
}

function connectPointer() {
  if (pointerSocket && (pointerSocket.readyState === 0 || pointerSocket.readyState === 1)) return;
  const query = new URLSearchParams(signHeaders("GET", "/ws", 0));
  const signed = query.has("X-Lazo-S")
    ? "?" + new URLSearchParams({ i: deviceId, t: query.get("X-Lazo-T"), n: query.get("X-Lazo-N"), s: query.get("X-Lazo-S") })
    : "";
  const url = `${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}/ws${signed}`;
  const sock = new WebSocket(url);
  pointerSocket = sock;
  sock.binaryType = "arraybuffer";
  sock.onopen = () => flushPointer();
  sock.onmessage = (ev) => {
    const data = new DataView(ev.data);
    if (data.byteLength >= 12 && data.getUint8(0) === 80) {
      const total = performance.now() - data.getFloat64(4, true);
      diag.rtt.push(total);
      if (diag.rtt.length > 10) diag.rtt.shift();
      if (data.byteLength === 28) {
        const proc = Math.max(0, data.getFloat64(20, true) - data.getFloat64(12, true));
        diag.proc.push(proc);
        diag.net.push(total - proc);
        if (diag.proc.length > 10) { diag.proc.shift(); diag.net.shift(); }
      }
    }
  };
  sock.onclose = () => {
    if (pointerSocket === sock) pointerSocket = null;
    window.setTimeout(refreshStatus, 600);
    window.setTimeout(refreshStatus, 2000);
  };
}

/* 0.50: ritmo de envío. Devuelve cuántos ms esperar antes del siguiente mensaje. */
const SEND_MIN_MS = 1000 / 60;
let sendMinMs = SEND_MIN_MS; // 0.53: «Envíos del móvil» en Ajuste fino (30/60/90/120 por segundo)
let lastSendAt = 0;
let sendTimer = 0;
function sendWait(now, buffered, last = lastSendAt, rtt = avg(diag.rtt)) {
  let gap = sendMinMs;
  if (buffered > 256) gap = 40;            // el navegador aún no ha soltado lo anterior
  else if (rtt !== null && rtt > 120) gap = 25; // eco alto: menos mensajes, más grandes
  return Math.max(0, Math.ceil(last + gap - now));
}
function flushPointer() {
  const dx = Math.trunc(acc.x);
  const dy = Math.trunc(acc.y);
  if (!dx && !dy) return;
  if (pointerSocket && pointerSocket.readyState === 1) {
    // 0.50: tasa fija (máx. 60/s) y freno si la red se atasca. Mientras espera, lo que
    // llega se suma en acc (nada se pierde) y sale en un solo mensaje.
    const wait = sendWait(performance.now(), pointerSocket.bufferedAmount);
    if (wait > 0) {
      if (!sendTimer) sendTimer = window.setTimeout(() => { sendTimer = 0; flushPointer(); }, wait);
      diag.merged += 1;
      return;
    }
    lastSendAt = performance.now();
    acc.x -= dx;
    acc.y -= dy;
    const t0 = performance.now();
    const view = new DataView(new ArrayBuffer(8));
    view.setInt32(0, dx, true);
    view.setInt32(4, dy, true);
    const frame = new Uint8Array(view.buffer);
    const wire = wireKey ? sealBytes(frame, wireKey) : frame;
    diag.sealSum += performance.now() - t0;
    diag.sealN += 1;
    pointerSocket.send(wire);
    diagNote(dx, dy, "ws");
    return;
  }
  if (moveFlight) return;
  acc.x -= dx;
  acc.y -= dy;
  moveFlight = true;
  diagNote(dx, dy, "http");
  api("/api/move", { dx, dy })
    .catch(() => {})
    .finally(() => {
      moveFlight = false;
      flushPointer();
    });
}

let scrollAcc = 0;
let scrollFlight = false;
let scrollLive = false;

function flushScroll() {
  if (scrollFlight || !scrollLive) return;
  const dy = scrollAcc;
  scrollAcc = 0;
  if (!dy) return;
  scrollFlight = true;
  api("/api/scroll", { dy })
    .catch(() => {})
    .finally(() => {
      scrollFlight = false;
      if (scrollLive && scrollAcc) flushScroll();
    });
}

function onPadMove(event) {
  event.preventDefault();
  const prev = pointers.get(event.pointerId);
  if (!prev) return;
  const samples = typeof event.getCoalescedEvents === "function" ? event.getCoalescedEvents() : [event];
  let x = prev.x;
  let y = prev.y;
  for (const sample of samples) {
    const dx = sample.clientX - x;
    const dy = sample.clientY - y;
    x = sample.clientX;
    y = sample.clientY;
    if (pointers.size >= 2 || gesture === "scroll") continue;
    travel += Math.hypot(dx, dy);
    if (travel > 6) gesture = "move";
    if (dx || dy) queueMove(dx, dy);
  }
  pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
  const finger = document.querySelector("#finger");
  if (finger && pointers.size === 1) {
    const box = pad.getBoundingClientRect();
    finger.hidden = false;
    finger.style.left = `${event.clientX - box.left}px`;
    finger.style.top = `${event.clientY - box.top}px`;
    leaveCrumb(event.clientX - box.left, event.clientY - box.top);
  }
  if (pointers.size >= 2 || gesture === "scroll") {
    gesture = "scroll";
    scrollLive = true;
    const dy = event.clientY - prev.y;
    if (dy) {
      scrollAcc += dy;
      flushScroll();
    }
  }
}

pad.addEventListener("pointerdown", (event) => {
  event.preventDefault();
  connectPointer();
  pad.setPointerCapture(event.pointerId);
  pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
  if (pointers.size === 1) {
    gesture = "tap";
    travel = 0;
    lastSample = 0;
    window.clearInterval(poll);
  } else {
    gesture = "scroll";
    scrollLive = true;
  }
});

if ("onpointerrawupdate" in window) {
  pad.addEventListener("pointerrawupdate", onPadMove);
} else {
  pad.addEventListener("pointermove", onPadMove);
}

function endPointer(event) {
  pointers.delete(event.pointerId);
  if (pointers.size > 0) return;
  scrollLive = false;
  scrollAcc = 0;
  if (gesture === "tap") api("/api/click", { button: "left" }).catch((err) => say(err.message));
  // 0.51: aviso de fin de toque (para la predicción y la inercia), tras soltar lo pendiente
  if (gesture === "move") window.setTimeout(() => api("/api/fin", {}).catch(() => {}), 60);
  gesture = "tap";
  travel = 0;
  const finger = document.querySelector("#finger");
  if (finger) finger.hidden = true;
  poll = window.setInterval(refreshStatus, 4000);
}

pad.addEventListener("pointerup", endPointer);
pad.addEventListener("pointercancel", endPointer);

const left = document.querySelector("#btn-left");
left.addEventListener("pointerdown", (event) => {
  event.currentTarget.setPointerCapture(event.pointerId);
  api("/api/down", { button: "left" }).catch((err) => say(err.message));
});
left.addEventListener("pointerup", () => {
  api("/api/up", { button: "left" }).catch((err) => say(err.message));
});
document.querySelector("#btn-right").addEventListener("click", () => {
  api("/api/click", { button: "right" }).catch((err) => say(err.message));
});

const nativeType = document.querySelector("#native-type");
let lastTyped = "";
const typeButton = document.querySelector("#btn-type");
typeButton.addEventListener("click", () => {
  const show = keys.hidden;
  keys.hidden = !show;
  typeButton.classList.toggle("on", show);
  if (show && !keys.childElementCount) paintKeys();
});
nativeType.addEventListener("blur", () => {
  caretWas = false;
});

async function watchCaret() {
  if (document.hidden || tab !== "mouse") return;
  try {
    const res = await lzFetch("/api/caret");
    if (res.status === 401) return;
    const data = await readBody(res);
    const typing = !!data.typing;
    const write = document.querySelector("#caret-write");
    if (typing && !caretWas) {
      caretWas = true;
      lastTyped = "";
      nativeType.value = "";
      nativeType.focus();
      write.hidden = document.activeElement === nativeType;
    }
    if (!typing && caretWas) {
      caretWas = false;
      nativeType.blur();
      write.hidden = true;
    }
  } catch (_err) {}
}

document.querySelector("#caret-write").addEventListener("click", () => {
  lastTyped = "";
  nativeType.value = "";
  nativeType.focus();
  document.querySelector("#caret-write").hidden = true;
});
nativeType.addEventListener("input", () => {
  const value = nativeType.value;
  if (value.startsWith(lastTyped)) {
    const extra = value.slice(lastTyped.length);
    if (extra) api("/api/text", { text: extra }).catch((err) => say(err.message));
  } else if (lastTyped.startsWith(value)) {
    const removed = lastTyped.length - value.length;
    for (let i = 0; i < removed; i += 1) api("/api/key", { key: "Backspace" }).catch(() => {});
  } else if (value) {
    api("/api/text", { text: value }).catch((err) => say(err.message));
  }
  lastTyped = value;
});

document.querySelector("#vol-down").addEventListener("click", async () => {
  try {
    await api("/api/volume", { delta: -1 });
    say("Volumen bajado");
  } catch (err) {
    say(err.message);
  }
});
document.querySelector("#vol-up").addEventListener("click", async () => {
  try {
    await api("/api/volume", { delta: 1 });
    say("Volumen subido");
  } catch (err) {
    say(err.message);
  }
});
document.querySelector("#vol-mute").addEventListener("click", async () => {
  try {
    await api("/api/volume", { delta: 0 });
    say("Volumen muteado");
  } catch (err) {
    say(err.message);
  }
});

const rows = [
  "1234567890",
  "qwertyuiop",
  "asdfghjklñ",
  "zxcvbnm,.-",
];
const shiftMap = {
  1: "!", 2: '"', 3: "·", 4: "$", 5: "%", 6: "&", 7: "/", 8: "(", 9: ")", 0: "=",
  ",": ";", ".": ":", "-": "_",
};
let shift = false;
const keys = document.querySelector("#keys");

function glyph(key) {
  if (!shift) return key;
  if (shiftMap[key]) return shiftMap[key];
  return key.toLocaleUpperCase("es");
}

function addKey(parent, label, onPress, className) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  if (className) button.className = className;
  button.addEventListener("click", onPress);
  parent.append(button);
  return button;
}

function sendKey(key) {
  api("/api/key", { key }).catch((err) => say(err.message));
  if (shift && key.length === 1) {
    shift = false;
    paintKeys();
  }
}

function paintKeys() {
  keys.replaceChildren();
  rows.forEach((row) => {
    const line = document.createElement("div");
    line.className = "keyrow";
    [...row].forEach((key) => {
      const shown = glyph(key);
      addKey(line, shown, () => sendKey(shown));
    });
    keys.append(line);
  });
  const special = document.createElement("div");
  special.className = "special";
  const mayus = addKey(special, "Aa", () => {
    shift = !shift;
    paintKeys();
  });
  if (shift) mayus.classList.add("primary");
  addKey(special, "espacio", () => sendKey(" "));
  addKey(special, "⌫", () => sendKey("Backspace"));
  addKey(special, "↵", () => sendKey("Enter"));
  keys.append(special);
  const arrows = document.createElement("div");
  arrows.className = "arrows";
  [["←", "ArrowLeft"], ["↑", "ArrowUp"], ["↓", "ArrowDown"], ["→", "ArrowRight"]].forEach(
    ([label, key]) => addKey(arrows, label, () => sendKey(key)),
  );
  keys.append(arrows);
}

document.querySelector("#phrase") && document.querySelector("#phrase").addEventListener("submit", (event) => {
  event.preventDefault();
  const input = document.querySelector("#phrase-input");
  const text = input.value;
  if (!text) return;
  api("/api/text", { text })
    .then(() => {
      input.value = "";
      say("Texto enviado");
    })
    .catch((err) => say(err.message));
});

let screensInfo = null;

async function loadScreens() {
  const count = document.querySelector("#screen-count");
  try {
    screensInfo = await api("/api/screens", null, "GET");
  } catch (_err) {
    screensInfo = { count: 0, screens: [], can_move: false };
  }
  const n = screensInfo.count || 0;
  count.textContent = n ? `Pantallas: ${n}` : "Pantallas: ?";
  const box = document.querySelector("#screen-buttons");
  const note = document.querySelector("#screen-note");
  box.replaceChildren();
  if (screensInfo.can_move) {
    note.textContent = "Elige la pantalla de destino";
    screensInfo.screens.forEach((scr) => {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = `Pantalla ${scr.n}${scr.primary ? " (principal)" : ""}`;
      button.addEventListener("click", () => {
        if (!winId) {
          say("Primero toca una ventana de la lista");
          return;
        }
        api("/api/screen", { id: winId, screen: scr.n }).then((data) => say(data.detail || `A la pantalla ${scr.n}`)).catch((err) => say(err.message));
      });
      box.append(button);
    });
  } else {
    note.textContent = n === 1 ? "Solo hay una pantalla conectada" : "Mover entre pantallas: no disponible en este sistema";
  }
  return screensInfo;
}

let winRows = [];
let winTabsFor = "";

function winFolded() {
  try {
    const v = JSON.parse(localStorage.getItem("lazo-win-folded") || "[]");
    return Array.isArray(v) ? v.filter((x) => typeof x === "string") : [];
  } catch (_err) {
    return [];
  }
}

function winHue(name) {
  let h = 0;
  for (const ch of name) h = (h * 31 + ch.codePointAt(0)) % 360;
  return h;
}

let winIcons = {};

function winBadge(app, key) {
  const src = key && winIcons[key];
  if (src) {
    const img = document.createElement("img");
    img.className = "win-icon";
    img.alt = "";
    img.src = src;
    return img;
  }
  const badge = document.createElement("span");
  badge.className = "win-badge";
  badge.textContent = (app.match(/[\p{L}\p{N}]/u) || ["?"])[0].toUpperCase();
  badge.style.background = `hsl(${winHue(app)} 45% 32%)`;
  return badge;
}

/* Tocar una ventana: al frente y maximizada. Debajo salen sus acciones. */
function pickWindow(win, button) {
  winId = win.id;
  document.querySelectorAll("#windows .picked").forEach((el) => el.classList.remove("picked"));
  if (button) {
    button.classList.add("picked");
    const panel = document.querySelector("#win-panel");
    const li = button.closest("li");
    if (li) li.after(panel);
    panel.hidden = false;
    document.querySelector("#win-move").hidden = true;
  }
  showTabs(win);
  api("/api/window", { id: win.id, action: "open" })
    .then((data) => say((data && data.detail) || "Ventana maximizada"))
    .catch((err) => say(err.message));
}

function holdTitle(button, title) {
  let held = 0;
  button.addEventListener("pointerdown", () => {
    held = window.setTimeout(() => say(title), 550);
  });
  ["pointerup", "pointercancel", "pointerleave"].forEach((ev) => button.addEventListener(ev, () => window.clearTimeout(held)));
}

function renderWindows() {
  const list = document.querySelector("#windows");
  const panel = document.querySelector("#win-panel");
  const query = document.querySelector("#win-filter").value.trim().toLowerCase();
  const folded = new Set(winFolded());
  const groups = new Map();
  winRows.forEach((win) => {
    const app = win.app || "Otras";
    const hay = `${win.title} ${app}`.toLowerCase();
    if (query && !hay.includes(query)) return;
    if (!groups.has(app)) groups.set(app, []);
    groups.get(app).push(win);
  });
  panel.hidden = true;
  list.after(panel);
  list.replaceChildren();
  let pickedButton = null;
  [...groups.keys()].sort((x, y) => groups.get(y).length - groups.get(x).length || x.localeCompare(y)).forEach((app) => {
    const rows = groups.get(app);
    if (rows.length === 1) {
      /* Una sola ventana: un botón directo, sin desplegar. */
      const win = rows[0];
      const li = document.createElement("li");
      li.className = "win-group";
      const button = document.createElement("button");
      button.type = "button";
      button.className = "win-group-head win-single";
      const text = document.createElement("span");
      text.className = "win-single-text";
      const name = document.createElement("span");
      name.className = "win-app";
      name.textContent = app;
      const sub = document.createElement("small");
      sub.className = "win-sub";
      sub.textContent = win.short && win.short !== app ? win.short : "";
      sub.dir = "auto";
      text.append(name, sub);
      button.append(winBadge(app, win.icon), text);
      button.title = win.title;
      if (win.active) button.classList.add("active");
      if (win.id === winId) {
        button.classList.add("picked");
        pickedButton = button;
      }
      holdTitle(button, win.title);
      button.addEventListener("click", () => pickWindow(win, button));
      li.append(button);
      list.append(li);
      return;
    }
    const head = document.createElement("li");
    head.className = "win-group";
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "win-group-head";
    const name = document.createElement("span");
    name.className = "win-app";
    name.textContent = app;
    const count = document.createElement("span");
    count.className = "win-count";
    count.textContent = String(rows.length);
    const open = !folded.has(app) || !!query;
    toggle.setAttribute("aria-expanded", String(open));
    toggle.append(winBadge(app, rows[0].icon), name, count);
    toggle.addEventListener("click", () => {
      const now = new Set(winFolded());
      if (now.has(app)) now.delete(app);
      else now.add(app);
      localStorage.setItem("lazo-win-folded", JSON.stringify([...now].slice(-60)));
      renderWindows();
    });
    head.append(toggle);
    list.append(head);
    if (!open) return;
    rows.forEach((win) => {
      const item = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.className = "win-row";
      button.textContent = win.short || win.title;
      button.dir = "auto";
      button.title = win.title;
      if (win.active) button.classList.add("active");
      if (win.id === winId) {
        button.classList.add("picked");
        pickedButton = button;
      }
      holdTitle(button, win.title);
      button.addEventListener("click", () => pickWindow(win, button));
      item.append(button);
      list.append(item);
    });
  });
  if (pickedButton) {
    pickedButton.closest("li").after(panel);
    panel.hidden = false;
  }
  if (!list.children.length) {
    const empty = document.createElement("li");
    empty.className = "win-empty";
    empty.textContent = query ? "Ninguna ventana coincide" : "No veo ventanas";
    list.append(empty);
  }
}

async function showTabs(win) {
  const box = document.querySelector("#win-tabs");
  const ul = document.querySelector("#win-tabs-list");
  if (!win || !win.tabs) {
    box.hidden = true;
    winTabsFor = "";
    return;
  }
  box.hidden = false;
  winTabsFor = win.id;
  document.querySelector("#win-tabs-app").textContent = win.app;
  ul.replaceChildren();
  try {
    const data = await api("/api/tabs", { id: win.id });
    if (winTabsFor !== win.id) return;
    const tabs = Array.isArray(data.tabs) ? data.tabs : [];
    tabs.forEach((tab) => {
      const li = document.createElement("li");
      const b = document.createElement("button");
      b.type = "button";
      b.className = "win-row";
      b.textContent = tab.title;
      b.dir = "auto";
      b.title = tab.title;
      if (tab.active) b.classList.add("active");
      b.addEventListener("click", () => {
        api("/api/tab", { id: win.id, action: "go", index: tab.i })
          .then((res) => {
            say(res.detail || "Pestaña cambiada");
            ul.querySelectorAll(".win-row").forEach((el) => el.classList.remove("active"));
            b.classList.add("active");
          })
          .catch((err) => say(err.message));
      });
      li.append(b);
      ul.append(li);
    });
    ul.hidden = !tabs.length;
  } catch (_err) {
    ul.hidden = true;
  }
}

let winLoading = false;
async function loadWindows() {
  if (winLoading) return;
  winLoading = true;
  loadScreens();
  try {
    const data = await api("/api/windows", null, "GET");
    winRows = Array.isArray(data.windows) ? data.windows : [];
    if (data.icons && typeof data.icons === "object") {
      for (const [k, v] of Object.entries(data.icons)) if (/^data:image\/(png|svg\+xml);base64,/.test(v)) winIcons[k] = v;
    }
    if (data.icons_pending && !loadWindows.retried) {
      loadWindows.retried = true; /* los iconos llegan en segundo plano: una vuelta más */
      window.setTimeout(() => { if (tab === "windows") loadWindows(); }, 2500);
    } else if (!data.icons_pending) loadWindows.retried = false;
    if (!winRows.some((w) => w.id === winId)) {
      const front = winRows.find((w) => w.active);
      winId = front ? front.id : "";
    }
    renderWindows();
    const picked = winRows.find((w) => w.id === winId);
    showTabs(picked);
  } catch (err) {
    say(err.message);
  } finally {
    winLoading = false;
  }
}

document.querySelector("#win-filter").addEventListener("input", renderWindows);

document.querySelectorAll("[data-tab]").forEach((button) => {
  button.addEventListener("click", () => {
    if (!winTabsFor) return;
    const id = winTabsFor;
    api("/api/tab", { id, action: button.dataset.tab })
      .then((res) => {
        say(res.detail || "Pestaña cambiada");
        const win = winRows.find((w) => w.id === id);
        window.setTimeout(() => showTabs(win), 400);
      })
      .catch((err) => say(err.message));
  });
});

document.querySelector("#win-refresh").addEventListener("click", loadWindows);

document.querySelector("#win-move-open").addEventListener("click", () => {
  if (!winId) {
    say("Primero toca una ventana de la lista");
    return;
  }
  const n = (screensInfo && screensInfo.count) || 0;
  if (n === 2 && screensInfo.can_move) {
    /* Con dos pantallas, a la otra directamente. */
    api("/api/screen", { id: winId, screen: 0 }).then((data) => say(data.detail || "Pantalla cambiada")).catch((err) => say(err.message));
    return;
  }
  const panel = document.querySelector("#win-move");
  panel.hidden = !panel.hidden;
});

document.querySelectorAll("[data-win]").forEach((button) => {
  button.addEventListener("click", () => {
    if (!winId) {
      say("Primero toca una ventana de la lista");
      return;
    }
    const action = button.dataset.win;
    const names = {
      focus: "Ventana al frente",
      toggle_max: "Maximizar / restaurar",
      snap_left: "Ventana a la izquierda",
      snap_right: "Ventana a la derecha",
      close: "Ventana cerrada",
    };
    api("/api/window", { id: winId, action })
      .then((data) => {
        say((data && data.detail) || names[action] || "Ventana");
        if (action === "close") window.setTimeout(loadWindows, 600);
      })
      .catch((err) => say(err.message));
  });
});

async function loadSystem() {
  let caps = screensInfo;
  try {
    caps = await api("/api/screens", null, "GET");
  } catch (_err) {
    return;
  }
  const bright = !!caps.brightness;
  document.querySelector("#bright-row").hidden = !bright;
  document.querySelector("#bright-na").hidden = bright;
  document.querySelector("#sys-lock").hidden = !caps.lock;
  const swap = document.querySelector("#sys-swap");
  const note = document.querySelector("#sys-swap-note");
  const pick = document.querySelector("#sys-swap-pick");
  const count = Number(caps.count || 0);
  pick.replaceChildren();
  pick.hidden = true;
  if (!caps.swap) {
    swap.disabled = true;
    note.textContent = "Intercambiar pantallas: no disponible en este sistema";
  } else if (count < 2) {
    swap.disabled = true;
    swap.textContent = "Solo hay una pantalla";
    note.textContent = "";
  } else {
    swap.disabled = false;
    swap.textContent = count === 2 ? "Intercambiar pantallas 1 ⇄ 2" : "Intercambiar pantallas…";
    note.textContent = "Las ventanas de una pantalla pasan a la otra, y al revés.";
    if (count > 2) {
      for (const [x, y] of [[1, 2], [1, 3], [2, 3]]) {
        const b = document.createElement("button");
        b.type = "button";
        b.textContent = `${x} ⇄ ${y}`;
        b.addEventListener("click", () => doSwap(x, y));
        pick.append(b);
      }
    }
  }
  swap.dataset.count = String(count);
}

function doSwap(a, b) {
  api("/api/system", { action: "swap_screens", a, b }).then((data) => say(data.detail || "Hecho")).catch((err) => say(err.message));
}

document.querySelector("#sys-swap").addEventListener("click", (event) => {
  const count = Number(event.currentTarget.dataset.count || 0);
  if (count > 2) {
    const pick = document.querySelector("#sys-swap-pick");
    pick.hidden = !pick.hidden;
    return;
  }
  doSwap(1, 2);
});

/* Diálogo propio (confirm() del navegador falla o se ve mal en algunos móviles). */
function askConfirm(title, text, yes) {
  return new Promise((resolve) => {
    const box = document.querySelector("#confirm");
    document.querySelector("#confirm-title").textContent = title;
    document.querySelector("#confirm-text").textContent = text;
    const ok = document.querySelector("#confirm-yes");
    const no = document.querySelector("#confirm-no");
    ok.textContent = yes;
    box.hidden = false;
    const done = (value) => {
      box.hidden = true;
      ok.onclick = null;
      no.onclick = null;
      box.onclick = null;
      resolve(value);
    };
    ok.onclick = () => done(true);
    no.onclick = () => done(false);
    box.onclick = (event) => { if (event.target === box) done(false); };
  });
}

document.querySelector("#sys-lock").addEventListener("click", async () => {
  const ok = await askConfirm("¿Bloquear el PC?", "Se bloqueará la sesión del PC; para volver tendrás que desbloquearlo allí.", "Bloquear");
  if (!ok) return;
  api("/api/system", { action: "lock" }).then((data) => say(data.detail || "Hecho")).catch((err) => say(err.message));
});

document.querySelectorAll("[data-sys]").forEach((button) => {
  button.addEventListener("click", () => {
    const action = button.dataset.sys;
    api("/api/system", { action }).then((data) => say(data.detail || "Hecho")).catch((err) => say(err.message));
  });
});

const ICON_PLAY = '<svg viewBox="0 0 24 24" width="28" height="28" aria-hidden="true"><path d="M7 4.5v15L20 12z" fill="currentColor"/></svg>';
const ICON_PAUSE = '<svg viewBox="0 0 24 24" width="28" height="28" aria-hidden="true"><rect x="6" y="4.5" width="4.2" height="15" rx="1" fill="currentColor"/><rect x="13.8" y="4.5" width="4.2" height="15" rx="1" fill="currentColor"/></svg>';
const mediaState = { yt: { playing: null, hold: 0, busy: false }, sp: { playing: null, hold: 0, busy: false } };

/* Si suena, el botón enseña pausa; si está en pausa, enseña play. */
function setPlay(prefix, playing) {
  const button = document.querySelector(`#${prefix}-play`);
  mediaState[prefix].playing = playing;
  button.innerHTML = playing ? ICON_PAUSE : ICON_PLAY;
  button.setAttribute("aria-label", playing ? "Pausar" : "Reproducir");
  button.dataset.playing = playing ? "1" : "0";
}

function cleanMediaTitle(text) {
  return String(text || "")
    .replace(/\s*[-–—]\s*(Google Chrome|Mozilla Firefox|Microsoft\u200b?\s*Edge|Brave|Opera|Chromium|Vivaldi)\s*$/i, "")
    .replace(/\s*[-–—]\s*YouTube\s*$/i, "")
    .replace(/^\(\d+\)\s*/, "")
    .trim();
}

/* 0.54: el título cabe en 2 líneas; si sobra, se quitan palabras ENTERAS del final y se
   pone «…». Nunca se corta una palabra por la mitad. */
function fitWords(el, text) {
  el.textContent = text;
  if (!el.clientHeight || el.scrollHeight <= el.clientHeight + 1) return text;
  const words = text.split(/\s+/);
  let lo = 1, hi = words.length - 1, best = words[0] + "…";
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    el.textContent = words.slice(0, mid).join(" ") + "…";
    if (el.scrollHeight <= el.clientHeight + 1) { best = el.textContent; lo = mid + 1; } else hi = mid - 1;
  }
  el.textContent = best;
  return best;
}

function setMediaTitle(prefix, text) {
  const el = document.querySelector(`#${prefix}-title`);
  const clean = prefix === "yt" ? cleanMediaTitle(text) : String(text || "");
  if (!clean || el.title === clean) return;
  el.title = clean;
  fitWords(el, clean);
}

window.addEventListener("resize", () => {
  ["yt", "sp"].forEach((prefix) => {
    const el = document.querySelector(`#${prefix}-title`);
    if (el && el.title) fitWords(el, el.title);
  });
});

function applyMedia(prefix, data) {
  if (!data) return;
  if (data.title) setMediaTitle(prefix, data.title);
  if (typeof data.level === "number" && !(prefix === "yt" && ytVolDrag)) setLevel(prefix, data.level, prefix === "yt" ? data.vol_real : undefined);
  if (prefix === "yt" && typeof data.muted === "boolean") document.querySelector("#yt-mute").classList.toggle("muted", data.muted);
  if (prefix === "yt" && typeof data.rate === "number" && !ytSpeedDrag && Date.now() > ytSpeedHold) showSpeed(data.rate);
  if (typeof data.playing === "boolean" && Date.now() > mediaState[prefix].hold) setPlay(prefix, data.playing);
}

/* 0.65: barra de progreso del vídeo del PC. La posición, la duración y la velocidad vienen de
   los controles multimedia de Windows; entre sondeo y sondeo avanza sola. Al arrastrar se ve
   a qué minuto vas y solo se salta al soltar. */
const ytPos = { pos: 0, len: 0, at: 0, playing: false, rate: 1, drag: false, hold: 0 };
let ytVolDrag = false;
let ytSpeedDrag = false;
let ytSpeedHold = 0;
let ytTick = 0;

function fmtTime(seconds) {
  const total = Math.max(0, Math.floor(Number(seconds) || 0));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const sec = String(total % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
}

function ytPosNow() {
  if (!ytPos.playing) return ytPos.pos;
  const now = ytPos.pos + ((Date.now() - ytPos.at) / 1000) * (ytPos.rate || 1);
  return ytPos.len ? Math.min(ytPos.len, now) : now;
}

function drawYtPos() {
  const bar = document.querySelector("#yt-pos");
  const nowEl = document.querySelector("#yt-pos-now");
  const lenEl = document.querySelector("#yt-pos-len");
  if (!ytPos.len) {
    bar.disabled = true;
    bar.max = "0";
    bar.value = "0";
    nowEl.textContent = "–:––";
    lenEl.textContent = "–:––";
    return;
  }
  bar.disabled = false;
  bar.max = String(Math.round(ytPos.len));
  lenEl.textContent = fmtTime(ytPos.len);
  if (!ytPos.drag) {
    const now = ytPosNow();
    bar.value = String(Math.round(now));
    nowEl.textContent = fmtTime(now);
  }
}

function setYtPos(data) {
  if (!data || ytPos.drag || Date.now() < ytPos.hold) return;
  if (data.real && typeof data.pos === "number" && Number(data.len) > 0) {
    ytPos.pos = data.pos;
    ytPos.len = Number(data.len);
    ytPos.at = Date.now();
    ytPos.playing = data.playing === true;
    ytPos.rate = typeof data.rate === "number" && data.rate > 0 ? data.rate : 1;
  } else if (data.missing || data.real === false) {
    ytPos.len = 0;
  }
  drawYtPos();
}

function ytTickWatch(on) {
  window.clearInterval(ytTick);
  ytTick = on ? window.setInterval(drawYtPos, 500) : 0;
}

document.querySelector("#yt-pos").addEventListener("input", (event) => {
  ytPos.drag = true;
  const to = Number(event.target.value);
  const preview = document.querySelector("#yt-pos-preview");
  preview.textContent = `Ir a ${fmtTime(to)} de ${fmtTime(ytPos.len)}`;
  preview.hidden = false;
  document.querySelector("#yt-pos-now").textContent = fmtTime(to);
});

document.querySelector("#yt-pos").addEventListener("change", async (event) => {
  const to = Number(event.target.value);
  const preview = document.querySelector("#yt-pos-preview");
  ytPos.drag = false;
  ytPos.pos = to;
  ytPos.at = Date.now();
  ytPos.hold = Date.now() + 3000; /* que el siguiente sondeo no la devuelva atrás */
  drawYtPos();
  try {
    const data = await api("/api/youtube", { action: "seek", to });
    say(`YouTube en ${fmtTime(data.pos ?? to)}`);
  } catch (err) {
    ytPos.hold = 0;
    say(err.message);
  } finally {
    window.setTimeout(() => { preview.hidden = true; }, 900);
  }
});

/* Sondeo ligero mientras YouTube o Spotify están a la vista: título y play/pausa solos. */
let mediaTimer = 0;
async function mediaPoll() {
  if (document.hidden || app.hidden || (tab !== "youtube" && tab !== "spotify")) return;
  const prefix = tab === "youtube" ? "yt" : "sp";
  const st = mediaState[prefix];
  if (st.busy || Date.now() < st.hold) return;
  st.busy = true;
  try {
    const data = await api(prefix === "yt" ? "/api/youtube" : "/api/spotify", { action: "status" });
    if (tab === (prefix === "yt" ? "youtube" : "spotify")) {
      if (data.missing) setMediaTitle(prefix, "Abre YouTube en el PC");
      applyMedia(prefix, data);
      if (prefix === "yt" && typeof data.full === "boolean") setYtFull(data.full);
      if (prefix === "yt") setYtPos(data);
    }
  } catch (_err) {
    /* sin ruido: el siguiente sondeo lo intenta otra vez */
  } finally {
    st.busy = false;
  }
}
function mediaWatch(on) {
  window.clearInterval(mediaTimer);
  mediaTimer = 0;
  ytTickWatch(on && tab === "youtube");
  if (on) {
    mediaPoll();
    mediaTimer = window.setInterval(mediaPoll, 2500);
  }
}

function mediaButtons(attr, prefix, path, label) {
  document.querySelectorAll(`[data-${attr}]`).forEach((button) => {
    button.addEventListener("click", async () => {
      const action = button.dataset[attr];
      const st = mediaState[prefix];
      let wanted = null;
      if (action === "play") {
        wanted = !st.playing;
        setPlay(prefix, wanted); /* al momento, sin esperar al PC */
        st.hold = Date.now() + 2500;
      }
      try {
        const data = await api(path, { action });
        if (action === "play") {
          st.hold = Date.now() + 1200;
          if (typeof data.playing === "boolean") {
            setPlay(prefix, data.playing);
          }
          delete data.playing;
        }
        applyMedia(prefix, data);
        if (action === "play") {
          say(st.playing ? `${label} en play` : `${label} en pausa`);
        } else if (action === "mute") {
          button.classList.toggle("muted");
          say(button.classList.contains("muted") ? `${label} silencio` : `${label} con sonido`);
        } else {
          const names = {
            prev: data.detail && data.detail !== label ? data.detail : `${label} anterior`,
            next: `${label} siguiente`,
            back: "YouTube −10 s",
            forward: "YouTube +10 s",
            home: "YouTube inicio",
            theater: "YouTube cine",
            captions: "YouTube subtítulos",
            subs_up: "Subtítulos más grandes",
            subs_down: "Subtítulos más pequeños",
          };
          say(names[action] || label);
          if (action === "prev" || action === "next") window.setTimeout(mediaPoll, 1500);
        }
      } catch (err) {
        if (action === "play" && wanted !== null) setPlay(prefix, !wanted);
        st.hold = 0;
        say(err.message);
      }
    });
  });
}
mediaButtons("yt", "yt", "/api/youtube", "YouTube");

/* 0.46: Pantalla completa del vídeo en el PC, con alternar para salir. */
function setYtFull(on) {
  const b = document.querySelector("#yt-full");
  b.classList.toggle("on", on);
  b.setAttribute("aria-pressed", on ? "true" : "false");
  document.querySelector("#yt-full-label").textContent = on ? "Salir de pantalla completa" : "Pantalla completa";
}
document.querySelector("#yt-full").addEventListener("click", async () => {
  const b = document.querySelector("#yt-full");
  b.disabled = true;
  try {
    const data = await api("/api/youtube", { action: "fullscreen" });
    setYtFull(Boolean(data.full));
    say(data.full ? "YouTube a pantalla completa" : "YouTube sin pantalla completa");
  } catch (err) {
    say(err.message);
  } finally {
    b.disabled = false;
  }
});
/* 0.65: «Seguir viendo en el móvil». El PC pausa el vídeo y da su dirección en el segundo
   donde iba. La APK (App 2) lo abre fuera, en Brave si está instalado; en el navegador del
   móvil se abre en una pestaña nueva (se pide al tocar, para que no la bloquee). */
document.querySelector("#yt-movil").addEventListener("click", async () => {
  const b = document.querySelector("#yt-movil");
  const link = document.querySelector("#yt-movil-link");
  const appBridge = window.LaZooApp;
  const native = Boolean(appBridge && typeof appBridge.abrirFuera === "function");
  if (appBridge && !native) {
    say("Para seguir en el móvil hace falta la app nueva de LaZoo (App 2)");
    return;
  }
  let tabRef = null;
  if (!native) {
    try { tabRef = window.open("", "_blank"); } catch (_err) { tabRef = null; }
  }
  b.disabled = true;
  link.hidden = true;
  try {
    const data = await api("/api/youtube", { action: "handoff" });
    if (data.paused) setPlay("yt", false);
    const where = data.t ? ` en ${fmtTime(data.t)}` : "";
    if (native && typeof appBridge.abrirFuera === "function") {
      const how = appBridge.abrirFuera(data.url, "com.brave.browser");
      say(how === "paquete" ? `Sigue en Brave${where}` : how ? `Sigue en el navegador${where}` : "No encontré un navegador en el móvil");
    } else if (tabRef) {
      tabRef.location.href = data.url;
      say(`Sigue en el móvil${where}`);
    } else {
      link.href = data.url;
      link.hidden = false;
      say("Toca «Abrir el vídeo en este móvil»");
    }
  } catch (err) {
    if (tabRef) tabRef.close();
    say(err.message);
  } finally {
    b.disabled = false;
  }
});

mediaButtons("sp", "sp", "/api/spotify", "Spotify");
setPlay("yt", false);
setPlay("sp", false);

function setLevel(prefix, level, real) {
  document.querySelector(`#${prefix}-vol`).value = String(level);
  /* 0.65: «≈» si es lo que recuerda LaZoo y no el volumen leído del vídeo */
  document.querySelector(`#${prefix}-level`).textContent = real === false ? `≈${level}` : String(level);
}

document.querySelector("#yt-vol").addEventListener("input", () => { ytVolDrag = true; });
document.querySelector("#yt-vol").addEventListener("change", async (event) => {
  ytVolDrag = false;
  try {
    const data = await api("/api/youtube", { action: "volume", level: Number(event.target.value) });
    if (typeof data.level === "number") setLevel("yt", data.level, data.vol_real);
    say(`Volumen YouTube ${data.level ?? event.target.value}`);
  } catch (err) {
    say(err.message);
  }
});

const YT_SPEEDS = [1, 1.25, 1.5, 2];
const YT_SPEED_LABELS = ["1.0", "1.25", "1.50", "2"];

/* 0.65: muestra la velocidad REAL del vídeo (la que publica Windows), aunque no sea uno de los
   cuatro puntos de la barra (0.75, 1.75…): la barra va al más cercano y el número dice la de verdad. */
function showSpeed(rate) {
  const r = Number(rate);
  if (!(r > 0)) return;
  const index = YT_SPEEDS.findIndex((item) => Math.abs(item - r) < 0.001);
  let near = 0;
  YT_SPEEDS.forEach((item, i) => { if (Math.abs(item - r) < Math.abs(YT_SPEEDS[near] - r)) near = i; });
  document.querySelector("#yt-speed").value = String(index < 0 ? near : index);
  document.querySelector("#yt-speed-label").textContent = index < 0 ? String(Math.round(r * 100) / 100) : YT_SPEED_LABELS[index];
}

document.querySelector("#yt-speed").addEventListener("input", (event) => {
  ytSpeedDrag = true;
  document.querySelector("#yt-speed-label").textContent = YT_SPEED_LABELS[Number(event.target.value)] || "1.0";
});

document.querySelector("#yt-speed").addEventListener("change", async (event) => {
  ytSpeedDrag = false;
  ytSpeedHold = Date.now() + 3000;
  const rate = YT_SPEEDS[Number(event.target.value)];
  try {
    const data = await api("/api/youtube", { action: "speed", rate });
    if (typeof data.rate === "number") showSpeed(data.rate);
    say(`Velocidad YouTube ${YT_SPEED_LABELS[Number(event.target.value)] || "1.0"}`);
  } catch (err) {
    say(err.message);
  }
});

document.querySelector("#sp-vol").addEventListener("change", async (event) => {
  try {
    const data = await api("/api/spotify", { action: "volume", level: Number(event.target.value) });
    if (typeof data.level === "number") setLevel("sp", data.level);
    if (data.title) document.querySelector("#sp-title").textContent = data.title;
    say(`Volumen Spotify ${data.level ?? event.target.value}`);
  } catch (err) {
    say(err.message);
  }
});

document.querySelector("#yt-search").addEventListener("submit", async (event) => {
  event.preventDefault();
  const query = document.querySelector("#yt-q").value.trim();
  if (!query) return;
  try {
    const data = await api("/api/youtube", { action: "search", query });
    const list = document.querySelector("#yt-results");
    list.replaceChildren();
    for (const item of data.results || []) {
      const row = document.createElement("li");
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = item.title;
      button.addEventListener("click", () => {
        api("/api/youtube", { action: "open", video: item.id }).then(() => say(`YouTube «${item.title}»`)).catch((err) => say(err.message));
      });
      row.append(button);
      list.append(row);
    }
    say(`Búsqueda YouTube «${query}»`);
  } catch (err) {
    say(err.message);
  }
});

document.querySelector("#sp-search").addEventListener("submit", async (event) => {
  event.preventDefault();
  const query = document.querySelector("#sp-q").value.trim();
  if (!query) return;
  try {
    const data = await api("/api/spotify", { action: "search", query });
    if (data.title) document.querySelector("#sp-title").textContent = data.title;
    say(`Búsqueda Spotify «${query}»`);
  } catch (err) {
    say(err.message);
  }
});

let labTracks = [];

function renderLab(tracks) {
  labTracks = tracks || [];
  const list = document.querySelector("#lab-tracks");
  list.replaceChildren();
  if (!labTracks.length) return;
  labTracks.forEach((title, index) => {
    const row = document.createElement("li");
    row.className = "clip-row";
    const name = document.createElement("button");
    name.type = "button";
    name.className = "clip";
    name.textContent = title;
    const up = document.createElement("button");
    up.type = "button";
    up.className = "copy";
    up.textContent = "Subir";
    up.addEventListener("click", () => moveLab(index, -1));
    const down = document.createElement("button");
    down.type = "button";
    down.className = "copy";
    down.textContent = "Bajar";
    down.addEventListener("click", () => moveLab(index, 1));
    row.append(name, up, down);
    list.append(row);
  });
}

async function moveLab(index, dir) {
  try {
    const data = await api("/api/spotify", { action: "queue_move", index, dir });
    renderLab(data.tracks || []);
    say(data.detail || "Orden de prueba");
  } catch (err) {
    say(err.message);
  }
}

document.querySelector("#lab-like").addEventListener("click", async () => {
  try {
    await api("/api/spotify", { action: "like" });
    say("Spotify me gusta");
  } catch (err) {
    say(err.message);
  }
});

document.querySelector("#lab-queue").addEventListener("click", async () => {
  try {
    const data = await api("/api/spotify", { action: "queue" });
    renderLab(data.tracks || []);
    say(data.tracks && data.tracks.length ? "Próximas de Spotify" : "Spotify no publica las próximas");
  } catch (err) {
    say(err.message);
  }
});

document.querySelector("#lab-add").addEventListener("click", async () => {
  try {
    const data = await api("/api/spotify", { action: "queue_add" });
    renderLab(data.tracks || []);
    say(data.detail || "Sumada a la cola de prueba");
  } catch (err) {
    say(err.message);
  }
});

document.querySelector("#lab-lock").addEventListener("click", async () => {
  if (!(await askConfirm("¿Bloquear el PC?", "Se bloqueará la sesión del PC; para volver tendrás que desbloquearlo allí.", "Bloquear"))) return;
  try {
    await api("/api/lab", { action: "lock" });
    say("Windows bloqueado");
  } catch (err) {
    say(err.message);
  }
});

document.querySelector("#lab-screen").addEventListener("click", async () => {
  try {
    await api("/api/lab", { action: "screen" });
    say("Pantalla apagada");
  } catch (err) {
    say(err.message);
  }
});

document.querySelector("#view-lab").addEventListener("click", async (event) => {
  const button = event.target.closest("[data-lab]");
  if (!button) return;
  try {
    const data = await api("/api/lab", { action: button.dataset.lab });
    say(data.detail || "Prueba");
  } catch (err) {
    say(err.message);
  }
});

document.querySelector("#lab-open").addEventListener("submit", async (event) => {
  event.preventDefault();
  const url = document.querySelector("#lab-url").value.trim();
  if (!url) return;
  try {
    await api("/api/lab", { action: "open", url });
    say(`Abrir «${url}»`);
  } catch (err) {
    say(err.message);
  }
});

/* Sobre LaZoo */
function aboutSafeUrl(url) {
  return typeof url === "string" && /^https?:\/\/[^\s<>"'`\\]+$/i.test(url) ? url : "";
}

function aboutLink(url, text) {
  const a = document.createElement("a");
  a.href = url;
  a.textContent = text;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}

async function aboutOpen() {
  try {
    const data = await api("/api/about", null, "GET");
    document.querySelector("#about-version").textContent = data.version || "";
    const appNum = apkVersion();  // 0.64: la APK lleva su número («App 1»); las viejas, el de LaZoo
    const appEl = document.querySelector("#about-app");
    if (appEl) appEl.textContent = /^\d+$/.test(appNum) ? "App " + appNum : appNum === "no (navegador)" ? "navegador" : "APK " + appNum;
    document.querySelector("#about-license").textContent = data.license || "";
    const list = document.querySelector("#about-links");
    list.replaceChildren();
    let links = (data.links || []).filter((item) => aboutSafeUrl(item.url));
    if (!links.length) links = [{ label: "Código (GitHub)", url: "https://github.com/Guerrillabitcoin/lazo" }];
    links.forEach((item) => {
      const li = document.createElement("li");
      li.append(aboutLink(item.url, String(item.label || item.url)));
      list.append(li);
    });
    aboutDonations(data.donations || []);
    aboutPrints(data.fingerprints || []);
    aboutDevices();
  } catch (_err) {
    say("No se pudo leer Sobre LaZoo");
  }
}

// 0.58: huellas PGP y de la APK (de about.json), solo texto.
function aboutPrints(items) {
  const box = document.querySelector("#about-prints-box");
  const list = document.querySelector("#about-prints");
  if (!box || !list) return;
  list.replaceChildren();
  items.forEach((item) => {
    const li = document.createElement("li");
    const code = document.createElement("code");
    code.className = "about-addr";
    code.textContent = String(item.value || "");
    li.append(`${String(item.label || "")}: `, code);
    list.append(li);
  });
  box.hidden = !items.length;
}

function aboutDonations(items) {
  const box = document.querySelector("#about-donate");
  box.replaceChildren();
  if (!items.length) {
    const p = document.createElement("p");
    p.className = "about-soon";
    p.textContent = "Próximamente. LaZoo es de código abierto, sin premium, y se financia con donaciones en Bitcoin.";
    box.append(p);
    return;
  }
  const warn = document.createElement("p");
  warn.className = "notice";
  warn.textContent = "Comprueba la dirección en el repo oficial antes de enviar.";
  box.append(warn);
  items.forEach((item) => {
    const card = document.createElement("div");
    card.className = "about-pay";
    const title = document.createElement("p");
    title.className = "about-pay-title";
    title.textContent = String(item.label || "");
    const code = document.createElement("code");
    code.className = "about-addr";
    code.textContent = String(item.value || "");
    const copy = document.createElement("button");
    copy.type = "button";
    copy.textContent = "Copiar";
    copy.addEventListener("click", () => copyToPhone(String(item.value || "")));
    card.append(title);
    if (typeof item.qr === "string" && item.qr.startsWith("<svg")) {
      const qr = document.createElement("div");
      qr.className = "about-qr";
      const doc = new DOMParser().parseFromString(item.qr, "text/html");
      const svg = doc.body.firstElementChild;
      if (svg && svg.nodeName.toLowerCase() === "svg" && !svg.querySelector("script,foreignObject")) qr.append(document.importNode(svg, true));
      card.append(qr);
    }
    card.append(code, copy);
    if (item.kind === "onchain") {
      const note = document.createElement("p");
      note.className = "hint";
      note.textContent = "No reutilices esta dirección para otras cosas.";
      card.append(note);
    }
    box.append(card);
  });
}

const DEV_STATES = { aprobado: "aprobado", pendiente: "esperando aprobación", rechazado: "rechazado" };

/* 0.63: «visto hace…» para distinguir el móvil de verdad de un id viejo. */
function seenText(secs) {
  if (Number(secs) < 0) return "no desde que se abrió LaZoo";
  const s = Math.max(0, Number(secs) || 0);
  if (s < 20) return "ahora";
  if (s < 3600) return `hace ${Math.max(1, Math.round(s / 60))} min`;
  if (s < 86400) return `hace ${Math.round(s / 3600)} h`;
  return `hace ${Math.round(s / 86400)} d`;
}

async function aboutDevices() {
  const list = document.querySelector("#about-devs");
  let data;
  try {
    data = await api("/api/dispositivos", null, "GET");
  } catch (_err) {
    return;
  }
  const devices = data.devices || [];
  list.replaceChildren();
  devices.forEach((d) => {
    const li = document.createElement("li");
    const text = document.createElement("span");
    const mine = d.id === data.me;
    text.textContent = [mine ? "Este móvil" : d.label, d.ip, "id " + (d.short || d.id.slice(0, 4)),
      d.duplicado ? "id antiguo de un móvil (si vuelve, entra solo)" : DEV_STATES[d.state] || d.state,
      "visto " + seenText(d.ago)].filter(Boolean).join(" · ");
    if (d.duplicado) li.className = "dev-old";
    li.append(text);
    if (d.state === "aprobado") {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = mine ? "Salir" : d.duplicado ? "Quitar" : "Expulsar";
      b.addEventListener("click", async () => {
        if (mine && !(await askConfirm("¿Salir de este PC?", "Este móvil tendrá que volver a escanear el QR o poner el PIN.", "Salir"))) return;
        await api("/api/dispositivos/expulsar", { id: d.id }).catch((err) => say(err.message));
        if (d.id !== data.me) aboutDevices();
        else refreshStatus();
      });
      li.append(b);
    }
    list.append(li);
  });
  if (!devices.length) {
    const li = document.createElement("li");
    li.textContent = "Solo este PC.";
    list.append(li);
  }
}

document.querySelector("#about-kick-all").addEventListener("click", async () => {
  const ok = await askConfirm("¿Expulsar a todos?", "Todos los dispositivos, también este móvil, tendrán que volver a ser aprobados en el PC.", "Expulsar a todos");
  if (!ok) return;
  try {
    await api("/api/dispositivos/expulsar", { all: true });
  } catch (err) {
    say(err.message);
  }
  refreshStatus();
});

document.querySelector("#about-check").addEventListener("click", async (ev) => {
  const button = ev.currentTarget;
  const out = document.querySelector("#about-update");
  button.disabled = true;
  out.replaceChildren(document.createTextNode("Comprobando…"));
  try {
    const res = await api("/api/about/check", {});
    out.replaceChildren(document.createTextNode(res.message || "No se pudo comprobar"));
    if (res.state === "nueva") {
      out.append(document.createTextNode(" · "), aboutLink("https://github.com/Guerrillabitcoin/lazo", "Ver en GitHub"));
    }
  } catch (_err) {
    out.replaceChildren(document.createTextNode("No se pudo comprobar"));
  } finally {
    button.disabled = false;
  }
});

/* Con la pestaña oculta no se consulta al PC (batería). Al volver, se pone al día. */
let hiddenAt = 0;
document.addEventListener("visibilitychange", () => {
  if (document.hidden) { hiddenAt = Date.now(); return; }
  if (app.hidden) return;
  if (hiddenAt && Date.now() - hiddenAt > WAKE_AFTER_MS) { wakeUp("visible"); return; }
  refreshStatus();
  syncClipboard();
  if (tab === "youtube" || tab === "spotify") mediaPoll();
});

/* 0.63: al sacar el móvil del bolsillo (bloqueado minutos, horas o días), reconectar YA.
   - El WebSocket del ratón puede quedar «medio muerto» (abierto para el navegador, cerrado de
     verdad): se cierra y se abre uno nuevo, sin esperar al primer toque.
   - La Wi-Fi tarda 1-3 s en volver: se insiste unas veces seguidas en vez de esperar al
     sondeo de 4 s, y sin enseñar «LaZoo cerrado» mientras tanto.
   - En la APK la página a veces ni se entera de que estuvo dormida: un reloj que se queda
     parado más de WAKE_AFTER_MS también cuenta como despertar (y la APK nueva avisa en onResume).
   La clave del móvil no caduca: no hace falta QR ni PIN para volver. */
const WAKE_AFTER_MS = 12000;
const WAKE_TRIES = [0, 600, 1300, 2300, 4000, 7000];
let wakeRun = 0;
let lastTick = Date.now();
async function wakeUp(_why) {
  if (app.hidden || document.hidden || !authKey) return;
  const run = ++wakeRun;
  try { if (pointerSocket) pointerSocket.close(); } catch (_err) { /* ya estaba cerrado */ }
  pointerSocket = null;
  for (const wait of WAKE_TRIES) {
    if (wait) await new Promise((ok) => window.setTimeout(ok, wait));
    if (run !== wakeRun || document.hidden || app.hidden) return;
    try {
      await api("/api/status", null, "GET");
      missedPolls = 0;
      setLink("on");
      connectPointer();
      syncClipboard();
      if (tab === "youtube" || tab === "spotify") mediaPoll();
      return;
    } catch (_err) { /* la Wi-Fi aún no ha vuelto: otra vez en un momento */ }
  }
  refreshStatus();  // sigue sin PC: el sondeo normal dirá «LaZoo cerrado»
}
window.setInterval(() => {
  const now = Date.now();
  if (now - lastTick > WAKE_AFTER_MS) wakeUp("siesta");
  lastTick = now;
}, 2000);
window.addEventListener("online", () => wakeUp("red"));
window.addEventListener("pageshow", (event) => { if (event.persisted) wakeUp("vuelta"); });
window.lazooDespierta = () => wakeUp("apk");

/* ---- Escanear el QR del PC ----
   Por HTTP en la Wi-Fi (sin certificado) Chrome y Safari NO dejan usar la cámara en
   directo (getUserMedia solo existe en HTTPS o localhost). Por eso «Escanear QR» abre
   la cámara NATIVA del móvil (input con capture) y la foto se lee aquí mismo, sin
   internet: primero con BarcodeDetector si el navegador lo tiene y si no con jsQR
   (Apache-2.0, incluido en /jsqr.js). Si hay cámara en directo (localhost/HTTPS), se usa. */
var qrLib = null;
var qrStream = null;
var qrTimer = 0;

function qrSay(text) {
  const el = document.querySelector("#qr-msg");
  if (el) el.textContent = text;
  say(text);
}

function qrLoadLib() {
  if (window.jsQR) return Promise.resolve(window.jsQR);
  if (qrLib) return qrLib;
  qrLib = new Promise((resolve, reject) => {
    const s = document.createElement("script");
    s.src = "/jsqr.js?v=0.47";
    s.onload = () => (window.jsQR ? resolve(window.jsQR) : reject(new Error("No se pudo cargar el lector de QR")));
    s.onerror = () => {
      qrLib = null;
      reject(new Error("No se pudo cargar el lector de QR"));
    };
    document.head.append(s);
  });
  return qrLib;
}

// ¿Es una dirección de la red de casa? Nunca saltamos a internet pública.
function qrPrivateHost(host) {
  const h = String(host || "").toLowerCase().replace(/^\[|\]$/g, "");
  if (h === "localhost" || h.endsWith(".local") || h.endsWith(".lan") || h.endsWith(".home.arpa")) return true;
  const m = h.match(/^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/);
  if (m) {
    const [a, b] = [Number(m[1]), Number(m[2])];
    if ([m[1], m[2], m[3], m[4]].some((x) => Number(x) > 255)) return false;
    return a === 10 || a === 127 || (a === 172 && b >= 16 && b <= 31) || (a === 192 && b === 168) || (a === 169 && b === 254) || (a === 100 && b >= 64 && b <= 127);
  }
  if (h.includes(":")) return h === "::1" || /^f[cd][0-9a-f]{2}:/.test(h) || /^fe[89ab][0-9a-f]:/.test(h);
  return false;
}

// Texto del QR -> entrar. Devuelve un mensaje de error o "" si va bien.
function qrUse(text) {
  let url;
  try {
    url = new URL(String(text || "").trim());
  } catch (_err) {
    return "Ese QR no es de LaZoo";
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") return "Ese QR no es de LaZoo";
  const ticket = new URLSearchParams(url.hash.replace(/^#/, "")).get("p") || "";
  if (!ticket) return "Ese QR no es de LaZoo 0.54 o posterior";
  if (!/^[A-Za-z0-9_-]{20,80}$/.test(ticket)) return "Ese QR no es válido";
  if (!qrPrivateHost(url.hostname)) return "Ese QR apunta a internet, no a un PC de tu red. No lo abro.";
  if (url.host === location.host) {
    qrSay("QR leído. Pidiendo permiso al PC…");
    pairStart("qr", ticket).then(showPaired).catch((err) => qrSay(err.message || "Sin respuesta del PC"));
    return "";
  }
  qrSay("QR leído. Abriendo LaZoo en " + url.host + "…");
  window.setTimeout(() => location.replace(url.origin + "/#p=" + encodeURIComponent(ticket)), 150);
  return "";
}

async function qrFromCanvas(canvas) {
  if ("BarcodeDetector" in window) {
    try {
      const det = new window.BarcodeDetector({ formats: ["qr_code"] });
      const codes = await det.detect(canvas);
      if (codes && codes.length) return codes[0].rawValue;
    } catch (_err) {}
  }
  const jsQR = await qrLoadLib();
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  const img = ctx.getImageData(0, 0, canvas.width, canvas.height);
  const found = jsQR(img.data, img.width, img.height, { inversionAttempts: "attemptBoth" });
  return found ? found.data : "";
}

async function qrLoadImage(file) {
  if (window.createImageBitmap) {
    try {
      return await createImageBitmap(file, { imageOrientation: "from-image" });
    } catch (_err) {}
  }
  const url = URL.createObjectURL(file);
  try {
    const img = new Image();
    img.src = url;
    await img.decode();
    return img;
  } finally {
    window.setTimeout(() => URL.revokeObjectURL(url), 5000);
  }
}

// Una foto del móvil pesa 12 MP: se prueba a varios tamaños (los QR pequeños en la foto
// necesitan resolución; los grandes se leen mejor reducidos).
async function qrFromFile(file) {
  if (!file) return;
  qrSay("Leyendo el QR de la foto…");
  let img;
  try {
    img = await qrLoadImage(file);
  } catch (_err) {
    qrSay("No pude abrir esa imagen");
    return;
  }
  const w = img.width || img.naturalWidth;
  const h = img.height || img.naturalHeight;
  for (const side of [1600, 1000, 640, 2400]) {
    const scale = Math.min(1, side / Math.max(w, h));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(w * scale));
    canvas.height = Math.max(1, Math.round(h * scale));
    canvas.getContext("2d", { willReadFrequently: true }).drawImage(img, 0, 0, canvas.width, canvas.height);
    let text = "";
    try {
      text = await qrFromCanvas(canvas);
    } catch (err) {
      qrSay(err.message);
      return;
    }
    if (text) {
      const bad = qrUse(text);
      if (bad) qrSay(bad);
      return;
    }
    if (scale === 1 && side !== 2400) continue;
  }
  qrSay("No encontré un QR en la foto. Acércate, que salga entero y sin reflejos.");
}

function qrStopLive() {
  window.clearInterval(qrTimer);
  qrTimer = 0;
  if (qrStream) qrStream.getTracks().forEach((t) => t.stop());
  qrStream = null;
  document.querySelector("#qr-live").hidden = true;
}

async function qrLive() {
  const video = document.querySelector("#qr-video");
  qrStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
  video.srcObject = qrStream;
  document.querySelector("#qr-live").hidden = false;
  await video.play();
  const canvas = document.createElement("canvas");
  let busy = false;
  qrTimer = window.setInterval(async () => {
    if (busy || !video.videoWidth) return;
    busy = true;
    try {
      const scale = Math.min(1, 800 / Math.max(video.videoWidth, video.videoHeight));
      canvas.width = Math.round(video.videoWidth * scale);
      canvas.height = Math.round(video.videoHeight * scale);
      canvas.getContext("2d", { willReadFrequently: true }).drawImage(video, 0, 0, canvas.width, canvas.height);
      const text = await qrFromCanvas(canvas);
      if (text) {
        const bad = qrUse(text);
        if (!bad) qrStopLive();
        else qrSay(bad);
      }
    } catch (_err) {
    } finally {
      busy = false;
    }
  }, 300);
}

function qrStart() {
  // En la APK la página del PC va por HTTP y el WebView abre el selector de archivos en vez
  // de la cámara. El escáner propio de la APK sí tiene cámara en directo: se vuelve a él.
  const appBridge = window.LaZooApp;
  try {
    if (appBridge && typeof appBridge.scan === "function") {
      qrStopLive();
      appBridge.scan();
      return;
    }
  } catch (_err) { /* APK vieja: sigue como en el navegador */ }
  // Cámara en directo solo donde el navegador la permite (HTTPS o localhost).
  if (window.isSecureContext && navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
    qrLoadLib().catch(() => {});
    qrLive().catch(() => {
      qrStopLive();
      document.querySelector("#qr-cam").click();
    });
    return;
  }
  // Por HTTP: cámara nativa del móvil. Tiene que ir dentro del mismo toque.
  document.querySelector("#qr-cam").click();
  qrLoadLib().catch(() => {});
}

document.querySelector("#qr-scan").addEventListener("click", qrStart);
document.querySelector("#qr-top").addEventListener("click", qrStart);
document.querySelector("#qr-stop").addEventListener("click", qrStopLive);
for (const sel of ["#qr-cam", "#qr-photo"]) {
  document.querySelector(sel).addEventListener("change", (event) => {
    const file = event.target.files && event.target.files[0];
    event.target.value = "";
    qrFromFile(file);
  });
}

/* 0.47: precisión del ratón y suavizado en el PC (se guardan en el móvil). */
document.querySelectorAll("[data-aim]").forEach((button) => {
  button.classList.toggle("on", button.dataset.aim === aimLevel);
  button.addEventListener("click", () => {
    aimLevel = button.dataset.aim;
    localStorage.setItem("lazo-aim", aimLevel);
    document.querySelectorAll("[data-aim]").forEach((b) => b.classList.toggle("on", b === button));
  });
});
/* 0.72: «Suavizado en el PC» encendido de serie. "lazo-smooth" solo se escribe al tocar la
   casilla, así que un "0" guardado es que alguien lo apagó a mano: se respeta. */
const smoothBox = document.querySelector("#aim-smooth");
if (smoothBox) {
  smoothBox.checked = localStorage.getItem("lazo-smooth") !== "0";
  const pushSmooth = () => api("/api/smooth", { on: smoothBox.checked }).catch(() => {});
  smoothBox.addEventListener("change", () => {
    localStorage.setItem("lazo-smooth", smoothBox.checked ? "1" : "0");
    pushSmooth();
  });
  PREF_PUSH.push(pushSmooth);
}

/* 0.50: «Movimiento continuo» en el PC (activado por defecto). */
const contBox = document.querySelector("#aim-continuo");
if (contBox) {
  contBox.checked = localStorage.getItem("lazo-continuo") !== "0";
  const pushCont = () => api("/api/continuo", { on: contBox.checked }).catch(() => {});
  contBox.addEventListener("change", () => {
    localStorage.setItem("lazo-continuo", contBox.checked ? "1" : "0");
    pushCont();
  });
  PREF_PUSH.push(() => { if (!contBox.checked) pushCont(); });
}

/* 0.51: «Predicción de movimiento» e «Inercia al soltar» (apagada).
   0.72: la predicción viene APAGADA de serie. "lazo-pred" también lo escribía el PC al
   contestar un preset, así que no dice si alguien la tocó: desde 0.72 "lazo-pred-mano" marca
   que la eligió el usuario (casilla o preset). Sin esa marca, se apaga una vez (migración). */
const predBox = document.querySelector("#aim-pred");
function predMano() {
  try { return localStorage.getItem("lazo-pred-mano") === "1"; } catch (_e) { return false; }
}
let pushPredAhora = null;
if (predBox) {
  try {
    const guardado = JSON.parse(localStorage.getItem("lazo-ajuste") || "null");
    // «Máxima fluidez» o «Mínimo retraso» guardados: los eligió alguien, y traen predicción.
    if (!predMano() && guardado && ["fluidez", "retraso"].includes(guardado.preset)) localStorage.setItem("lazo-pred-mano", "1");
    if (!predMano() && localStorage.getItem("lazo-pred") !== "0") localStorage.setItem("lazo-pred", "0");
  } catch (_e) { /* sin almacenamiento: vale lo de serie */ }
  predBox.checked = localStorage.getItem("lazo-pred") === "1";
  const pushPred = () => api("/api/prediccion", { on: predBox.checked }).catch(() => {});
  predBox.addEventListener("change", () => {
    localStorage.setItem("lazo-pred", predBox.checked ? "1" : "0");
    localStorage.setItem("lazo-pred-mano", "1");
    pushPred();
  });
  pushPredAhora = pushPred;
  if (!document.querySelector("#fino")) PREF_PUSH.push(pushPred);  // con ajuste fino va tras el preset
}
const inerBox = document.querySelector("#aim-inercia");
const inerLvl = document.querySelector("#aim-inercia-nivel");
if (inerBox && inerLvl) {
  const saved = localStorage.getItem("lazo-inercia") || "";
  inerBox.checked = ["poca", "media", "mucha"].includes(saved);
  if (inerBox.checked) inerLvl.value = saved;
  const pushIner = () => api("/api/inercia", { nivel: inerBox.checked ? inerLvl.value : null }).catch(() => {});
  PREF_PUSH.push(pushIner);
  const save = () => {
    localStorage.setItem("lazo-inercia", inerBox.checked ? inerLvl.value : "");
    pushIner();
  };
  inerBox.addEventListener("change", save);
  inerLvl.addEventListener("change", save);
}

/* 0.53: ajuste fino del ratón (dentro de «Ajuste fino / stats»). El PC valida cada valor;
   el móvil solo recuerda la elección y la vuelve a mandar al conectar. */
function fineShow(st) {
  if (!st || !st.opciones) return;
  const o = st.opciones;
  document.querySelectorAll("[data-op]").forEach((el) => {
    const v = o[el.dataset.op];
    if (v === undefined) return;
    if (el.type === "checkbox") el.checked = !!v;
    else {
      if (![...el.options].some((x) => x.value === String(v))) el.add(new Option(String(v), String(v)));
      el.value = String(v);
    }
  });
  document.querySelectorAll("[data-preset]").forEach((b) => b.classList.toggle("on", b.dataset.preset === st.preset));
  const est = document.querySelector("#fino-estado");
  if (est) est.textContent = `Preset: ${FINE_NAMES[st.preset] || st.preset}`;
  if (o.tasa_envio) sendMinMs = 1000 / o.tasa_envio;
  const fijo = o.colchon_modo === "fijo";
  document.querySelectorAll('[data-op="colchon_fijo_ms"]').forEach((el) => { el.disabled = !fijo; });
  document.querySelectorAll('[data-op="colchon_min_ms"], [data-op="colchon_max_ms"]').forEach((el) => { el.disabled = fijo; });
  // los presets también fijan predicción (y «Como 0.50» quita la inercia): se reflejan arriba
  if (typeof o.prediccion === "boolean" && predBox) {
    predBox.checked = o.prediccion;
    localStorage.setItem("lazo-pred", o.prediccion ? "1" : "0");
  }
  if (inerBox && "inercia" in o) {
    inerBox.checked = !!o.inercia;
    if (o.inercia) inerLvl.value = o.inercia;
    localStorage.setItem("lazo-inercia", o.inercia || "");
  }
}
function fineSave(st) {
  if (!st || !st.opciones) return;
  const keep = { ...st.opciones };
  delete keep.prediccion;
  delete keep.inercia;
  try { localStorage.setItem("lazo-ajuste", JSON.stringify({ preset: st.preset, opciones: keep })); } catch (_e) { /* nada */ }
}
function fineSend(body) {
  return api("/api/ajuste", body).then((st) => { fineShow(st); fineSave(st); return st; }).catch((err) => {
    say(err && err.message ? err.message : "El PC no aceptó el ajuste");
  });
}
function fineCollect() {
  const o = {};
  document.querySelectorAll("[data-op]").forEach((el) => {
    const k = el.dataset.op;
    if (el.type === "checkbox") o[k] = el.checked;
    else if (FINE_TEXT.includes(k)) o[k] = el.value;
    else o[k] = Number(el.value);
  });
  return o;
}
if (document.querySelector("#fino")) {
  document.querySelectorAll("[data-preset]").forEach((b) => b.addEventListener("click", () => {
    try { localStorage.setItem("lazo-pred-mano", "1"); } catch (_e) { /* nada */ }  // 0.72: elegido a mano
    fineSend({ preset: b.dataset.preset });
  }));
  document.querySelectorAll("[data-op]").forEach((el) => el.addEventListener("change", () => fineSend({ opciones: fineCollect() })));
  document.querySelector("#fino-reset").addEventListener("click", () => fineSend({ preset: "equilibrado" }));
  let saved = null;
  try { saved = JSON.parse(localStorage.getItem("lazo-ajuste") || "null"); } catch (_e) { saved = null; }
  PREF_PUSH.push(() => {
    // 0.72: primero el preset y luego la predicción que quiere este móvil (antes iban a la vez
    // y ganaba el que llegara último; el preset pisaba la casilla).
    const quiere = predBox ? predBox.checked : null;
    let ida;
    if (saved && saved.preset && saved.preset !== "personalizado") ida = fineSend({ preset: saved.preset });
    else if (saved && saved.opciones) ida = fineSend({ opciones: saved.opciones });
    else ida = fineSend({});
    Promise.resolve(ida).then(() => {
      if (quiere === null || !pushPredAhora) return;
      predBox.checked = quiere;
      try { localStorage.setItem("lazo-pred", quiere ? "1" : "0"); } catch (_e) { /* nada */ }
      pushPredAhora();
    });
  });
}

// 0.59: «¿Sigues ahí?» de YouTube. El PC guarda el ajuste; aquí solo se enseña y se cambia.
const ytSigues = document.querySelector("#yt-sigues");
if (ytSigues) {
  const syncSigues = () => api("/api/sigues", {}).then((st) => {
    ytSigues.disabled = !st.available || !!st.disabled;
    if (document.activeElement !== ytSigues) ytSigues.checked = !!st.on;
  }).catch(() => {});
  PREF_PUSH.push(syncSigues);
  ytSigues.addEventListener("change", () => {
    api("/api/sigues", { on: ytSigues.checked }).then((st) => { ytSigues.checked = !!st.on; }).catch(() => syncSigues());
  });
}

// 0.63: el PC no se bloquea ni se duerme mientras se usa desde el móvil (despierto.py).
const sysDespierto = document.querySelector("#sys-despierto");
if (sysDespierto) {
  const syncDespierto = () => api("/api/despierto", {}).then((st) => {
    sysDespierto.disabled = !st.available || !!st.disabled;
    if (document.activeElement !== sysDespierto) sysDespierto.checked = !!st.on;
  }).catch(() => {});
  PREF_PUSH.push(syncDespierto);
  sysDespierto.addEventListener("change", () => {
    api("/api/despierto", { on: sysDespierto.checked }).then((st) => { sysDespierto.checked = !!st.on; }).catch(() => syncDespierto());
  });
}

// 0.63: saltar anuncios de YouTube (anuncios.py). Mismo patrón que «¿Sigues ahí?».
const ytAnuncios = document.querySelector("#yt-anuncios");
if (ytAnuncios) {
  const syncAnuncios = () => api("/api/anuncios", {}).then((st) => {
    ytAnuncios.disabled = !st.available || !!st.disabled;
    if (document.activeElement !== ytAnuncios) ytAnuncios.checked = !!st.on;
  }).catch(() => {});
  PREF_PUSH.push(syncAnuncios);
  ytAnuncios.addEventListener("change", () => {
    api("/api/anuncios", { on: ytAnuncios.checked }).then((st) => { ytAnuncios.checked = !!st.on; }).catch(() => syncAnuncios());
  });
}

// 0.64: saltar patrocinios dentro del vídeo (patrocinios.py, SponsorBlock). Mismo patrón.
const ytPatrocinios = document.querySelector("#yt-patrocinios");
if (ytPatrocinios) {
  // 0.73: qué categorías se saltan (patrocinios, autobombo, «suscríbete»…), con su contador.
  const ytCats = document.querySelector("#yt-cats");
  const pintaPatrocinios = (st) => {
    if (document.activeElement !== ytPatrocinios) ytPatrocinios.checked = !!st.on;
    if (!ytCats) return;
    ytCats.classList.toggle("apagado", !st.on);
    const elegidas = Array.isArray(st.categorias) ? st.categorias : null;
    const cuenta = st.por_categoria || {};
    ytCats.querySelectorAll("input[data-cat]").forEach((box) => {
      if (elegidas && document.activeElement !== box) box.checked = elegidas.includes(box.dataset.cat);
      box.disabled = ytPatrocinios.disabled;
      const n = Number(cuenta[box.dataset.cat]) || 0;
      const marca = box.parentElement.querySelector(".n");
      if (marca) marca.textContent = n ? String(n) : "";
    });
    const ultimo = ytCats.querySelector("#yt-ultimo");
    if (ultimo) {
      const u = st.ultimo_salto || {};
      const partes = [];
      if (u.nombre) partes.push("Último salto: " + u.nombre);
      if (st.entero) partes.push("Este vídeo entero es " + st.entero + ": no se salta");
      ultimo.textContent = partes.join(" · ");
      ultimo.hidden = !partes.length;
    }
  };
  const syncPatrocinios = () => api("/api/patrocinios", {}).then((st) => {
    ytPatrocinios.disabled = !st.available || !!st.disabled;
    pintaPatrocinios(st);
  }).catch(() => {});
  PREF_PUSH.push(syncPatrocinios);
  ytPatrocinios.addEventListener("change", () => {
    api("/api/patrocinios", { on: ytPatrocinios.checked }).then(pintaPatrocinios).catch(() => syncPatrocinios());
  });
  if (ytCats) {
    ytCats.addEventListener("toggle", () => { if (ytCats.open) syncPatrocinios(); });
    ytCats.querySelectorAll("input[data-cat]").forEach((box) => {
      box.addEventListener("change", () => {
        api("/api/patrocinios", { categorias: { [box.dataset.cat]: box.checked } }).then(pintaPatrocinios).catch(() => syncPatrocinios());
      });
    });
  }
}

/* 0.81: Reportar a SponsorBlock desde el móvil. El botón Reportar es lo primero; las marcas solo si hay.
   0.92: inicio/fin/enviar funcionan solo con el teléfono (posición en vivo, askConfirm, el flujo encima de la ficha).
   0.93: al marcar el fin, si ya eligió el tipo se confirma y envía; si no, se lo pide y luego lo manda.
   0.95: estados de envío (aceptado / sin confirmar) y Comprobar en la base.
   0.99: revisar base online; 0.99: título y enlace; 0.97: quitar con ✕; 0.96: vídeo que suena. */
(function reportarSponsorBlock() {
  const abrir = document.querySelector("#yt-sb-abrir");
  const flujo = document.querySelector("#yt-sb-flujo");
  if (!abrir || !flujo) return;
  const sb = { inicio: null, fin: null, cat: "sponsor", catElegida: false, esperandoTipo: false, st: null, tipos: false, abierto: false };
  const $ = (id) => document.querySelector(id);
  const reloj = (s) => {
    if (s == null || s === "") return "—";
    s = Math.max(0, Math.round(Number(s) || 0));
    return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
  };
  function pintarFicha(st) {
    st = st || {};
    const aviso = $("#yt-sb-ficha-aviso");
    if (aviso) {
      const txt = st.aviso_ficha || "";
      aviso.textContent = txt || "Para que tu ficha salga en la web, reporta al menos un tramo. La web puede tardar un rato en enterarse.";
      aviso.hidden = !txt;
    }
    const ver = $("#yt-sb-ver");
    if (ver) ver.setAttribute("href", st.url_nombre || st.url || "#");
    const inp = $("#yt-sb-nombre");
    if (inp && document.activeElement !== inp && st.nombre) inp.value = st.nombre;
    const visto = $("#yt-sb-ficha-visto");
    if (visto) {
      if (st.nombre) {
        visto.hidden = false;
        visto.textContent = "Nombre público: " + st.nombre;
      } else {
        visto.hidden = true;
        visto.textContent = "";
      }
    }
    const extra = $("#yt-sb-extra");
    if (extra) {
      const partes = [];
      if (st.n) partes.push(st.n + (st.n === 1 ? " tramo" : " tramos"));
      if (st.ahorrado_texto) partes.push("Ahorrados a otras personas: " + st.ahorrado_texto);
      if (st.vistas != null && st.vistas !== "") partes.push("Veces que se han saltado: " + st.vistas);
      extra.textContent = partes.join(" · ");
      extra.hidden = !partes.length;
    }
    const lista = $("#yt-sb-hist");
    const vacioH = $("#yt-sb-hist-vacio");
    if (lista) {
      const rows = Array.isArray(st.historial) ? st.historial : [];
      lista.textContent = "";
      rows.forEach((e) => {
        const li = document.createElement("li");
        const d = new Date((Number(e.t) || 0) * 1000);
        const hora = (!e.t || isNaN(d.getTime())) ? "—" : (
          (d.toDateString() === new Date().toDateString() ? "" : d.toLocaleDateString(undefined, { day: "numeric", month: "short" }) + " ")
          + String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0")
        );
        const cuando = document.createElement("span");
        cuando.className = "cuando";
        cuando.textContent = hora;
        const tipo = document.createElement("span");
        tipo.className = "tipo";
        tipo.textContent = e.tipo || e.categoria || "Tramo";
        const vid = document.createElement("span");
        vid.className = "vid";
        vid.textContent = (e.titulo || e.video || "Vídeo") + " · " + (e.rango || "") + " · " + (e.duracion || "");
        const filaEst = document.createElement("div");
        filaEst.className = "estado-fila";
        const estado = document.createElement("span");
        estado.className = "estado" + (e.estado ? (" " + e.estado) : "");
        estado.textContent = e.estado_texto || "Enviado";
        estado.title = e.estado === "en_base" ? "Ya aparece en la base de SponsorBlock."
          : e.estado === "aun_no" ? "Se comprobó y aún no aparece. La web pública puede tardar más."
          : e.estado === "error" ? "No se pudo comprobar. Prueba otra vez."
          : e.estado === "sin_confirmar" ? "Se envió, pero SponsorBlock no confirmó el tramo. Pulsa Comprobar."
          : e.estado === "pedido_quitar" ? "Pedido de quitar enviado. Aún aparece; la web pública puede tardar más."
          : "LaZoo lo envió y SponsorBlock lo aceptó.";
        filaEst.appendChild(estado);
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "sb-comprobar";
        btn.textContent = "Comprobar";
        btn.addEventListener("click", () => {
          btn.disabled = true;
          btn.textContent = "Comprobando…";
          accion(cuerpoComprobar(e));
        });
        filaEst.appendChild(btn);
        if (e.puede_quitar) {
          const qx = document.createElement("button");
          qx.type = "button";
          qx.className = "sb-quitar";
          qx.textContent = "✕";
          qx.title = "Quitar este tramo de la base de SponsorBlock";
          qx.setAttribute("aria-label", "Quitar de la base");
          qx.addEventListener("click", () => quitarReporte(e));
          filaEst.appendChild(qx);
        }
        if (e.url_sb) {
          const a = document.createElement("a");
          a.className = "sb-ver-base";
          a.href = e.url_sb;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          a.textContent = "Ver en SB Browser";
          filaEst.appendChild(a);
        }
        li.append(cuando, tipo, vid, filaEst);
        lista.appendChild(li);
      });
      if (vacioH) vacioH.hidden = rows.length > 0;
    }
    if (Array.isArray(st.online)) {
      window.__ytSbOnline = st.online;
      pintarOnlineMovil(st.online, st);
    } else if (window.__ytSbOnline) {
      pintarOnlineMovil(window.__ytSbOnline, { revisado: true });
    }
  }
  function pintar(st) {
    sb.st = st || {};
    pintarFicha(st);
    const min = $("#yt-sb-minutos");
    if (min) min.textContent = "Has reportado: " + (st.minutos_texto || "0 min");
    const vacio = $("#yt-sb-vacio");
    if (vacio) {
      if (!st.video && posParaMarcar(st) == null) vacio.textContent = "Cuando suene un vídeo de YouTube en el PC, márcalo aquí: inicio, fin y tipo, y envía. No hace falta abrir el Panel.";
      else if (!st.video) vacio.textContent = "Veo el tiempo del vídeo, pero no su identificador. Si está en pantalla completa, sal de ella un momento y vuelve a marcar. No hace falta abrir el Panel.";
      else if (!st.hay_marcas) vacio.textContent = "Este vídeo aún no tiene reportes (pasa a menudo en vídeos en español). Márcalo tú: inicio, fin y tipo, y envía.";
      else vacio.textContent = "Si ya hay un reporte cerca, te lo digo para no duplicarlo. Si no, marca el tuyo.";
    }
    const tipos = $("#yt-sb-tipos");
    if (tipos && !sb.tipos && Array.isArray(st.categorias)) {
      tipos.innerHTML = "";
      st.categorias.forEach((c) => {
        const b = document.createElement("button");
        b.type = "button";
        b.dataset.cat = c.id;
        b.textContent = c.nombre;
        b.addEventListener("click", () => { elegirTipo(c.id); });
        tipos.appendChild(b);
      });
      sb.tipos = true;
    }
    if (st.categoria && sb.inicio == null) sb.cat = st.categoria;
    pintarTipos();
    const rango = $("#yt-sb-rango");
    if (rango) rango.textContent = "Inicio " + reloj(sb.inicio) + " · Fin " + reloj(sb.fin);
    const aviso = $("#yt-sb-aviso");
    if (aviso) { aviso.textContent = st.aviso || ""; aviso.hidden = !st.aviso; }
    const cercaBox = $("#yt-sb-cerca");
    const cerca = st.cerca;
    if (cercaBox) {
      if (cerca && cerca.uuid) {
        cercaBox.hidden = false;
        cercaBox.textContent = "";
        const p = document.createElement("p");
        p.style.margin = "0";
        p.textContent = "Ya hay un reporte de «" + (cerca.nombre || "") + "» en " + reloj(cerca.inicio) + ". Puedes votarlo en vez de mandar otro.";
        cercaBox.appendChild(p);
        const up = document.createElement("button");
        up.type = "button"; up.textContent = "Votar a favor";
        up.addEventListener("click", () => votar(cerca.uuid, 1));
        const down = document.createElement("button");
        down.type = "button"; down.textContent = "Votar en contra";
        down.addEventListener("click", () => votar(cerca.uuid, 0));
        cercaBox.appendChild(up); cercaBox.appendChild(down);
      } else {
        cercaBox.hidden = true;
        cercaBox.textContent = "";
      }
    }
    const ticks = $("#yt-sb-ticks");
    const marcas = st.hay_marcas ? (st.marcas || []) : [];
    const dur = Number(st.duracion) || 0;
    if (ticks) {
      ticks.hidden = !marcas.length || !dur;
      ticks.innerHTML = "";
      if (!ticks.hidden) {
        marcas.forEach((m) => {
          const i = document.createElement("i");
          i.style.left = Math.max(0, Math.min(100, (m.inicio / dur) * 100)) + "%";
          i.title = (m.nombre || "") + " en " + reloj(m.inicio);
          ticks.appendChild(i);
        });
      }
    }
    const preg = $("#yt-sb-pregunta");
    if (preg) {
      const q = st.pregunta;
      if (q && q.uuid) {
        preg.hidden = false;
        preg.textContent = "";
        preg.appendChild(document.createTextNode("¿Estaba bien el salto de «" + (q.nombre || "este tramo") + "»?"));
        const si = document.createElement("button"); si.type = "button"; si.textContent = "Sí";
        si.addEventListener("click", () => votar(q.uuid, 1));
        const no = document.createElement("button"); no.type = "button"; no.textContent = "No";
        no.addEventListener("click", () => votar(q.uuid, 0));
        const nada = document.createElement("button"); nada.type = "button"; nada.textContent = "Ahora no";
        nada.addEventListener("click", () => { preg.hidden = true; });
        preg.appendChild(si); preg.appendChild(no); preg.appendChild(nada);
      } else {
        preg.hidden = true;
        preg.textContent = "";
      }
    }
  }
  function pintarTipos() {
    document.querySelectorAll("#yt-sb-tipos [data-cat]").forEach((b) => {
      b.classList.toggle("elegida", sb.catElegida && b.dataset.cat === sb.cat);
    });
  }
  function nombreTipo() {
    const nombre = ((sb.st && sb.st.categorias) || []).find((c) => c.id === sb.cat);
    return (nombre && nombre.nombre) || sb.cat;
  }
  function pedirTipo() {
    sb.esperandoTipo = true;
    aviso("Elige el tipo de tramo (anuncio, intro u otro) y lo enviamos.");
    const tipos = $("#yt-sb-tipos");
    if (tipos) {
      try { tipos.scrollIntoView({ block: "nearest", behavior: "smooth" }); } catch (_) {}
    }
  }
  function elegirTipo(id) {
    sb.cat = id;
    sb.catElegida = true;
    pintarTipos();
    if (sb.esperandoTipo && sb.inicio != null && sb.fin != null) {
      sb.esperandoTipo = false;
      aviso("");
      enviarConConfirmacion();
    }
  }
  async function enviarConConfirmacion() {
    if (sb.inicio == null || sb.fin == null) {
      aviso("Marca el inicio y el fin.");
      return;
    }
    if (!sb.catElegida) {
      pedirTipo();
      return;
    }
    // 0.99: refrescar y enseñar título + enlace del vídeo que se va a reportar.
    // 0.102: si la consulta falla, accion() devuelve undefined: no dar por perdido el vídeo.
    let stAhora = null;
    try { stAhora = await accion({ accion: "estado", fresco: true }); } catch (_) {}
    if (!stAhora) {
      aviso("El PC no contestó al mirar el vídeo. Prueba otra vez.");
      return;
    }
    const tit = (stAhora && stAhora.titulo) || "";
    const vid = (stAhora && stAhora.video) || "";
    const url = (stAhora && stAhora.url_yt) || (vid ? ("https://www.youtube.com/watch?v=" + vid) : "");
    if (!vid) {
      aviso(stAhora.aviso_video || "No pude asegurar qué vídeo es el que suena. Comprueba YouTube en el PC y prueba otra vez.");
      return;
    }
    const txt = "Vídeo: «" + (tit || vid) + "»\n" + url +
      "\nDe " + reloj(sb.inicio) + " a " + reloj(sb.fin) + " como «" + nombreTipo() +
      "». El envío lo hace este PC; no hace falta abrir el Panel.";
    const ok = await askConfirm("¿Enviar a SponsorBlock?", txt, "Enviar");
    if (!ok) return;
    const body = { accion: "enviar", inicio: sb.inicio, fin: sb.fin, categoria: sb.cat, confirmar: true };
    if (stAhora && stAhora.cerca) body.forzar = true;
    body.video = vid;
    if (stAhora && stAhora.duracion) body.duracion = stAhora.duracion;
    return accion(body).then((st) => {
      if (st && st.enviado) {
        sb.inicio = null;
        sb.fin = null;
        sb.esperandoTipo = false;
        pintar(st);
        pintarAhora();
        comprobarTrasEnvio(st);
      }
      return st;
    });
  }
  function cuerpoComprobar(e) {
    const body = { accion: "comprobar", t: e.t, video: e.video, inicio: e.inicio, fin: e.fin, categoria: e.categoria };
    if (e.uuid) body.uuid = e.uuid;
    return body;
  }
  function comprobarTrasEnvio(st) {
    if (!st || !st.enviado) return;
    const fila = (Array.isArray(st.historial) ? st.historial : [])[0];
    if (!fila || !fila.uuid) return;
    accion(cuerpoComprobar(fila));
  }
  function aviso(txt) {
    const a = $("#yt-sb-aviso");
    if (a) { a.textContent = txt || ""; a.hidden = !txt; }
  }
  function posParaMarcar(st) {
    st = st || sb.st || {};
    if (typeof ytPosNow === "function" && ytPos && Number(ytPos.len) > 0) {
      const p = ytPosNow();
      if (typeof p === "number" && isFinite(p)) return p;
    }
    if (st.pos != null && st.pos !== "" && isFinite(Number(st.pos))) return Number(st.pos);
    return null;
  }
  function pintarAhora() {
    const el = $("#yt-sb-ahora");
    if (!el) return;
    const st = sb.st || {};
    const pos = posParaMarcar(st);
    const tituloUi = (($("#yt-title") && $("#yt-title").textContent) || "").trim();
    const tit = st.titulo || (tituloUi && tituloUi !== "YouTube" ? tituloUi : "");
    if (tit && pos != null) el.textContent = tit + " · ahora " + reloj(pos);
    else if (tit) el.textContent = tit;
    else if (pos != null) el.textContent = "Ahora " + reloj(pos) + " (el vídeo está en el PC; no hace falta abrir el Panel).";
    else el.textContent = "El vídeo se ve en el PC; no hace falta abrir el Panel.";
  }
  function cargar() {
    const ini = sb.inicio, fin = sb.fin;
    return api("/api/reportar", undefined, "GET").then((st) => {
      sb.inicio = ini;
      sb.fin = fin;
      pintar(st);
      pintarAhora();
      return st;
    }).catch((err) => {
      if (sb.abierto) aviso(err.message || "No pude leer el vídeo del PC.");
    });
  }
  function accion(body) {
    return api("/api/reportar", body).then((st) => { pintar(st); pintarAhora(); return st; }).catch((err) => {
      aviso(err.message || "No se pudo");
    });
  }
  function pintarOnlineMovil(filas, st) {
    const caja = $("#yt-sb-online-caja");
    const lista = $("#yt-sb-online");
    const vacio = $("#yt-sb-online-vacio");
    const nota = $("#yt-sb-online-nota");
    if (!caja || !lista) return;
    const rows = Array.isArray(filas) ? filas : [];
    const visto = st && (st.revisado || rows.length);
    caja.hidden = !visto;
    lista.textContent = "";
    rows.forEach((e) => {
      const li = document.createElement("li");
      const tipo = document.createElement("span");
      tipo.className = "tipo";
      tipo.textContent = e.tipo || e.categoria || "Tramo";
      const vid = document.createElement("span");
      vid.className = "vid";
      vid.textContent = (e.titulo || e.video || "Vídeo") + " · " + (e.rango || "")
        + (e.votos != null ? (" · votos " + e.votos) : "");
      const filaEst = document.createElement("div");
      filaEst.className = "estado-fila";
      const estado = document.createElement("span");
      estado.className = "estado" + (e.activo ? " en_base" : " ya_retirado");
      estado.textContent = e.estado_texto || (e.activo ? "En la base" : "Ya retirado");
      filaEst.appendChild(estado);
      if (e.puede_quitar) {
        const qx = document.createElement("button");
        qx.type = "button";
        qx.className = "sb-quitar";
        qx.textContent = "✕";
        qx.title = "Quitar este tramo de la base de SponsorBlock";
        qx.setAttribute("aria-label", "Quitar de la base");
        qx.addEventListener("click", () => quitarReporte(e));
        filaEst.appendChild(qx);
      }
      li.append(tipo, vid, filaEst);
      lista.appendChild(li);
    });
    if (vacio) vacio.hidden = !visto || rows.length > 0;
    if (nota) {
      const txt = (st && st.aviso_online) || "";
      nota.textContent = txt;
      nota.hidden = !txt;
    }
  }
  async function quitarReporte(e) {
    if (!e || !e.puede_quitar) return;
    const ok = await askConfirm(
      "¿Quitar este tramo de la base de SponsorBlock?",
      "Se envía el pedido de quitar desde este PC. La web pública puede tardar más en enterarse.",
      "Quitar"
    );
    if (!ok) return;
    const body = { accion: "quitar", confirmar: true };
    if (e.t != null) body.t = e.t;
    if (e.video) body.video = e.video;
    if (e.inicio != null) body.inicio = e.inicio;
    if (e.fin != null) body.fin = e.fin;
    if (e.categoria) body.categoria = e.categoria;
    if (e.uuid) body.uuid = e.uuid;
    accion(body).then((res) => {
      if (res && Array.isArray(res.online)) {
        window.__ytSbOnline = res.online;
        pintarOnlineMovil(res.online, res);
      } else if (res && res.quitado && e.uuid && Array.isArray(window.__ytSbOnline)) {
        window.__ytSbOnline = window.__ytSbOnline.map((x) => {
          if (x.uuid !== e.uuid) return x;
          return Object.assign({}, x, { activo: false, puede_quitar: false, estado_texto: "Ya retirado", estado: "quitado" });
        });
        pintarOnlineMovil(window.__ytSbOnline, { revisado: true });
      }
    });
  }
  const btnRevisar = $("#yt-sb-revisar");
  if (btnRevisar) {
    btnRevisar.addEventListener("click", () => {
      btnRevisar.disabled = true;
      btnRevisar.textContent = "Revisando…";
      accion({ accion: "revisar_online" }).then((res) => {
        btnRevisar.disabled = false;
        btnRevisar.textContent = "Revisar base online";
        if (res && Array.isArray(res.online)) {
          window.__ytSbOnline = res.online;
          pintarOnlineMovil(res.online, res);
        }
      }).catch(() => {
        btnRevisar.disabled = false;
        btnRevisar.textContent = "Revisar base online";
      });
    });
  }
  async function votar(uuid, tipo) {
    const titulo = tipo === 1 ? "¿Votar a favor de este reporte?" : "¿Votar en contra de este reporte?";
    const ok = await askConfirm(titulo, "El voto se envía a SponsorBlock desde este PC.", tipo === 1 ? "Votar a favor" : "Votar en contra");
    if (!ok) return;
    accion({ accion: "votar", uuid, tipo, confirmar: true });
  }
  async function marcar(cual) {
    aviso("");
    try { await cargar(); } catch (_) {}
    const pos = posParaMarcar();
    if (pos == null) {
      aviso("No veo la posición del vídeo en el PC. Pon YouTube en marcha ahí (no hace falta abrir el Panel).");
      return;
    }
    if (cual === "inicio") {
      sb.inicio = pos;
      if (sb.fin != null && sb.fin <= sb.inicio) {
        sb.fin = null;
        sb.esperandoTipo = false;
      }
    } else {
      sb.fin = pos;
      if (sb.inicio == null) sb.inicio = Math.max(0, pos - 1);
    }
    const rango = $("#yt-sb-rango");
    if (rango) rango.textContent = "Inicio " + reloj(sb.inicio) + " · Fin " + reloj(sb.fin);
    pintarAhora();
    if (cual === "fin") {
      if (sb.catElegida) await enviarConConfirmacion();
      else pedirTipo();
    }
  }
  abrir.addEventListener("click", () => {
    sb.abierto = !sb.abierto;
    flujo.hidden = !sb.abierto;
    abrir.setAttribute("aria-expanded", sb.abierto ? "true" : "false");
    if (sb.abierto) {
      cargar();
      try { flujo.scrollIntoView({ block: "nearest", behavior: "smooth" }); } catch (_) {}
    }
  });
  $("#yt-sb-atras").addEventListener("click", () => accion({ accion: "atras", s: 5 }));
  $("#yt-sb-inicio").addEventListener("click", () => { marcar("inicio"); });
  $("#yt-sb-fin").addEventListener("click", () => { marcar("fin"); });
  $("#yt-sb-enviar").addEventListener("click", () => { enviarConConfirmacion(); });
  const ver = $("#yt-sb-ver");
  if (ver) {
    ver.addEventListener("click", (ev) => {
      const href = ev.currentTarget.getAttribute("href") || "";
      if (href && href !== "#") return;
      ev.preventDefault();
      accion({ accion: "ficha" }).then((st) => {
        const dest = (st && (st.url_nombre || st.url)) || "";
        if (dest) window.open(dest, "_blank", "noopener,noreferrer");
      });
    });
  }
  const guardar = $("#yt-sb-nombre-ok");
  if (guardar) {
    guardar.addEventListener("click", () => {
      const nom = (($("#yt-sb-nombre") && $("#yt-sb-nombre").value) || "").trim();
      if (!nom) {
        const a = $("#yt-sb-aviso");
        if (a) { a.textContent = "Escribe un nombre corto."; a.hidden = false; }
        return;
      }
      accion({ accion: "nombre", nombre: nom });
    });
  }
  setInterval(() => {
    const view = document.querySelector("#view-youtube");
    if (view && !view.hidden) cargar();
  }, 4000);
  setInterval(() => {
    if (sb.abierto) pintarAhora();
  }, 500);
  cargar().then(() => accion({ accion: "ficha" }));
})();
