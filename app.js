const $ = (id) => document.getElementById(id);
const tabs = Array.from(document.querySelectorAll(".tab"));
const views = Array.from(document.querySelectorAll(".view"));
const POLL_DATA_MS = 15000;
const POLL_TELEMETRY_MS = 3000;
let deferredInstall = null;
let historyData = [];

function showView(id) {
  tabs.forEach((tab) => tab.classList.toggle("active", tab.dataset.view === id));
  views.forEach((view) => {
    const active = view.id === id;
    view.hidden = !active;
    view.classList.toggle("active", active);
  });
  if (id === "telemetryView") {
    loadSpeedtest();
    drawChart(historyData);
  }
}
tabs.forEach((tab) => tab.addEventListener("click", () => showView(tab.dataset.view)));

const terminalFrame = $("terminal");
const sessionTabs = $("sessionTabs");
let activeSession = "main";
let armedModifier = null;

function terminalUrl(session) {
  return session === "main" ? "/terminal/" : "/terminal/?arg=" + encodeURIComponent(session);
}
function focusTerminal() {
  try {
    const terminalDoc = terminalFrame.contentDocument;
    const input = terminalDoc && terminalDoc.querySelector(".xterm-helper-textarea");
    if (input) input.focus();
    else if (terminalDoc) terminalDoc.body.focus();
  } catch (_) {}
}
function selectSession(session) {
  activeSession = session;
  terminalFrame.src = terminalUrl(session);
  $("activeSessionName").textContent = session === "main" ? "ping" : session.replace(/^tmp-/, "");
  sessionTabs.querySelectorAll("[data-session]").forEach((tab) => {
    const selected = tab.dataset.session === session;
    tab.classList.toggle("active", selected);
    tab.setAttribute("aria-selected", String(selected));
  });
  $("exitSession").hidden = session === "main";
  try { localStorage.setItem("ping.activeSession", session); } catch (_) {}
  armedModifier = null;
  document.querySelectorAll(".modifier-key").forEach((button) => button.setAttribute("aria-pressed", "false"));
}
function addSessionTab(session) {
  if (sessionTabs.querySelector('[data-session="' + session + '"]')) return;
  const tab = document.createElement("button");
  tab.className = "session-tab";
  tab.type = "button";
  tab.role = "tab";
  tab.dataset.session = session;
  tab.setAttribute("aria-selected", "false");
  tab.textContent = session.replace(/^tmp-/, "");
  tab.addEventListener("click", () => selectSession(session));
  sessionTabs.insertBefore(tab, $("newSession"));
}
async function loadSessions() {
  try {
    const response = await fetch("/api/sessions", {cache:"no-store"});
    if (!response.ok) return;
    const {sessions = []} = await response.json();
    sessions.filter((session) => /^tmp-[a-f0-9]{12}$/.test(session)).forEach(addSessionTab);
    let requested = new URLSearchParams(location.search).get("session");
    if (!requested) {
      try { requested = localStorage.getItem("ping.activeSession"); } catch (_) {}
    }
    if (requested && sessions.includes(requested)) selectSession(requested);
  } catch (_) {}
}
$("newSession").addEventListener("click", async () => {
  const button = $("newSession");
  button.disabled = true;
  try {
    const response = await fetch("/api/sessions", {method:"POST"});
    if (!response.ok) throw new Error("Could not open a new session");
    const {session} = await response.json();
    addSessionTab(session);
    selectSession(session);
  } catch (error) {
    notifyState(error.message || "Could not open a new session.");
  } finally {
    button.disabled = false;
  }
});
$("exitSession").addEventListener("click", async () => {
  if (activeSession === "main" || !window.confirm("Close this tmux session and end its running command? This cannot be undone.")) return;
  const session = activeSession;
  try {
    const response = await fetch("/api/sessions/" + encodeURIComponent(session), {method:"DELETE"});
    if (!response.ok) throw new Error("Could not close this session");
    const tab = sessionTabs.querySelector('[data-session="' + session + '"]');
    if (tab) tab.remove();
    selectSession("main");
  } catch (error) {
    notifyState(error.message || "Could not close this session.");
  }
});
$("reconnect").addEventListener("click", () => {
  terminalFrame.src = terminalUrl(activeSession) + (activeSession === "main" ? "?reconnect=" + Date.now() : "");
});
document.querySelectorAll(".modifier-key").forEach((button) => {
  button.addEventListener("click", () => {
    const modifier = button.dataset.modifier;
    armedModifier = armedModifier === modifier ? null : modifier;
    document.querySelectorAll(".modifier-key").forEach((item) => item.setAttribute("aria-pressed", String(item.dataset.modifier === armedModifier)));
    focusTerminal();
  });
});
function terminalInput() {
  try { return terminalFrame.contentDocument && terminalFrame.contentDocument.querySelector(".xterm-helper-textarea"); }
  catch (_) { return null; }
}
function sendTerminalKey(key, modifier) {
  const target = terminalInput();
  if (!target) { focusTerminal(); return; }
  const code = key.length === 1 ? "Key" + key.toUpperCase() : key;
  const keyCode = key.length === 1 ? key.toUpperCase().charCodeAt(0) : ({Escape:27,Tab:9}[key] || 0);
  const options = {key, code, bubbles:true, cancelable:true, ctrlKey:modifier === "ctrl", metaKey:modifier === "meta"};
  const down = new KeyboardEvent("keydown", options);
  try { Object.defineProperty(down, "keyCode", {get:() => keyCode}); } catch (_) {}
  target.focus();
  target.dispatchEvent(down);
  const up = new KeyboardEvent("keyup", options);
  try { Object.defineProperty(up, "keyCode", {get:() => keyCode}); } catch (_) {}
  target.dispatchEvent(up);
}
try {
  terminalFrame.addEventListener("load", () => {
    const doc = terminalFrame.contentDocument;
    if (!doc) return;
    doc.addEventListener("keydown", (event) => {
      if (!armedModifier || event.key.length !== 1 || event.ctrlKey || event.metaKey || event.altKey) return;
      const modifier = armedModifier;
      armedModifier = null;
      document.querySelectorAll(".modifier-key").forEach((button) => button.setAttribute("aria-pressed", "false"));
      event.preventDefault();
      event.stopImmediatePropagation();
      sendTerminalKey(event.key, modifier);
    }, true);
  });
} catch (_) {}
document.querySelectorAll("[data-shortcut]").forEach((button) => {
  button.addEventListener("click", () => {
    const shortcut = button.dataset.shortcut;
    const keys = {"ctrl-c":["c","ctrl"],"ctrl-o":["o","ctrl"],"ctrl-x":["x","ctrl"],escape:["Escape",null],tab:["Tab",null]};
    const [key, modifier] = keys[shortcut];
    sendTerminalKey(key, modifier);
  });
});
loadSessions();

function safeNum(value) {
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}
function fmtMbps(bits) {
  const n = safeNum(bits);
  if (n === null) return "—";
  const mbps = n / 1e6;
  return mbps >= 100 ? mbps.toFixed(0) : mbps >= 10 ? mbps.toFixed(1) : mbps.toFixed(2);
}
function fmtPing(value) {
  const ping = safeNum(value);
  return ping === null || ping < 0 || ping > 10000 ? "—" : ping.toFixed(ping >= 100 ? 0 : 1);
}
function stamp(value) {
  if (!value) return "—";
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? "—" : d.toLocaleString([], {month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"});
}
function fmtBytes(value) {
  const n = Number(value) || 0;
  if (n >= 1073741824) return (n / 1073741824).toFixed(1) + " GB";
  if (n >= 1048576) return (n / 1048576).toFixed(0) + " MB";
  return (n / 1024).toFixed(0) + " KB";
}
function fmtRate(value) {
  const n = Number(value) || 0;
  if (n >= 1048576) return (n / 1048576).toFixed(1) + " MB/s";
  if (n >= 1024) return (n / 1024).toFixed(0) + " KB/s";
  return n.toFixed(0) + " B/s";
}
function fmtUptime(value) {
  let n = Math.max(0, Math.floor(Number(value) || 0));
  const days = Math.floor(n / 86400);
  n %= 86400;
  const hours = Math.floor(n / 3600);
  const mins = Math.floor((n % 3600) / 60);
  return days ? days + "d " + hours + "h" : hours ? hours + "h " + mins + "m" : mins + "m";
}
function setBar(id, value) {
  $(id).style.width = Math.max(0, Math.min(100, Number(value) || 0)) + "%";
}

async function loadTelemetry() {
  try {
    const response = await fetch("/api/telemetry", {cache:"no-store"});
    if (!response.ok) throw new Error("offline");
    const t = await response.json();
    $("cpu").textContent = Number(t.cpu_percent).toFixed(1);
    $("memory").textContent = Number(t.memory_percent).toFixed(1);
    $("memoryMeta").textContent = fmtBytes(t.memory_used_bytes) + " / " + fmtBytes(t.memory_total_bytes);
    $("rx").textContent = fmtRate(t.rx_bytes_per_sec);
    $("tx").textContent = fmtRate(t.tx_bytes_per_sec);
    $("disk").textContent = Number(t.disk_percent).toFixed(1);
    $("diskMeta").textContent = fmtBytes(t.disk_used_bytes) + " / " + fmtBytes(t.disk_total_bytes);
    $("uptime").textContent = fmtUptime(t.uptime_seconds);
    $("load").textContent = Number(t.load_1m).toFixed(2);
    setBar("cpuBar", t.cpu_percent);
    setBar("memoryBar", t.memory_percent);
    setBar("diskBar", t.disk_percent);
    $("telemetryUpdated").textContent = "Updated " + stamp(t.sampled_at);
  } catch (_) {
    $("telemetryUpdated").textContent = "Telemetry offline";
  }
}

async function loadSpeedtest() {
  try {
    const pair = await Promise.all([
      fetch("/api/latest", {cache:"no-store"}),
      fetch("/api/history", {cache:"no-store"})
    ]);
    if (!pair[0].ok) throw new Error("No result yet");
    const latest = await pair[0].json();
    historyData = pair[1].ok ? await pair[1].json() : [latest];
    $("download").textContent = fmtMbps(latest.download);
    $("upload").textContent = fmtMbps(latest.upload);
    $("ping").textContent = fmtPing(latest.ping);
    $("speedWhen").textContent = "Recorded " + stamp(latest.recorded_at || latest.timestamp);
    const server = latest.server || {};
    $("server").textContent = [server.name, server.cc].filter(Boolean).join(" · ") || "Test server";
    $("sampleCount").textContent = historyData.length + " samples";
    renderHistory(historyData.slice().reverse().slice(0, 5));
    drawChart(historyData);
  } catch (_) {
    $("speedWhen").textContent = "Waiting for first speedtest";
  }
}
function renderHistory(rows) {
  const root = $("history");
  root.replaceChildren();
  rows.forEach((row) => {
    const card = document.createElement("div");
    card.className = "run";
    const date = document.createElement("span");
    date.className = "run-time";
    date.textContent = stamp(row.recorded_at || row.timestamp);
    const values = document.createElement("strong");
    values.textContent = fmtMbps(row.download) + " / " + fmtMbps(row.upload) + " Mbps";
    const ping = document.createElement("span");
    ping.textContent = fmtPing(row.ping) + " ms";
    card.append(date, values, ping);
    root.append(card);
  });
}
function drawChart(rows) {
  if (!$("chart") || !rows.length) return;
  const canvas = $("chart");
  const context = canvas.getContext("2d");
  const ratio = window.devicePixelRatio || 1;
  const width = canvas.clientWidth || 700;
  const height = canvas.clientHeight || 190;
  canvas.width = Math.round(width * ratio);
  canvas.height = Math.round(height * ratio);
  context.setTransform(ratio,0,0,ratio,0,0);
  context.clearRect(0,0,width,height);
  const down = rows.map((r) => (Number(r.download) || 0) / 1e6);
  const up = rows.map((r) => (Number(r.upload) || 0) / 1e6);
  const max = Math.max(1,...down,...up) * 1.15;
  const left = 30, right = 8, top = 10, bottom = 18;
  const plotW = width - left - right, plotH = height - top - bottom;
  context.font = "10px ui-monospace,monospace";
  context.fillStyle = "#84969b";
  context.strokeStyle = "rgba(132,150,155,.18)";
  for (let i=0;i<4;i++) {
    const y = top + plotH * i / 3;
    context.beginPath(); context.moveTo(left,y); context.lineTo(left+plotW,y); context.stroke();
    context.textAlign = "right";
    context.fillText((max*(1-i/3)).toFixed(0),left-6,y+3);
  }
  function series(values,color) {
    context.strokeStyle=color; context.lineWidth=2; context.beginPath();
    values.forEach((v,i) => {
      const x = left + (values.length < 2 ? plotW/2 : plotW*i/(values.length-1));
      const y = top + plotH - plotH*v/max;
      if (i===0) context.moveTo(x,y); else context.lineTo(x,y);
    });
    context.stroke();
  }
  series(down,"#66f2c7"); series(up,"#c9ff78");
}
function refresh() {
  loadTelemetry();
  loadSpeedtest();
}
$("telemetryView").hidden = true;
refresh();
setInterval(loadTelemetry,POLL_TELEMETRY_MS);
setInterval(loadSpeedtest,POLL_DATA_MS);
window.addEventListener("resize",() => drawChart(historyData));

const installButton = $("installButton");
const installHelp = $("installHelp");
const installed = window.matchMedia("(display-mode: standalone)").matches || navigator.standalone === true;
if (installed) installButton.hidden = true;
window.addEventListener("beforeinstallprompt",(event) => {
  event.preventDefault();
  deferredInstall = event;
});
window.addEventListener("appinstalled",() => { installButton.hidden = true; });
installButton.addEventListener("click",async () => {
  if (deferredInstall) {
    deferredInstall.prompt();
    const choice = await deferredInstall.userChoice;
    deferredInstall = null;
    if (choice.outcome === "accepted") installButton.hidden = true;
    return;
  }
  const ios = /iphone|ipad|ipod/i.test(navigator.userAgent);
  $("installInstructions").textContent = ios
    ? "In Safari, tap Share, then Add to Home Screen. Open Ping from its new home screen icon to enable alerts."
    : "Open your browser menu and choose Install Ping or Add to Home Screen. On iPhone or iPad, use Safari’s Share menu."
  installHelp.showModal();
});
function decodeVapidKey(value) {
  const padded = value + "=".repeat((4 - value.length % 4) % 4);
  const raw = atob(padded.replace(/-/g,"+").replace(/_/g,"/"));
  return Uint8Array.from(raw, (char) => char.charCodeAt(0));
}
function notifyState(message) {
  const status = $("notifyStatus");
  status.textContent = message;
  status.hidden = false;
}
async function syncNotificationButton() {
  if (!("serviceWorker" in navigator) || !("PushManager" in window)) return;
  try {
    const registration = await navigator.serviceWorker.ready;
    if (await registration.pushManager.getSubscription()) $("notifyButton").textContent = "Disable alerts";
  } catch (_) {}
}
$("notifyButton").addEventListener("click",async () => {
  const button = $("notifyButton");
  if (!("serviceWorker" in navigator) || !("PushManager" in window) || !("Notification" in window)) {
    notifyState("This browser cannot receive push alerts. On iPhone or iPad, install Ping on the Home Screen first.");
    return;
  }
  try {
    let permission = Notification.permission;
    if (permission === "default") permission = await Notification.requestPermission();
    if (permission !== "granted") {
      notifyState("Notifications are blocked. Allow them for Ping in your browser or device settings, then try again.");
      return;
    }
    const registration = await navigator.serviceWorker.ready;
    let subscription = await registration.pushManager.getSubscription();
    if (subscription) {
      const response = await fetch("/api/push/subscribe", {method:"DELETE",headers:{"Content-Type":"application/json"},body:JSON.stringify({endpoint:subscription.endpoint})});
      if (!response.ok) throw new Error("Could not disable alerts");
      await subscription.unsubscribe();
      button.textContent = "Enable alerts";
      notifyState("Outage alerts are disabled on this device.");
      return;
    }
    const keyResponse = await fetch("/api/push/public-key", {cache:"no-store"});
    if (!keyResponse.ok) throw new Error("Push alerts are not configured yet");
    const {publicKey} = await keyResponse.json();
    subscription = await registration.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:decodeVapidKey(publicKey)});
    const response = await fetch("/api/push/subscribe", {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({subscription})});
    if (!response.ok) throw new Error("Could not save this device");
    button.textContent = "Disable alerts";
    notifyState("Outage alerts are enabled on this device, even when Ping is closed.");
  } catch (error) {
    notifyState(error && error.message ? error.message : "Could not enable outage alerts on this device.");
  }
});
async function loadHealth() {
  try {
    const response = await fetch("/api/status", {cache:"no-store"});
    if (!response.ok) throw new Error("status unavailable");
    const health = await response.json();
    const box = $("healthAlert");
    if (!health.issue) { box.hidden = true; return; }
    box.hidden = false;
    if (health.issue === "ping_failed") {
      $("healthTitle").textContent = "Ping target unavailable";
      $("healthMessage").textContent = "No ping response in 3 consecutive speed tests. Alerts are sent after the third missed check.";
    } else {
      $("healthTitle").textContent = "Speedtest stalled";
      $("healthMessage").textContent = "No successful speedtest in at least 15 minutes.";
    }
  } catch (_) {}
}
if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/service-worker.js").then(syncNotificationButton).catch(() => {});
}
syncNotificationButton();
loadHealth();
setInterval(loadHealth,15000);
