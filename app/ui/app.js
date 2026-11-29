// Tidewell UI: plain JavaScript, no build step. Talks to the Python engine through the Tauri shell.
"use strict";

const tauri = window.__TAURI__;
let GENRES = ["Ambient", "Lo-fi", "Chillhop", "Calm piano", "Synthwave", "Cinematic"]; // replaced by the engine's genre cards at start
let SETTINGS = null; // the engine's settings once loaded (export defaults for New track)
let GENRE_GROUPS = []; // [{name, group}] from the engine at start
let INSTRUMENTS = []; // [{id, name, label, family, kind, tag, tag_label}] from the engine at start (every installed sound)
// The three licence tiers each New track licence choice allows (same rule as the engine's libraries.FILTERS).
// The tier key "license" means Paid (kept from 0.5.0, where settings and tracks stored it).
const LICENSE_CHOICES = [
  { id: "free", label: "Free only", tags: ["free"], hint: "Sell your track anywhere, no credit needed." },
  { id: "credit", label: "Free + credit", tags: ["free", "credit"], hint: "Sell it too, but some sounds ask you to credit them; Tidewell writes the credit lines for you." },
  { id: "any", label: "Free + credit + Paid", tags: ["free", "credit", "license"], hint: "Every sound you have, including Paid plugins and libraries you own. Music made with a Paid sound follows your licence for it." },
];
// Plain-language help for the export choices, so nobody has to know what 24-bit or 48 kHz means.
// Example paths in the right shape for this computer (the window runs inside the OS's own web view).
const OPERATING_SYSTEM = /Windows/i.test(navigator.userAgent) ? "windows" : /Mac/i.test(navigator.userAgent) ? "mac" : "linux";
const EXAMPLE_PATHS = {
  windows: { claude: "C:\\Users\\you\\.local\\bin\\claude.exe", plugins: "C:\\Program Files\\Common Files\\VST3", tracks: "D:\\Music\\Tracks", libraries: "D:\\Tidewell Libraries", own: "D:\\Samples\\My Oud" },
  mac: { claude: "/Users/you/.local/bin/claude", plugins: "/Library/Audio/Plug-Ins", tracks: "/Users/you/Music/Tracks", libraries: "/Volumes/External/Tidewell Libraries", own: "/Users/you/Samples/My Oud" },
  linux: { claude: "/home/you/.local/bin/claude", plugins: "/home/you/.vst3", tracks: "/home/you/Music/Tracks", libraries: "/mnt/data/Tidewell Libraries", own: "/home/you/Samples/My Oud" },
}[OPERATING_SYSTEM];

const EXPORT_HELP = {
  formats: "WAV: the best quality, the biggest files. FLAC: exactly the same quality as WAV at about half the size (not every video editor opens it). MP3 320: small files that sound nearly the same, for sharing and uploading.",
  sampleRate: {
    48000: "Best for videos, YouTube and games: it's what video uses.",
    44100: "The standard for music streaming and CDs (Spotify, Apple Music). Sounds the same as 48 kHz to the ear.",
  },
  bitDepth: {
    24: "Best quality, with room to edit or mix the track further.",
    16: "CD quality: smaller files, sounds the same once the track is finished. Fine if you publish it as it is.",
  },
};
const TAG_LABELS = { free: "Free", credit: "Free with credit", license: "Paid" };
// Shown for tracks made before 0.6.0 only; never offered.
const RETIRED_TAG_LABELS = { noncommercial: "Non-commercial (before 0.6.0)" };
const LICENSE_TAG_HINTS = {
  free: "Every sound in this track is free: sell it anywhere, no credit needed.",
  credit: "Some sounds in this track ask to be credited. The rights sheet next to the track has the exact lines to paste where you publish it.",
  license: "This track uses a Paid sound: you may sell it as long as you hold your own licence for that sound, under its terms.",
  noncommercial: "This track uses a non-commercial sound: you can't sell it or use it in paid work.",
};
const AGENTS = ["producer", "concept", "structure", "arranger", "critic", "fixer", "performer", "reviser", "mixer"];

// A blank New track: only the license starts picked (Free); length, genres and sound are the listener's to choose,
// and the export options come from Settings. A template fills everything.
function emptyForm() {
  const settings = SETTINGS || {};
  return {
    minimum: "", maximum: "", genres: [], vibe: "", inspiration: "", instruments: [], onlyTheseInstruments: false, template: null, sources: [],
    license: "free", quality: "", formats: settings.export_formats || ["wav", "mp3"], sampleRate: settings.sample_rate || 48000, bitDepth: settings.bit_depth || 24,
    genreSearch: "", reference: null, exportOpen: false, genresOpen: false, instrumentsOpen: false,
  };
}

const state = {
  form: emptyForm(),
  suggestion: null, // what Claude proposed for the "Inspired by" text, until applied or dismissed
  production: null, // { trackId, title, length, sections: Map, log: [], current, renderStep, renderFraction, finished, failed, engineLog: [] }
  engineLog: [], // the engine's own messages (errors, tracebacks), newest last
  needsYou: null,
  settings: null,
  tracks: [],
  library: { search: "", genre: "All", renaming: null },
  justFinished: null, // the track id whose name the user has not seen yet
  listener: {}, // per track id: { notes: [{ pin, text }], pin, detail: false, reading: false, plan: null }
  libraries: null, // Settings > Sound libraries: {folder, folder_check, sfizz, libraries} from the engine
  downloads: {}, // instrument id -> {done, total, file}
};

// ---------------- engine bridge ----------------
let nextRequestId = 1;
const pending = new Map();

function send(command, fields = {}) {
  if (!tauri) return Promise.reject(new Error("Open Tidewell through the desktop app to reach the engine."));
  const id = nextRequestId++;
  const line = JSON.stringify({ id, command, ...fields });
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    tauri.core.invoke("engine_send", { line }).catch((error) => {
      pending.delete(id);
      reject(new Error(String(error)));
    });
  });
}

function onEngineMessage(message) {
  if (message.reply_to !== undefined && message.reply_to !== null) {
    const waiting = pending.get(message.reply_to);
    if (!waiting) return;
    pending.delete(message.reply_to);
    if (message.ok) waiting.resolve(message.result);
    else waiting.reject(new Error(message.error || "Engine error"));
    return;
  }
  if (message.event) onEvent(message);
}

// ---------------- helpers ----------------
// Opens the system's folder picker (Tauri's dialog plugin). Resolves to the chosen path, or "" when the listener
// closes it without choosing. Typing a path by hand stays possible everywhere a picker is offered.
// The system's file picker for an audio or video file (a reference track). Resolves to its path, or "".
async function pickAudioFile() {
  if (!tauri) return "";
  try {
    const chosen = await tauri.core.invoke("plugin:dialog|open", { options: { directory: false, multiple: false, title: "Choose a reference track",
      filters: [{ name: "Audio or video", extensions: ["wav", "flac", "mp3", "ogg", "aiff", "aif", "m4a", "aac", "mp4", "mkv", "mov", "webm", "opus"] }] } });
    return typeof chosen === "string" ? chosen : (chosen?.path || "");
  } catch (error) { toast(String(error), true); return ""; }
}

async function pickFolder(current) {
  if (!tauri) return "";
  try {
    const chosen = await tauri.core.invoke("plugin:dialog|open", { options: { directory: true, multiple: false, defaultPath: current || undefined, title: "Choose a folder" } });
    return typeof chosen === "string" ? chosen : (chosen?.path || "");
  } catch (error) { toast(String(error), true); return ""; }
}
function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[character]);
}
function duration(seconds) {
  const whole = Math.round(Number(seconds) || 0);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
}
// The engine keeps every time in UTC; the app shows them in the computer's own time zone.
function clock(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}
function localDateTime(iso) {
  if (!iso) return "";
  const date = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : iso.replace(" ", "T") + "Z");
  if (Number.isNaN(date.getTime())) return iso;
  const sameYear = date.getFullYear() === new Date().getFullYear();
  return date.toLocaleString([], { ...(sameYear ? {} : { year: "numeric" }), month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}
// A Material 3 snackbar at the bottom: a short message, optionally with one action (e.g. Undo).
function toast(text, isError = false, action = null) {
  const element = document.getElementById("toast");
  element.innerHTML = `<span class="toast-text">${escapeHtml(text)}</span>${action ? `<button type="button" class="toast-action">${escapeHtml(action.label)}</button>` : ""}`;
  element.className = isError ? "toast error" : "toast";
  element.hidden = false;
  element.querySelector(".toast-action")?.addEventListener("click", () => { element.hidden = true; action.run(); });
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (element.hidden = true), isError ? 9000 : action ? 8000 : 4000);
}

// A menu anchored to a button: items are {label, detail, run} (or {heading}, or "divider"). Closes on pick,
// outside click or Escape. Returns the menu element.
function openMenu(anchor, items, className = "") {
  closeMenus();
  const menu = document.createElement("div");
  menu.className = `menu ${className}`;
  menu.setAttribute("role", "menu");
  menu.innerHTML = items.map((item, index) => item === "divider" ? "<hr>"
    : item.heading ? `<div class="menu-heading">${escapeHtml(item.heading)}</div>`
    : item.html ? item.html
    : `<button type="button" role="menuitem" data-menu-index="${index}"${item.disabled ? " disabled" : ""}>${item.icon || ""}<span>${escapeHtml(item.label)}</span>${item.detail ? `<span class="menu-detail">${escapeHtml(item.detail)}</span>` : ""}</button>`).join("");
  document.body.appendChild(menu);
  const box = anchor.getBoundingClientRect();
  const width = menu.offsetWidth, height = menu.offsetHeight;
  menu.style.left = `${Math.max(8, Math.min(box.left, window.innerWidth - width - 8))}px`;
  menu.style.top = `${box.bottom + 4 + height > window.innerHeight - 8 ? Math.max(8, box.top - height - 4) : box.bottom + 4}px`;
  anchor.setAttribute("aria-expanded", "true");
  menu.querySelectorAll("[data-menu-index]").forEach((button) => button.addEventListener("click", () => { closeMenus(); items[Number(button.dataset.menuIndex)].run(); }));
  menu.querySelector("[role=menuitem], [role=option]")?.focus();
  menu.addEventListener("keydown", (event) => {
    const entries = [...menu.querySelectorAll("[role=menuitem]:not(:disabled), [role=option]")];
    const at = entries.indexOf(document.activeElement);
    if (event.key === "ArrowDown") { event.preventDefault(); entries[(at + 1) % entries.length]?.focus(); }
    if (event.key === "ArrowUp") { event.preventDefault(); entries[(at - 1 + entries.length) % entries.length]?.focus(); }
    if (event.key === "Escape") { closeMenus(); anchor.focus(); }
  });
  openMenu.anchor = anchor;
  return menu;
}
function closeMenus() {
  document.querySelectorAll(".menu").forEach((menu) => menu.remove());
  openMenu.anchor?.setAttribute("aria-expanded", "false");
  openMenu.anchor = null;
}
document.addEventListener("mousedown", (event) => { if (!event.target.closest(".menu") && event.target !== openMenu.anchor && !openMenu.anchor?.contains(event.target)) closeMenus(); });
window.addEventListener("resize", closeMenus);
document.addEventListener("scroll", (event) => { if (!event.target.closest?.(".menu")) closeMenus(); }, true);

// Material 3 dropdown menus in place of the system's own select boxes. The select stays in the page (hidden) and
// keeps its value, so code that reads .value or listens for change works unchanged.
function enhanceSelects(root) {
  root.querySelectorAll("select:not([data-enhanced])").forEach((select) => {
    select.dataset.enhanced = "true";
    const holder = document.createElement("span");
    holder.className = "dropdown-field";
    select.replaceWith(holder);
    holder.appendChild(select);
    const button = document.createElement("button");
    button.type = "button";
    button.className = "dropdown-button";
    button.setAttribute("aria-haspopup", "listbox");
    button.setAttribute("aria-expanded", "false");
    if (select.getAttribute("aria-label")) button.setAttribute("aria-label", select.getAttribute("aria-label"));
    if (select.style.width) holder.style.width = select.style.width;
    const label = () => { button.textContent = select.options[select.selectedIndex]?.textContent || ""; };
    label();
    holder.appendChild(button);
    select.addEventListener("change", label);
    button.addEventListener("click", () => {
      if (openMenu.anchor === button) { closeMenus(); return; }
      const menu = openMenu(button, [...select.options].map((option) => ({ html: `<button type="button" role="option" aria-selected="${option.selected}" data-value="${escapeHtml(option.value)}"><span class="check"></span><span>${escapeHtml(option.textContent)}</span></button>` })));
      menu.setAttribute("role", "listbox");
      menu.style.minWidth = `${button.offsetWidth}px`;
      menu.querySelector("[aria-selected=true]")?.focus();
      menu.querySelectorAll("[role=option]").forEach((option) => option.addEventListener("click", () => {
        closeMenus();
        if (select.value !== option.dataset.value) {
          select.value = option.dataset.value;
          select.dispatchEvent(new Event("input", { bubbles: true }));
          select.dispatchEvent(new Event("change", { bubbles: true }));
        }
        button.focus();
      }));
    });
  });
}

// A status as a coloured dot and text: it reads as information, never as something to click.
function statusLabel(status) {
  const kind = badgeClass(status).replace("badge", "").trim();
  return `<span class="status ${kind}">${escapeHtml(status)}</span>`;
}
function licenseLabel(tag, withHint = true) {
  if (!tag) return "";
  return `<span class="label tag-${tag}"${withHint ? ` title="${escapeHtml(LICENSE_TAG_HINTS[tag] || "")}"` : ""}>${escapeHtml(TAG_LABELS[tag] || RETIRED_TAG_LABELS[tag] || tag)}</span>`;
}
function fileUrl(path) {
  return tauri ? tauri.core.convertFileSrc(path) : path;
}
function reveal(path) {
  if (tauri) tauri.core.invoke("reveal", { path }).catch((error) => toast(String(error), true));
}
function badgeClass(status) {
  if (["accepted", "critic accepts", "repeat", "finished", "downloaded", "found"].includes(status)) return "badge done";
  if (["issues", "fixed, awaiting review", "arranged", "to revise", "needs notes", "rendering", "producing"].includes(status)) return "badge work";
  if (["needs you", "failed", "stopped"].includes(status)) return "badge bad";
  return "badge";
}
const ICONS = {
  trash: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/></svg>`,
  pencil: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>`,
  copy: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>`,
  play: `<svg width="22" height="22" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5.5v13a1 1 0 0 0 1.5.86l10.5-6.5a1 1 0 0 0 0-1.72L9.5 4.64A1 1 0 0 0 8 5.5Z"/></svg>`,
  pause: `<svg width="22" height="22" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/></svg>`,
  volume: `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 5 6 9H2v6h4l5 4V5Z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/><path d="M19 5a10 10 0 0 1 0 14"/></svg>`,
  resume: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v5h5"/><path d="m10 9 5 3-5 3Z" fill="currentColor"/></svg>`,
  pin: `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 22s7-7.2 7-12.5A7 7 0 0 0 5 9.5C5 14.8 12 22 12 22Z"/><circle cx="12" cy="9.5" r="2.5"/></svg>`,
  back: `<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19 12H5"/><path d="m12 19-7-7 7-7"/></svg>`,
  more: `<svg width="20" height="20" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="12" cy="5" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="12" cy="19" r="1.8"/></svg>`,
  folder: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/></svg>`,
  files: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8Z"/><path d="M14 3v5h5"/></svg>`,
  sparkle: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m12 3 1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2Z"/></svg>`,
};

// Continues a stopped or failed track where it left off; the Producing screen takes over from the engine's events.
async function resumeTrack(trackId) {
  try { await send("resume_track", { track_id: trackId }); }
  catch (error) { toast(error.message, true); }
}

// What each agent is doing while its Claude call runs, in plain words, until its own reply arrives.
function activityText(agent, section) {
  const where = section ? ` ${section}` : "";
  return {
    producer: "Looking at where the track stands and deciding the next step",
    concept: "Shaping the track's identity: title, key, tempo, instruments and how they sit in the mix",
    structure: "Splitting the length into sections, and deciding which ones repeat with a variation",
    arranger: `Writing the notes for section${where}, part by part`,
    critic: `Listening through section${where} and noting anything that sounds off`,
    fixer: `Changing section${where} where the Critic or the realism check heard problems`,
    performer: `Playing section${where} as the session players would: breaths, ranges, touch`,
    reviser: "Turning your feedback into instructions for each section",
    mixer: "Listening to the measured mix and adjusting levels, EQ, width and the room",
  }[agent] || "Working";
}
// "just now", "2 min ago", "1 h ago": how long ago a log entry happened.
function timeAgo(iso) {
  if (!iso) return "";
  const seconds = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (Number.isNaN(seconds)) return "";
  if (seconds < 45) return "just now";
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  return `${Math.floor(seconds / 3600)} h ago`;
}
const AGENT_NAMES = { producer: "Producer", concept: "Concept", structure: "Structure", arranger: "Arranger", critic: "Critic", fixer: "Fixer", performer: "Performer", reviser: "Reviser", mixer: "Mixer" };

// ---------------- events from the engine ----------------
function onEvent(event) {
  const production = state.production;
  if (event.event === "library_progress") {
    state.downloads[event.instrument] = { done: event.done, total: event.total, file: event.file };
    drawDownloadProgress(event.instrument);
    return;
  }
  if (event.event === "tracks_moving") {
    const line = document.getElementById("move-progress");
    if (line) {
      line.querySelector(".bar span").style.width = `${event.total_bytes ? Math.round(event.done_bytes / event.total_bytes * 100) : 100}%`;
      line.querySelector(".move-text").textContent = event.title ? `Moving track ${event.index} of ${event.count}: ${event.title} · ${bytesText(event.done_bytes)} of ${bytesText(event.total_bytes)}` : "Finishing…";
    }
    return;
  }
  if (event.event === "library_done") {
    delete state.downloads[event.instrument];
    if (currentRoute().name === "settings") refreshLibraries();
    return;
  }
  if (event.event === "render_sounds") {
    if (production) production.sounds = event.sounds;
    if (production) production.quality = event.quality;
    if (currentRoute().name === "producing") render();
    return;
  }
  switch (event.event) {
    case "track_started":
      state.production = {
        trackId: event.track_id, title: "", length: event.length_seconds, version: event.version,
        sections: new Map(), log: [], current: null, renderStep: "", renderFraction: 0, renderPart: 0, renderParts: 0,
        finished: false, failed: "", failureDetail: "", startedAt: Date.now(),
      };
      document.getElementById("nav-producing").hidden = false;
      location.hash = "#/producing";
      if (event.resumed || event.revision || event.rendered_again) refreshTitle();
      break;
    case "agent_started": {
      const section = (event.label || "").split(" · ")[1] || (event.scope && event.scope !== "track" ? event.scope : "");
      if (production) production.current = { agent: event.agent, section, since: Date.now(), text: activityText(event.agent, section), working: true };
      production?.log.push({ time: event.time, text: `→ ${event.label || event.agent}` });
      break;
    }
    case "agent_text":
      if (production?.current && production.current.agent === event.agent) production.current.text = event.text;
      production?.log.push({ time: event.time, text: `${event.agent}: ${event.text}` });
      if (production && event.agent === "concept" && !production.title) refreshTitle();
      break;
    case "agent_ended":
      if (production?.current && production.current.agent === event.agent) production.current.working = false;
      break;
    case "agent_error":
      production?.log.push({ time: event.time, text: `${event.agent} error: ${event.error}`, error: true });
      break;
    case "log":
      production?.log.push({ time: event.time, text: event.text });
      break;
    case "section_status":
      production?.sections.set(event.section, event);
      break;
    case "needs_you":
      state.needsYou = { ...event, choice: "guide" };
      openNeedsYou();
      break;
    case "render_progress":
      if (production) {
        production.renderStep = event.step;
        production.renderFraction = event.fraction;
        production.renderPart = event.part || 0;
        production.renderParts = event.parts || 0;
        production.current = { agent: "render", section: "", since: production.current?.agent === "render" ? production.current.since : Date.now(), text: event.step, working: true };
      }
      break;
    case "track_finished":
      if (production) { production.finished = true; production.current = null; }
      state.justFinished = event.track_id;
      toast("Track finished. Listen to it, then rename it if you like.");
      notifyTrackReady(production);
      location.hash = `#/track/${event.track_id}`;
      break;
    case "track_failed":
      if (production) { production.stoppedAt = describeCurrent(production); production.failed = event.error; production.failureDetail = event.detail || ""; production.current = null; }
      break;
    case "track_stopped":
      if (production) { production.failed = "Stopped."; production.current = null; }
      break;
    case "engine_failed":
    case "engine_stopped":
      setConnection(false, event.error || "The engine stopped. Restart the app.");
      if (production && !production.finished && !production.failed) {
        production.stoppedAt = describeCurrent(production);
        production.failed = "The engine stopped unexpectedly, so this track could not be finished.";
        production.failureDetail = state.engineLog.join("\n");
        production.current = null;
      }
      break;
  }
  if (currentRoute().name === "producing") render();
}

// A system notification when a track is ready and Tidewell isn't the window in front (Settings can turn it off).
function notifyTrackReady(production) {
  if (!tauri || document.hasFocus() || state.settings?.notify_when_ready === false) return;
  const title = production?.title || "Your track";
  const length = production?.length ? ` (${duration(production.length)})` : "";
  tauri.core.invoke("notify", { title: "Your track is ready", body: `${title}${length} is ready to listen to in Tidewell.` })
    .catch((error) => console.debug("[notification]", error));
}

// Where a production was when it stopped, in plain words, for the error panel.
function describeCurrent(production) {
  const current = production.current;
  if (!current) return "";
  if (current.agent === "render") return `It stopped while building the audio: ${current.text}.`;
  return `It stopped while the ${AGENT_NAMES[current.agent] || current.agent} was working${current.section ? " on section " + current.section : ""}.`;
}

// The engine's own messages (Python warnings, errors and tracebacks) arrive here; an error also shows on screen.
function onEngineLog(line) {
  state.engineLog.push(line);
  console.debug("[engine]", line);
}

async function refreshTitle() {
  if (!state.production) return;
  try {
    const track = await send("get_track", { track_id: state.production.trackId });
    state.production.title = track.title;
    state.production.concept = track.concept;
    if (currentRoute().name === "producing") render();
  } catch (error) { /* the title shows once available */ }
}

function setConnection(ok, detail) {
  document.getElementById("connection-dot").className = ok ? "dot ok" : "dot bad";
  document.getElementById("connection-text").textContent = ok ? "Claude Code connected" : "Claude Code not ready";
  document.getElementById("connection-detail").textContent = detail || "";
}

async function checkConnection() {
  try {
    const status = await send("status");
    setConnection(status.claude_available, status.claude_available ? `Your subscription · ${status.models.producer}` : status.claude_detail);
  } catch (error) {
    setConnection(false, error.message);
  }
}

// ---------------- routing ----------------
function currentRoute() {
  const hash = location.hash || "#/new";
  const [, name = "new", id] = hash.split("/");
  return { name, id };
}

function render() {
  const route = currentRoute();
  document.querySelectorAll("[data-nav]").forEach((link) => link.classList.toggle("active", link.dataset.nav === route.name || (route.name === "track" && link.dataset.nav === "library")));
  const view = document.getElementById("view");
  const renderers = { new: renderNew, producing: renderProducing, track: renderTrack, library: renderLibrary, settings: renderSettings };
  (renderers[route.name] || renderNew)(view, route);
}

window.addEventListener("hashchange", render);

// ---------------- New track ----------------
// One line about a measured reference track: tempo, key, busyness, tone and width, in words.
function referenceSummary(reference) {
  const balance = reference.measurements?.band_balance_db || {};
  const air = balance["air (8-16 kHz)"] ?? -30;
  const tone = air > -20 ? "bright" : air < -28 ? "dark" : "balanced";
  const width = reference.measurements?.stereo?.width_db ?? -12;
  const space = width > -8 ? "wide" : width < -14 ? "narrow" : "medium width";
  const busy = reference.notes_per_second > 7 ? "busy" : reference.notes_per_second < 4 ? "sparse" : "moderately busy";
  return `About ${Math.round(reference.tempo_bpm)} BPM · ${escapeHtml(reference.key)} · ${busy} · ${tone} · ${space} · ${reference.measurements?.loudness_lufs} LUFS`;
}

// The export choice as one line: "WAV + MP3 320 · 48 kHz · 24-bit".
function exportSummary(form) {
  const formats = form.formats.length ? form.formats.map((format) => format === "mp3" ? "MP3 320" : format.toUpperCase()).join(" + ") : "no files picked";
  return `${formats} · ${form.sampleRate === 44100 ? "44.1" : "48"} kHz · ${form.bitDepth}-bit`;
}

function renderNew(view) {
  const form = state.form;
  const instrumentById = new Map(INSTRUMENTS.map((instrument) => [instrument.id, instrument]));
  const licenseChoice = LICENSE_CHOICES.find((choice) => choice.id === form.license) || LICENSE_CHOICES[0];
  form.sources = form.sources || [];
  const sources = soundSources(licenseChoice);
  form.sources = form.sources.filter((id) => sources.some((source) => source.id === id));
  const inSources = (instrument) => !form.sources.length || form.sources.includes(instrument.source);
  const licensed = (instrument) => !instrument.unusable && licenseChoice.tags.includes(instrument.tag || "free");
  const allowed = (instrument) => licensed(instrument) && inSources(instrument);
  const notAllowed = form.instruments.filter((id) => instrumentById.has(id) && !licensed(instrumentById.get(id)));
  const outsideSources = form.instruments.filter((id) => instrumentById.has(id) && licensed(instrumentById.get(id)) && !inSources(instrumentById.get(id)));
  const realisticCount = INSTRUMENTS.filter((instrument) => instrument.real && allowed(instrument)).length;
  const seenTitles = new Set();
  const finished = state.tracks.filter((track) => track.status === "finished" && !seenTitles.has(track.title) && seenTitles.add(track.title));
  const recent = finished.slice(0, 3).map((track) => `
    <a href="#/track/${track.id}" class="section-row" style="text-decoration:none;color:inherit">
      <span style="flex:1">${escapeHtml(track.title)}<br><span class="muted small">${escapeHtml(track.genre || "")}${track.key ? " · " + escapeHtml(track.key) : ""}</span></span>
      <span class="muted small">${duration(track.length_seconds)}</span>
    </a>`).join("") || `<p class="muted small">No tracks yet.</p>`;
  const tagBadge = (tag) => tag && tag !== "free" ? ` ${licenseLabel(tag, false)}` : "";
  const picked = form.instruments.map((id) => {
    const instrument = instrumentById.get(id);
    const blocked = notAllowed.includes(id) || outsideSources.includes(id);
    return `<span class="chip${blocked ? " blocked" : ""}" title="${notAllowed.includes(id) ? "Not allowed by the license you picked" : outsideSources.includes(id) ? "Not in the sound sources you picked" : ""}">${escapeHtml(instrument?.label || id)}${tagBadge(instrument?.tag)}<button type="button" class="remove" data-remove="${escapeHtml(id)}" aria-label="Remove ${escapeHtml(instrument?.label || id)}">×</button></span>`;
  }).join("");
  const suggestion = state.suggestion;
  view.innerHTML = `
  <div class="page"><div class="columns">
    <div class="column-main">
      <div class="page-head"><div><h1>New track</h1><p class="lead">Say what you're making and pick a length. Claude produces a full instrumental track.</p></div>
        <button type="button" class="button" id="reset-all">Reset all</button></div>
      ${form.template ? `<div class="template-banner">${ICONS.copy}<span style="flex:1">Based on <strong>${escapeHtml(form.template.title)}</strong>. Change anything you like, or press Generate as it is for a similar track.</span><button type="button" class="button text" id="clear-template">Start blank</button></div>` : ""}
      <section class="card">
        <div class="row" style="justify-content:space-between;align-items:center;gap:16px">
          <div><h2 style="margin-bottom:4px">License</h2><p class="muted small" style="margin:0">${escapeHtml(licenseChoice.hint)}</p></div>
          <div class="segmented" role="group" aria-label="Which sounds the track may use">
            ${LICENSE_CHOICES.map((choice) => `<button type="button" data-license="${choice.id}" aria-pressed="${form.license === choice.id}">${escapeHtml(choice.label)}</button>`).join("")}
          </div>
        </div>
        ${outsideSources.length ? `<p class="license-warning">${outsideSources.length === 1 ? "One of your picked instruments isn't" : `${outsideSources.length} of your picked instruments aren't`} in the sound sources you picked: ${escapeHtml(outsideSources.map((id) => instrumentById.get(id).label).join(", "))}. Remove ${outsideSources.length === 1 ? "it" : "them"} or add ${outsideSources.length === 1 ? "its source" : "their sources"} below.</p>` : ""}
        ${notAllowed.length ? `<p class="license-warning">${notAllowed.length === 1 ? "One of your picked instruments isn't" : `${notAllowed.length} of your picked instruments aren't`} allowed by this license: ${escapeHtml(notAllowed.map((id) => instrumentById.get(id).label).join(", "))}. Remove ${notAllowed.length === 1 ? "it" : "them"} or pick another license.</p>` : ""}
      </section>
      <section class="card">
        <h2 style="margin-bottom:4px">What are you making?</h2>
        <p class="muted small" style="margin:0 0 12px">A mood, a use, a style or an artist whose feel you want, in your own words. Suggest fills in genres, instruments and length; the track itself is always original.</p>
        <textarea id="vibe" rows="2" placeholder="e.g. relaxing rain for studying · a head banger like Linkin Park · tense music for a boss fight · warm lo-fi for a cooking video">${escapeHtml(form.vibe)}</textarea>
        <div class="row" style="margin-top:12px"><button type="button" class="button tonal" id="suggest" ${form.vibe.trim() ? "" : "disabled"}>${ICONS.sparkle} Suggest settings</button></div>
        ${suggestion?.loading ? `<div class="suggestion"><span class="thinking">Claude is thinking about what “${escapeHtml(suggestion.inspiration)}” sounds like</span></div>` : ""}
        ${suggestion && !suggestion.loading ? `<div class="suggestion"><strong style="color:var(--text)">Suggested:</strong> ${escapeHtml(suggestion.summary)}<br>
          <span class="muted small">Genres: ${escapeHtml(suggestion.genres.join(", "))} · Instruments: ${escapeHtml(suggestion.instruments.map((id) => instrumentById.get(id)?.label || id).join(", "))}${suggestion.minutes ? ` · ${suggestion.minutes[0]}–${suggestion.minutes[1]} min` : ""}</span>
          <div class="row"><button type="button" class="button primary" id="apply-suggestion">Use these</button><button type="button" class="button" id="dismiss-suggestion">Dismiss</button></div></div>` : ""}
        <div class="reference">
          <h3 style="margin:18px 0 4px;font-size:14px">Reference track <span class="muted small" style="font-weight:normal">(optional)</span></h3>
          <p class="muted small" style="margin:0 0 10px">A song or recording whose sound you want: Tidewell measures its tempo, key, busyness, tone, width and dynamics, and the agents aim for it. Its melodies are never copied.</p>
          ${form.reference?.loading ? `<p class="thinking small">Measuring ${escapeHtml(form.reference.file)}…</p>`
            : form.reference ? `<div class="reference-card"><div><strong>${escapeHtml(form.reference.file)}</strong> <span class="muted small">${duration(form.reference.seconds)}</span><br>
              <span class="muted small">${referenceSummary(form.reference)}</span></div><button type="button" class="button text" id="remove-reference">Remove</button></div>`
            : `<button type="button" class="button" id="pick-reference">Choose a file…</button> <span class="muted small">WAV, FLAC, MP3, M4A or a screen recording</span>`}
        </div>
      </section>
      <section class="card">
        <h2>Length and sound</h2>
        <div class="row length-boxes" style="align-items:flex-end">
          <label class="field">Minimum (minutes)<input id="minimum" type="number" min="1" step="0.5" value="${form.minimum}" placeholder="e.g. 3"></label>
          <span class="muted" style="padding-bottom:12px">to</span>
          <label class="field">Maximum (minutes)<input id="maximum" type="number" min="1" step="0.5" value="${form.maximum}" placeholder="e.g. 5"></label>
        </div>
        <p class="muted small" style="margin:8px 0 18px">The producer picks an exact length inside this range.</p>
        <div class="field" style="display:flex;flex-direction:column;gap:8px;font-size:13px;color:#AEB6C4">Sound
          <div class="segmented" role="group" aria-label="Sound quality" style="width:max-content">
            <button type="button" data-quality="standard" aria-pressed="${form.quality === "standard"}">Standard</button>
            <button type="button" data-quality="realistic" aria-pressed="${form.quality === "realistic"}">Realistic</button>
          </div>
          <span class="muted small">${form.quality === "realistic" ? `Real instruments only: real recordings and real synths, never the General MIDI set. ${realisticCount} real sound${realisticCount === 1 ? "" : "s"} available for this license and these sources. <a href="#/settings">Get more in Settings</a>.` : form.quality === "standard" ? "Every sound, including the small General MIDI set: fast and complete." : "Standard: every sound, including the small General MIDI set. Realistic: real instruments only."}</span>
        </div>
      </section>
      <section class="card" id="sources-card">${soundSourcesHtml(sources, form.sources)}</section>
      <section class="card">
        <h2 style="margin-bottom:4px">Genres</h2>
        <p class="muted small" style="margin:0">Pick one, or several and the producer chooses among them.</p>
        <input id="genre-search" type="search" placeholder="Search ${GENRES.length} genres, e.g. metal, lo-fi, waltz" value="${escapeHtml(form.genreSearch)}" style="width:100%;margin-top:14px">
        <div class="genre-groups" id="genre-chips"></div>
      </section>
      <section class="card">
        <div class="row" style="justify-content:space-between;align-items:flex-start">
          <div><h2 style="margin-bottom:4px">Instruments <span class="muted" style="font-weight:400">(optional)</span></h2>
          <p class="muted small" style="margin:0">Leave empty and the producer picks every instrument. Only sounds your license allows are listed.</p></div>
          ${form.instruments.length ? `<div class="segmented" role="group" aria-label="How to use the instruments you pick">
            <button type="button" data-mode="add" aria-pressed="${!form.onlyTheseInstruments}">Use these, add others if needed</button>
            <button type="button" data-mode="only" aria-pressed="${form.onlyTheseInstruments}">Only these</button>
          </div>` : ""}
        </div>
        <div class="picked" style="margin-top:14px">${picked || `<span class="muted small" style="align-self:center">No instruments picked.</span>`}</div>
        <input id="instrument-search" type="search" placeholder="Search ${INSTRUMENTS.filter(allowed).length} instruments, e.g. piano, cello, distorted guitar" style="width:100%;margin-top:14px">
        <div class="instrument-browser" id="instrument-browser"></div>
      </section>
      <section class="card">
        <h2 style="margin-bottom:8px">Export</h2>
        <div class="export-line"><span id="export-summary">${escapeHtml(exportSummary(form))}</span><button type="button" class="button text" id="export-toggle">${form.exportOpen ? "Done" : "Change"}</button></div>
        <p class="muted small" style="margin:4px 0 0">${form.exportOpen ? "For this track only; Settings keeps the defaults for new tracks." : "From Settings › Sound and export."}</p>
        <div class="settings-grid" style="margin-top:14px" ${form.exportOpen ? "" : "hidden"}>
          <div class="field" style="grid-column:1 / -1">Files
            <div class="chips">${["wav", "flac", "mp3"].map((format) => `<button type="button" class="chip" data-format="${format}" aria-pressed="${form.formats.includes(format)}">${format.toUpperCase()}${format === "flac" ? " (lossless, smaller)" : format === "mp3" ? " 320" : ""}</button>`).join("")}</div>
            <span class="help">${EXPORT_HELP.formats}</span>
          </div>
          <label class="field">Sample rate<select id="sample-rate"><option value="48000" ${form.sampleRate === 48000 ? "selected" : ""}>48 kHz (recommended)</option><option value="44100" ${form.sampleRate === 44100 ? "selected" : ""}>44.1 kHz</option></select>
            <span class="help" id="sample-rate-help">${EXPORT_HELP.sampleRate[form.sampleRate]}</span></label>
          <label class="field">Bit depth<select id="bit-depth"><option value="24" ${form.bitDepth === 24 ? "selected" : ""}>24-bit (recommended)</option><option value="16" ${form.bitDepth === 16 ? "selected" : ""}>16-bit</option></select>
            <span class="help" id="bit-depth-help">${EXPORT_HELP.bitDepth[form.bitDepth]}</span></label>
        </div>
      </section>
      <div class="action-bar">
        <span class="summary" id="summary"></span>
        <button type="button" class="button primary big" id="generate">Generate</button>
      </div>
    </div>
    <aside class="column-side" aria-label="Recent tracks">
      <section class="card"><h2>Recent tracks</h2><div class="stack">${recent}</div>
        <a href="#/library" class="button text" style="margin:10px 0 0 -12px">Open library</a>
        <p class="muted small" style="margin:12px 0 0">The producer reads a one-line summary of your past tracks, so each new one comes out different on purpose. Claude names each track; you can rename it after you hear it.</p></section>
    </aside>
  </div></div>`;

  const drawGenres = () => {
    const search = form.genreSearch.trim().toLowerCase();
    const groups = [...new Set((GENRE_GROUPS.length ? GENRE_GROUPS : GENRES.map((name) => ({ name, group: "Genres" }))).map((item) => item.group))];
    const html = groups.map((group) => {
      const members = (GENRE_GROUPS.length ? GENRE_GROUPS : GENRES.map((name) => ({ name, group: "Genres" }))).filter((item) => item.group === group && (!search || `${item.name} ${group}`.toLowerCase().includes(search)));
      if (!members.length) return "";
      // Collapsed, each group shows its first six genres (plus any you picked); search and Show all show everything.
      const shown = search || form.genresOpen ? members : members.filter((item, index) => index < 6 || form.genres.includes(item.name));
      return `<div class="family">${escapeHtml(group)}</div><div class="chips">${shown.map((item) => `<button type="button" class="chip" data-genre="${escapeHtml(item.name)}" aria-pressed="${form.genres.includes(item.name)}">${escapeHtml(item.name)}</button>`).join("")}</div>`;
    }).join("");
    const holder = view.querySelector("#genre-chips");
    const total = (GENRE_GROUPS.length ? GENRE_GROUPS : GENRES).length;
    holder.innerHTML = (html || `<p class="muted small">No genre matches “${escapeHtml(search)}”.</p>`)
      + (search ? "" : `<button type="button" class="button text show-more" id="genres-toggle">${form.genresOpen ? "Show fewer genres" : `Show all ${total} genres`}</button>`);
    holder.querySelector("#genres-toggle")?.addEventListener("click", () => { form.genresOpen = !form.genresOpen; drawGenres(); });
    holder.querySelectorAll("[data-genre]").forEach((chip) => chip.addEventListener("click", () => {
      const genre = chip.dataset.genre;
      form.genres = form.genres.includes(genre) ? form.genres.filter((item) => item !== genre) : [...form.genres, genre];
      chip.setAttribute("aria-pressed", String(form.genres.includes(genre)));
      updateSummary();
    }));
  };

  const drawBrowser = () => {
    const search = view.querySelector("#instrument-search").value.trim().toLowerCase();
    const visible = INSTRUMENTS.filter(allowed);
    if (!search && !form.instrumentsOpen) {
      const browser = view.querySelector("#instrument-browser");
      browser.classList.add("collapsed");
      browser.innerHTML = `<button type="button" class="button text" id="instruments-toggle" style="margin-left:-12px">Browse all ${visible.length} instruments</button>`;
      browser.querySelector("#instruments-toggle").addEventListener("click", () => { form.instrumentsOpen = true; drawBrowser(); });
      return;
    }
    const families = [...new Set(visible.map((instrument) => instrument.family))];
    const groups = families.map((familyName) => {
      const members = visible.filter((instrument) => instrument.family === familyName && (!search || `${instrument.label} ${instrument.name} ${familyName}`.toLowerCase().includes(search)));
      if (!members.length) return "";
      return `<div class="family">${escapeHtml(familyName)}</div><div class="options">${members.map((instrument) => `<button type="button" class="chip" data-instrument="${escapeHtml(instrument.id)}" aria-pressed="${form.instruments.includes(instrument.id)}" title="${escapeHtml(instrument.name)}">${escapeHtml(instrument.label)}${instrument.real ? ` <span class="label realistic">Real</span>` : ""}${tagBadge(instrument.tag)}</button>`).join("")}</div>`;
    }).join("");
    const browser = view.querySelector("#instrument-browser");
    browser.classList.remove("collapsed");
    browser.innerHTML = (groups || `<p class="muted small" style="padding:14px">No instrument matches “${escapeHtml(search)}”.</p>`)
      + (search ? "" : `<button type="button" class="button text" id="instruments-toggle" style="margin:4px 0 8px 2px">Hide the list</button>`);
    browser.querySelector("#instruments-toggle")?.addEventListener("click", () => { form.instrumentsOpen = false; drawBrowser(); });
    browser.querySelectorAll("[data-instrument]").forEach((chip) => chip.addEventListener("click", () => {
      const id = chip.dataset.instrument;
      form.instruments = form.instruments.includes(id) ? form.instruments.filter((item) => item !== id) : [...form.instruments, id];
      const keep = view.querySelector("#instrument-search").value;
      const scroll = browser.scrollTop;
      renderNew(view);
      view.querySelector("#instrument-search").value = keep;
      drawBrowser();
      view.querySelector("#instrument-browser").scrollTop = scroll;
    }));
  };

  // Generate stays off until the listener has filled in what a track needs; the bar says what's still missing.
  const updateSummary = () => {
    const minimum = Number(form.minimum), maximum = Number(form.maximum);
    const lengthOk = form.minimum !== "" && form.maximum !== "" && minimum > 0 && maximum >= minimum;
    const missing = [];
    if (!lengthOk) missing.push(form.minimum !== "" && form.maximum !== "" && maximum < minimum ? "a maximum at least as long as the minimum" : "a length");
    if (!form.quality) missing.push("a sound (Standard or Realistic)");
    if (!form.genres.length) missing.push("at least one genre");
    if (!form.formats.length) missing.push("at least one file type");
    const parts = [licenseChoice.label];
    if (lengthOk) parts.push(`${form.minimum}–${form.maximum} min`);
    if (form.genres.length) parts.push(form.genres.join(", "));
    if (form.instruments.length) parts.push(`${form.instruments.length} instrument${form.instruments.length === 1 ? "" : "s"}${form.onlyTheseInstruments ? " only" : ""}`);
    if (form.quality) parts.push(form.quality === "realistic" ? "realistic sound" : "standard sound");
    parts.push(form.sources.length ? `${form.sources.length} sound source${form.sources.length === 1 ? "" : "s"}` : "all sound sources");
    parts.push(form.formats.map((format) => format.toUpperCase()).join(" + "));
    const summary = document.getElementById("summary");
    summary.innerHTML = notAllowed.length ? `<span class="missing">Remove the instruments your license doesn't allow.</span>`
      : outsideSources.length ? `<span class="missing">Remove the instruments outside your sound sources, or add their sources.</span>`
      : missing.length ? `<span class="missing">Still needed: ${escapeHtml(missing.join(", "))}.</span>` : escapeHtml(parts.join(" · "));
    document.getElementById("generate").disabled = Boolean(missing.length || notAllowed.length || outsideSources.length);
    const exportLine = document.getElementById("export-summary");
    if (exportLine) exportLine.textContent = exportSummary(form);
  };
  drawGenres();
  drawBrowser();
  updateSummary();
  view.querySelectorAll("[data-license]").forEach((button) => button.addEventListener("click", () => { form.license = button.dataset.license; state.suggestion = null; renderNew(view); }));
  view.querySelectorAll("[data-quality]").forEach((button) => button.addEventListener("click", () => { form.quality = button.dataset.quality; renderNew(view); }));
  // All is on while nothing else is picked: picking a source turns All off, clearing every pick turns it back on.
  view.querySelectorAll("[data-source]").forEach((chip) => chip.addEventListener("click", () => {
    const id = chip.dataset.source;
    form.sources = id === "all" ? [] : form.sources.includes(id) ? form.sources.filter((item) => item !== id) : [...form.sources, id];
    state.suggestion = null;
    renderNew(view);
  }));
  view.querySelectorAll("[data-format]").forEach((button) => button.addEventListener("click", () => {
    const format = button.dataset.format;
    form.formats = form.formats.includes(format) ? form.formats.filter((item) => item !== format) : [...form.formats, format];
    button.setAttribute("aria-pressed", String(form.formats.includes(format)));
    updateSummary();
  }));
  view.querySelector("#sample-rate").addEventListener("change", (event) => { form.sampleRate = Number(event.target.value); view.querySelector("#sample-rate-help").textContent = EXPORT_HELP.sampleRate[form.sampleRate]; updateSummary(); });
  view.querySelector("#bit-depth").addEventListener("change", (event) => { form.bitDepth = Number(event.target.value); view.querySelector("#bit-depth-help").textContent = EXPORT_HELP.bitDepth[form.bitDepth]; updateSummary(); });
  view.querySelector("#export-toggle").addEventListener("click", () => { form.exportOpen = !form.exportOpen; renderNew(view); });
  view.querySelector("#genre-search").addEventListener("input", (event) => { form.genreSearch = event.target.value; drawGenres(); });
  view.querySelector("#minimum").addEventListener("input", (event) => { form.minimum = event.target.value === "" ? "" : Number(event.target.value); updateSummary(); });
  view.querySelector("#maximum").addEventListener("input", (event) => { form.maximum = event.target.value === "" ? "" : Number(event.target.value); updateSummary(); });
  view.querySelector("#vibe").addEventListener("input", (event) => {
    form.vibe = event.target.value;
    view.querySelector("#suggest").disabled = !form.vibe.trim();
  });
  view.querySelector("#instrument-search").addEventListener("input", drawBrowser);
  view.querySelector("#suggest").addEventListener("click", async () => {
    const text = form.vibe.trim();
    state.suggestion = { loading: true, inspiration: text };
    renderNew(view);
    try {
      const result = await send("suggest_from_inspiration", { inspiration: text, genres: GENRES, license: form.license, quality: form.quality || "standard", sources: form.sources });
      state.suggestion = { ...result, inspiration: text };
    } catch (error) { state.suggestion = null; toast(error.message, true); }
    if (currentRoute().name === "new") renderNew(view);
  });
  view.querySelector("#apply-suggestion")?.addEventListener("click", () => {
    const suggestionNow = state.suggestion;
    form.genres = suggestionNow.genres.filter((genre) => GENRES.includes(genre));
    form.instruments = suggestionNow.instruments.filter((id) => instrumentById.has(id));
    if (suggestionNow.minutes) [form.minimum, form.maximum] = suggestionNow.minutes;
    form.inspiration = suggestionNow.inspired_by || "";
    if (!form.quality && form.instruments.some((id) => instrumentById.get(id)?.kind === "sfz")) form.quality = "realistic";
    state.suggestion = null;
    renderNew(view);
  });
  view.querySelector("#dismiss-suggestion")?.addEventListener("click", () => { state.suggestion = null; renderNew(view); });
  // One click resets; the snackbar's Undo brings everything back, so a stray click never costs anything.
  view.querySelector("#reset-all").addEventListener("click", () => {
    const before = { form: state.form, suggestion: state.suggestion };
    state.form = emptyForm();
    state.suggestion = null;
    renderNew(view);
    toast("Selections cleared.", false, { label: "Undo", run: () => { state.form = before.form; state.suggestion = before.suggestion; if (currentRoute().name === "new") renderNew(document.getElementById("view")); } });
  });
  view.querySelector("#pick-reference")?.addEventListener("click", async () => {
    const path = await pickAudioFile();
    if (!path) return;
    form.reference = { loading: true, file: path.split(/[\\/]/).pop() };
    renderNew(view);
    try { form.reference = await send("analyze_reference", { path }); }
    catch (error) { form.reference = null; toast(error.message, true); }
    if (currentRoute().name === "new") renderNew(view);
  });
  view.querySelector("#remove-reference")?.addEventListener("click", () => { form.reference = null; renderNew(view); });
  view.querySelector("#clear-template")?.addEventListener("click", () => { state.form = emptyForm(); renderNew(view); });
  view.querySelectorAll("[data-remove]").forEach((button) => button.addEventListener("click", () => {
    form.instruments = form.instruments.filter((id) => id !== button.dataset.remove);
    if (!form.instruments.length) form.onlyTheseInstruments = false;
    renderNew(view);
  }));
  view.querySelectorAll("[data-mode]").forEach((button) => button.addEventListener("click", () => { form.onlyTheseInstruments = button.dataset.mode === "only"; renderNew(view); }));
  view.querySelector("#generate").addEventListener("click", async () => {
    if (!(form.minimum > 0 && form.maximum >= form.minimum)) return toast("Enter both lengths in minutes.", true);
    const unreal = form.quality === "realistic" ? form.instruments.map((id) => instrumentById.get(id)).filter((instrument) => instrument && !instrument.real) : [];
    if (unreal.length && !(await confirmUnrealPicks(unreal))) return;
    try {
      await send("produce", {
        minimum_minutes: form.minimum, maximum_minutes: form.maximum, genres: form.genres, vibe: form.vibe,
        inspiration: form.inspiration.trim(), instruments: form.instruments, only_these_instruments: form.onlyTheseInstruments,
        license: form.license, quality: form.quality, export: { formats: form.formats, sample_rate: form.sampleRate, bit_depth: form.bitDepth },
        sources: form.sources,
        reference: form.reference && !form.reference.loading ? form.reference : null,
      });
    } catch (error) { toast(error.message, true); }
  });
}

// New track > Sound sources: every place a sound can come from (built in, each downloaded or own library, each plugin
// sound), with the ones the license allows. All is the default; picking any source narrows Suggest and the producer to it.
function soundSources(licenseChoice) {
  const found = new Map();
  for (const instrument of INSTRUMENTS) {
    if (instrument.unusable || !licenseChoice.tags.includes(instrument.tag || "free")) continue;
    if (found.has(instrument.source)) continue;
    const group = instrument.source === "builtin" ? "general" : instrument.kind === "plugin" ? "plugins" : instrument.source.startsWith("own_") ? "own" : "libraries";
    found.set(instrument.source, { id: instrument.source, label: instrument.source_label || instrument.source, group, tag: instrument.tag });
  }
  return [...found.values()];
}

function soundSourcesHtml(sources, picked) {
  const chip = (source) => `<button type="button" class="chip" data-source="${escapeHtml(source.id)}" aria-pressed="${picked.includes(source.id)}">${escapeHtml(source.label)}${source.group === "plugins" ? ` ${licenseLabel(source.tag, false)}` : ""}</button>`;
  const group = (title, members) => members.length ? `<div class="family">${title}</div><div class="chips">${members.map(chip).join("")}</div>` : "";
  const of = (name) => sources.filter((source) => source.group === name);
  return `<h2 style="margin-bottom:4px">Sound sources</h2>
    <p class="muted small" style="margin:0">Where this track's sounds may come from. Suggest settings and the producer only use what you pick here.</p>
    <div class="genre-groups">
      <div class="family">General</div><div class="chips"><button type="button" class="chip" data-source="all" aria-pressed="${!picked.length}">All</button>${of("general").map(chip).join("")}</div>
      ${group("Downloaded libraries", of("libraries"))}${group("Your libraries", of("own"))}${group("Your plugins", of("plugins"))}
    </div>
    <p class="muted small" style="margin:12px 0 0">${picked.length ? `${picked.length} source${picked.length === 1 ? "" : "s"} picked · Clear all picks to go back to All.` : `All sources: ${sources.length} to pick from. <a href="#/settings">Add libraries or plugins in Settings</a>.`}</p>`;
}

// A modal question (Material 3 dialog): the title, the body (HTML) and the buttons, the last one the main action.
// Resolves with the chosen button's value, or null when dismissed (Esc).
function askDialog({ title, body, actions, danger = false }) {
  return new Promise((resolve) => {
    let dialog = document.getElementById("ask-dialog");
    if (!dialog) { dialog = document.createElement("dialog"); dialog.id = "ask-dialog"; dialog.setAttribute("aria-labelledby", "ask-dialog-title"); document.body.appendChild(dialog); }
    dialog.innerHTML = `<h1 id="ask-dialog-title" style="font-size:20px;margin-bottom:8px">${escapeHtml(title)}</h1><div>${body}</div>
      <div class="row" style="justify-content:flex-end;margin-top:22px;gap:8px">${actions.map((action, index) => `<button type="button" class="button ${index === actions.length - 1 ? (danger ? "danger" : "primary") : "text"}" data-answer="${index}">${escapeHtml(action.label)}</button>`).join("")}</div>`;
    const finish = (answer) => { dialog.close(); resolve(answer); };
    dialog.querySelectorAll("[data-answer]").forEach((button) => button.addEventListener("click", () => finish(actions[Number(button.dataset.answer)].value)));
    dialog.addEventListener("cancel", () => resolve(null), { once: true });
    dialog.showModal();
  });
}

// Library > ⋮ > Delete…: asks first (with how much room it frees), then deletes the track and all its files.
async function deleteTrack(track, redraw) {
  let size = "";
  try {
    const storage = await send("track_storage");
    const entry = storage.tracks.find((item) => item.id === track.id);
    if (entry) size = entry.folders.length ? ` (${bytesText(entry.bytes)} in ${escapeHtml(entry.folders.join(", "))})` : " (its files are no longer on this computer)";
  } catch (error) { /* ask anyway */ }
  const answer = await askDialog({
    title: `Delete "${track.title}"?`,
    body: `<p style="margin:0">This deletes the track, every version and render of it, and all its files from your computer${size}. It can't be undone.</p>`,
    actions: [{ label: "Cancel", value: false }, { label: "Delete", value: true }], danger: true,
  });
  if (!answer) return;
  try {
    const result = await send("delete_track", { track_id: track.id });
    state.tracks = state.tracks.filter((item) => item.id !== track.id);
    if (state.justFinished === track.id) state.justFinished = null;
    redraw();
    toast(`Deleted. ${bytesText(result.freed_bytes)} freed.`);
  } catch (error) { toast(error.message, true); }
}

// Settings > Save tracks to: a new folder can take the tracks already made along (moved, nothing left behind).
async function changeSaveFolder(view, folder) {
  const input = view.querySelector("#save_folder");
  const current = (state.settings || SETTINGS).save_folder || "";
  if (folder === current) return;
  let storage = { tracks: [], with_files: 0, bytes: 0, folder: current };
  try { storage = await send("track_storage"); } catch (error) { /* ask with what we know */ }
  let answer = "only";
  if (folder && storage.with_files) {
    answer = await askDialog({
      title: "Move your tracks too?",
      body: `<p style="margin:0">You have ${storage.with_files} track${storage.with_files === 1 ? "" : "s"} (${bytesText(storage.bytes)}) in <span class="selectable">${escapeHtml(storage.folder)}</span>.
        Tidewell can move them all to <span class="selectable">${escapeHtml(folder)}</span> and remove them from the old folder, or leave them where they are and save only new tracks there.</p>`,
      actions: [{ label: "Cancel", value: null }, { label: "New tracks only", value: "only" }, { label: `Move ${storage.with_files} track${storage.with_files === 1 ? "" : "s"}`, value: "move" }],
    });
  }
  if (!answer) { input.value = current; return; }
  if (answer === "only") {
    try { state.settings = await send("save_settings", { values: { save_folder: folder } }); SETTINGS = state.settings; toast("Saved. New tracks go to the new folder."); showTrackUsage(); }
    catch (error) { input.value = current; toast(error.message, true); }
    return;
  }
  const dialog = document.createElement("dialog");
  dialog.setAttribute("aria-labelledby", "move-title");
  dialog.innerHTML = `<h1 id="move-title" style="font-size:20px;margin-bottom:12px">Moving your tracks</h1>
    <div id="move-progress"><div class="bar"><span style="width:0%"></span></div><p class="muted small move-text" style="margin:8px 0 0">Starting…</p></div>
    <p class="muted small" style="margin:12px 0 0">Keep Tidewell open until this finishes.</p>`;
  dialog.addEventListener("cancel", (event) => event.preventDefault());  // a move can't be stopped halfway
  document.body.appendChild(dialog);
  dialog.showModal();
  try {
    const result = await send("move_tracks", { folder });
    state.settings = await send("get_settings"); SETTINGS = state.settings;
    input.value = state.settings.save_folder;
    showTrackUsage();
    toast(result.skipped.length ? `Moved ${result.moved} track${result.moved === 1 ? "" : "s"}. ${result.skipped.length} stayed where ${result.skipped.length === 1 ? "it was" : "they were"}: ${result.skipped.join("; ")}` : `Moved ${result.moved} track${result.moved === 1 ? "" : "s"} (${bytesText(result.bytes)}).`, Boolean(result.skipped.length));
  } catch (error) { input.value = current; toast(error.message, true); }
  finally { dialog.close(); dialog.remove(); }
}

// Generate on a Realistic track with picks that aren't real asks first (Go back / Generate anyway).
function confirmUnrealPicks(unreal) {
  return new Promise((resolve) => {
    let dialog = document.getElementById("unreal-picks");
    if (!dialog) { dialog = document.createElement("dialog"); dialog.id = "unreal-picks"; dialog.setAttribute("aria-labelledby", "unreal-picks-title"); document.body.appendChild(dialog); }
    const why = (instrument) => instrument.kind === "plugin" ? "your plugin, not marked as real" : instrument.source === "builtin" ? "built in, General MIDI" : "not a real recording";
    dialog.innerHTML = `
      <h1 id="unreal-picks-title" style="font-size:20px;margin-bottom:8px">Some picks aren't real instruments</h1>
      <p style="margin:0">This is a Realistic track, but ${unreal.length === 1 ? "this pick isn't a real recording" : "these picks aren't real recordings"}:</p>
      <ul>${unreal.map((instrument) => `<li>${escapeHtml(instrument.label)} (${why(instrument)})</li>`).join("")}</ul>
      <p style="margin:0">The producer will leave ${unreal.length === 1 ? "it" : "them"} out or use the closest real instrument instead.</p>
      <div class="row" style="justify-content:flex-end;margin-top:22px"><button type="button" class="button text" id="unreal-back">Go back</button><button type="button" class="button primary" id="unreal-go">Generate anyway</button></div>`;
    const finish = (answer) => { dialog.close(); resolve(answer); };
    dialog.querySelector("#unreal-back").addEventListener("click", () => finish(false));
    dialog.querySelector("#unreal-go").addEventListener("click", () => finish(true));
    dialog.addEventListener("cancel", () => resolve(false), { once: true });
    dialog.showModal();
  });
}

// Opens New track filled with a finished track's request, so Generate makes a similar one.
async function useAsTemplate(trackId) {
  try {
    const track = await send("get_track", { track_id: trackId });
    const request = track.request || {};
    const minutes = (track.length_seconds || 240) / 60;
    const tidy = (value) => Math.round(value * 100) / 100;
    state.form = {
      minimum: tidy(request.minimum_minutes ?? Math.max(1, Math.floor(minutes))),
      maximum: tidy(request.maximum_minutes ?? Math.ceil(minutes)),
      genres: request.genres?.length ? request.genres : (track.genre ? [track.genre] : []),
      vibe: [request.vibe ?? track.vibe ?? "", request.inspiration && !(request.vibe || "").includes(request.inspiration) ? `like ${request.inspiration}` : ""].filter(Boolean).join(", "),
      inspiration: request.inspiration ?? "",
      instruments: request.instruments ?? [],
      onlyTheseInstruments: Boolean(request.only_these_instruments),
      template: { id: track.id, title: track.title },
      license: request.license || "any",
      quality: request.quality || "standard",
      sources: request.sources || [],
      reference: request.reference?.file ? request.reference : null,
      formats: request.export?.formats || emptyForm().formats,
      sampleRate: request.export?.sample_rate || emptyForm().sampleRate,
      bitDepth: request.export?.bit_depth || emptyForm().bitDepth,
      genreSearch: "", exportOpen: false, genresOpen: false, instrumentsOpen: false,
    };
    state.suggestion = null;
    location.hash = "#/new";
    render();
  } catch (error) { toast(error.message, true); }
}

// ---------------- Producing ----------------
// A smooth sine band from `level` down to the bottom of the well, made of half-wave curves (same shape as the logo).
function wavePath(level, amplitude, wavelength, phase) {
  const half = wavelength / 2;
  let x = -wavelength * 2 - phase;
  let up = true;
  const commands = [`M${x},560`, `L${x},${level - amplitude}`];
  while (x < 512 + wavelength * 2) {
    const yFrom = up ? level - amplitude : level + amplitude;
    const yTo = up ? level + amplitude : level - amplitude;
    commands.push(`C${x + half / 2},${yFrom} ${x + half / 2},${yTo} ${x + half},${yTo}`);
    x += half;
    up = !up;
  }
  commands.push(`L${x},560Z`);
  return commands.join(" ");
}

// The Tidewell well, animated: the water rises with the track's progress and notes float up while Claude works.
// The screen is redrawn on every engine event, so each animation is offset by the clock to keep moving without jumps.
function wellArt(fraction, active, size = 64) {
  const now = Date.now();
  const offset = (seconds) => `animation-delay:-${((now % (seconds * 1000)) / 1000).toFixed(2)}s`;
  const lift = Math.round((1 - Math.min(1, Math.max(0, fraction))) * 150);
  const bands = [[302, 15, 150, "#5EC8B8", 0, 9], [346, 13, 132, "#3FA394", 40, 7], [390, 11, 118, "#276E64", 80, 5.5]];
  const waves = bands.map(([level, amplitude, wavelength, color, phase, seconds]) =>
    `<g class="tide" style="--shift:${-wavelength}px;animation-duration:${seconds}s;${offset(seconds)}"><path d="${wavePath(level + lift, amplitude, wavelength, phase)}" fill="${color}"/></g>`).join("");
  const notes = active ? [[200, 0, 18], [300, 1.4, -14], [380, 2.8, 10]].map(([x, delay, drift]) =>
    `<g transform="translate(${x} ${300 + lift})"><g class="note" style="--drift:${drift}px;animation-delay:-${(((now / 1000) + delay) % 4.2).toFixed(2)}s">`
    + `<path d="M0,0 a14,10.4 -20 1 0 0.2,0 Z" fill="#CFF3EC"/><path d="M12.6,-2 V-60 q2,14 20,22" fill="none" stroke="#CFF3EC" stroke-width="5" stroke-linecap="round"/></g></g>`).join("") : "";
  return `<svg class="well${active ? " active" : ""}" width="${size}" height="${size}" viewBox="0 0 512 512" aria-hidden="true">
    <defs><clipPath id="well-clip"><circle cx="256" cy="256" r="186"/></clipPath>
      <linearGradient id="well-sky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#16303B"/><stop offset="1" stop-color="#0D1A21"/></linearGradient>
      <mask id="well-moon"><rect x="270" y="126" width="96" height="96" fill="#fff"/><circle cx="339" cy="158" r="40" fill="#000"/></mask></defs>
    <circle cx="256" cy="256" r="186" fill="url(#well-sky)"/>
    <g clip-path="url(#well-clip)"><circle cx="318" cy="174" r="46" fill="#F4E7C2" mask="url(#well-moon)"/>${notes}${waves}</g>
    <circle cx="256" cy="256" r="201" fill="none" stroke="#5EC8B8" stroke-width="20"/>
  </svg>`;
}

function renderProducing(view) {
  const production = state.production;
  if (!production) {
    view.innerHTML = `<div class="page"><h1>Producing</h1><p class="empty card">Nothing is being produced. Start a <a href="#/new">new track</a>.</p></div>`;
    return;
  }
  const sections = [...production.sections.values()];
  const unique = sections.filter((section) => !section.repeat_of);
  const settled = unique.filter((section) => section.status === "accepted").length;
  const rendering = Boolean(production.renderStep) && !production.finished;
  const fraction = production.finished ? 1 : rendering ? 0.8 + 0.2 * production.renderFraction : unique.length ? 0.1 + 0.7 * (settled / unique.length) : 0.05;
  const active = !production.finished && !production.failed;

  // The steps a track goes through, so a long wait always shows where it is.
  const hasConcept = Boolean(production.concept);
  const phases = [
    ["Concept", hasConcept ? "done" : "current"],
    ["Structure", sections.length ? "done" : hasConcept ? "current" : ""],
    [`Sections ${settled} of ${unique.length || "?"}`, unique.length && settled === unique.length ? "done" : sections.length ? "current" : ""],
    [rendering && production.renderParts ? `Audio · part ${production.renderPart} of ${production.renderParts}` : "Audio", production.finished ? "done" : rendering ? "current" : ""],
    ["Ready", production.finished ? "done" : ""],
  ];
  // A failed track keeps the step it stopped at, marked as failed.
  const stoppedRendering = production.failed && production.renderStep;
  if (production.failed && production.failed !== "Stopped.") {
    const failedIndex = stoppedRendering ? 3 : phases.findIndex((phase) => phase[1] === "current");
    phases.forEach((phase, index) => { if (phase[1] === "current") phase[1] = ""; if (index === failedIndex) phase[1] = "failed"; });
  } else if (!active) phases.forEach((phase) => { if (phase[1] === "current") phase[1] = ""; });

  const current = production.current;
  const who = current ? (current.agent === "render" ? "Building the audio" : `${AGENT_NAMES[current.agent] || current.agent}${current.section ? " · " + current.section : ""}`) : "";
  const nowText = production.failed ? (production.failed === "Stopped." ? "You stopped this track." : production.stoppedAt || "The track stopped before it was finished.") : production.finished ? "The track is ready." : current ? current.text : "Starting the producer";
  const rows = sections.map((section) => `
    <div class="section-row">
      <span class="name">${escapeHtml(section.section)}</span>
      <span class="bars">${section.bars} bars</span>
      <span class="desc" title="${escapeHtml(section.repeat_of ? `Repeat of ${section.repeat_of}` : section.description)}">${escapeHtml(section.repeat_of ? `Repeat of ${section.repeat_of}` : section.description)}</span>
      ${statusLabel(section.status)}
      <span class="rounds" title="Critic → Fixer rounds">${section.repeat_of ? "Copied" : `Round ${section.rounds} of ${section.limit}`}</span>
    </div>`).join("") || `<p class="muted small">The producer is shaping the concept and structure…</p>`;
  // The activity list: newest first, plain text, times as "2 min ago".
  const log = [...production.log].reverse().map((entry) => `<li class="${entry.error ? "error" : ""}"><time datetime="${escapeHtml(entry.time || "")}" title="${escapeHtml(clock(entry.time))}">${escapeHtml(timeAgo(entry.time))}</time><span>${escapeHtml(entry.text)}</span></li>`).join("");
  const concept = production.concept;
  const typingNote = document.activeElement?.id === "note";
  view.innerHTML = `
  <div class="page">
    <div class="row" style="justify-content:space-between;align-items:flex-end">
      <div><p class="muted small" style="margin:0 0 6px">Producing · ${duration(production.length)}${production.version > 1 ? ` · version ${production.version}` : ""}</p>
      <h1>${escapeHtml(production.title || "New track")}</h1></div>
      <div class="row" style="align-items:center">
        <button type="button" class="button" id="stop" ${active ? "" : "disabled"}>Stop</button>
        ${production.finished ? `<a class="button primary" href="#/track/${production.trackId}">Open track</a>` : ""}
      </div>
    </div>
    ${production.failed === "Stopped." ? `<div class="name-banner" style="border-color:#5A4A2A">${ICONS.resume}<span style="flex:1"><strong style="color:var(--text)">You stopped this track.</strong> Resume picks up where it stopped: finished sections stay, and every agent remembers its earlier work.</span><button type="button" class="button primary" id="resume">${ICONS.resume} Resume</button></div>` : ""}
    ${production.failed && production.failed !== "Stopped." ? `<div class="error-panel" role="alert"><div class="row" style="justify-content:space-between;align-items:center;flex-wrap:nowrap"><span><strong>The track could not be finished.</strong> ${escapeHtml(production.failed)}</span>
      <button type="button" class="button primary" id="resume" style="flex:none">${ICONS.resume} Resume</button></div>
      <p class="small" style="margin:6px 0 0;color:#E9B4B4">Resume picks up where it stopped: finished sections stay, and every agent remembers its earlier work.</p>
      ${production.failureDetail ? `<details style="margin-top:8px"><summary style="cursor:pointer">Details for troubleshooting</summary><pre>${escapeHtml(production.failureDetail)}</pre></details>` : ""}</div>` : ""}
    <section class="card now" aria-label="What is happening now" aria-live="polite">
      ${wellArt(fraction, active, 104)}
      <div style="min-width:0">
        <div class="now-agent">${who ? `<strong>${escapeHtml(who)}</strong>` : ""}${current && active ? `<span>· working for <span id="elapsed">${duration((Date.now() - current.since) / 1000)}</span></span>` : ""}</div>
        <p class="now-text${active && current?.working ? " thinking" : ""}">${escapeHtml(nowText)}</p>
        <div class="progress" role="progressbar" aria-label="Track progress" aria-valuenow="${Math.round(fraction * 100)}" aria-valuemin="0" aria-valuemax="100" style="margin-top:14px"><div style="width:${Math.round(fraction * 100)}%"></div></div>
        <ol class="stepper" aria-label="Stages">${phases.map(([label, status]) => `<li class="step ${status}"${status === "current" ? ' aria-current="step"' : ""}><span class="circle" aria-hidden="true"></span>${escapeHtml(label)}</li>`).join("")}</ol>
        <div class="note-bar"><input id="note" type="text" value="${escapeHtml(production.noteDraft || "")}" placeholder="Note to the agents, e.g. keep the bass lower" ${active ? "" : "disabled"}><button type="button" class="button tonal" id="send-note" ${active ? "" : "disabled"}>Send note</button></div>
        <p class="hint" style="margin:6px 0 0">Your note goes along with the next agent's message.</p>
        ${soundsHtml(production)}
      </div>
    </section>
    <div class="columns">
      <section class="card column-main" aria-label="Sections"><h2 style="margin-bottom:4px">Sections</h2>
        <p class="muted small" style="margin:0 0 14px">Each new section goes Arranger → Critic → Fixer. Repeats are copied with the producer's variation notes.</p>
        <div class="stack">${rows}</div></section>
      <div class="column-side">
        <section class="card" aria-label="Producer state card"><h2 style="margin-bottom:4px">Producer's state card</h2>
          ${concept ? `<dl class="facts"><dt>Concept</dt><dd>${escapeHtml(concept.theme)}</dd><dt>Key · tempo</dt><dd>${escapeHtml(concept.key)} · ${escapeHtml(concept.tempo)} BPM</dd><dt>Lead</dt><dd>${escapeHtml(concept.lead)}</dd><dt>Arc</dt><dd>${escapeHtml(concept.arc)}</dd></dl>` : `<p class="muted small">Waiting for the concept…</p>`}
        </section>
      </div>
    </div>
    <section class="card"><details class="activity" id="activity"${state.activityOpen ? " open" : ""}><summary>Activity <span class="muted small" style="font-weight:400;margin-left:auto">${production.log.length} ${production.log.length === 1 ? "entry" : "entries"}</span></summary><ol class="activity-list">${log}</ol></details></section>
  </div>`;
  view.querySelector("#activity").addEventListener("toggle", (event) => { state.activityOpen = event.target.open; });
  view.querySelector("#resume")?.addEventListener("click", () => resumeTrack(production.trackId));
  view.querySelector("#stop").addEventListener("click", () => send("stop").catch((error) => toast(error.message, true)));
  const noteInput = view.querySelector("#note");
  noteInput.addEventListener("input", () => { production.noteDraft = noteInput.value; });
  if (typingNote) { noteInput.focus(); noteInput.setSelectionRange(noteInput.value.length, noteInput.value.length); }
  const sendNote = async () => {
    const input = view.querySelector("#note");
    if (!input.value.trim()) return;
    try { await send("note", { text: input.value.trim() }); production.log.push({ time: new Date().toISOString(), text: `You · note: ${input.value.trim()}` }); input.value = ""; production.noteDraft = ""; render(); }
    catch (error) { toast(error.message, true); }
  };
  view.querySelector("#send-note").addEventListener("click", sendNote);
  view.querySelector("#note").addEventListener("keydown", (event) => { if (event.key === "Enter") sendNote(); });
}

// The "working for" timer ticks on its own so the screen never looks frozen between engine events.
setInterval(() => {
  const element = document.getElementById("elapsed");
  const current = state.production?.current;
  if (element && current) element.textContent = duration((Date.now() - current.since) / 1000);
}, 1000);

// ---------------- Section needs you ----------------
// The sound each part plays. On a Realistic track, parts that had no downloaded library stay standard and say so.
function soundsHtml(production) {
  if (!production.sounds?.length) return "";
  const fallbacks = production.sounds.filter((sound) => sound.fallback);
  const chips = production.sounds.map((sound) => `<div class="sound${sound.fallback ? " fallback" : ""}" title="${sound.fallback ? "No realistic library downloaded for this sound, so it uses the standard one" : ""}"><span class="part">${escapeHtml(sound.part)}</span><span class="name">${escapeHtml(sound.display)} ${sound.realistic ? `<span class="label realistic">Real</span>` : sound.fallback ? `<span class="label">Standard</span>` : ""} ${sound.tag !== "free" ? licenseLabel(sound.tag) : ""}</span></div>`).join("");
  const note = production.quality === "realistic"
    ? (fallbacks.length ? `${fallbacks.length} of ${production.sounds.length} parts use a General MIDI sound (a track made before 0.6.0): ${escapeHtml(fallbacks.map((sound) => sound.display).join(", "))}. Render again on a Realistic track to use real instruments where Tidewell has them.` : "Realistic: every part plays a real instrument.")
    : "Standard sound: real instruments where picked, the General MIDI set for the rest.";
  return `<div style="margin-top:14px"><p class="muted small" style="margin:0">${note}</p><div class="sounds-table">${chips}</div></div>`;
}

// The track's tier and, per sound, the licence it rests on (the same records as the rights sheet next to the files).
function rightsHtml(files) {
  if (!files.license_tag) return "";
  const records = Array.isArray(files.rights) ? files.rights : [];
  // One entry per source and licence, listing the parts that use it (the rights sheet file keeps one line per part).
  const groups = new Map();
  for (const record of records) {
    const key = [record.source, record.license, record.clause, record.tier].join("|");
    if (!groups.has(key)) groups.set(key, { ...record, parts: [] });
    groups.get(key).parts.push(`${record.part} (${record.display})`);
  }
  const rows = [...groups.values()].map((group) => `<li>${escapeHtml(group.source)} ${licenseLabel(group.tier, false)}
    <br><span class="muted small">Used by ${escapeHtml(group.parts.join(", "))} · ${escapeHtml(group.license)}${group.clause ? ` · “${escapeHtml(group.clause)}”` : ""}</span></li>`).join("");
  return `<h2 style="margin:16px 0 6px">Rights ${licenseLabel(files.license_tag, false)}</h2>
    <p class="muted small" style="margin:0 0 8px">${escapeHtml(LICENSE_TAG_HINTS[files.license_tag] || "")} The tier is the strictest of the sounds below.</p>
    ${rows ? `<ul class="rights-list">${rows}</ul>` : ""}`;
}

function openNeedsYou() {
  const dialog = document.getElementById("needs-you");
  const need = state.needsYou;
  const options = [
    ["accept", "Accept it as it is", `Keep ${need.section} with these points open.`, "Accept and continue"],
    ["guide", "Give guidance", "Tell the producer what you want; the same Fixer session applies it and the Critic reviews again.", "Send guidance"],
    ["regenerate", `Regenerate ${need.section}`, "Start this section over from a fresh arrangement.", "Regenerate section"],
  ];
  const draw = () => {
    const current = options.find((option) => option[0] === need.choice);
    dialog.innerHTML = `
      <p class="small" style="margin:0 0 8px;color:var(--warn-text);font-weight:600">Round limit reached · ${need.rounds} Critic → Fixer rounds</p>
      <h1 id="needs-you-title" style="font-size:26px;margin-bottom:8px">${escapeHtml(need.section)} needs your call</h1>
      <p class="muted" style="margin:0 0 20px;font-size:14px">In "${escapeHtml(need.title)}", the Critic still has open points on ${escapeHtml(need.section)}.</p>
      <h2>What the Critic still hears</h2>
      <ol class="stack" style="list-style:none;padding:0;margin:0 0 24px">${need.issues.map((issue, index) => `<li class="issue"><strong>${index + 1}.</strong> ${escapeHtml(issue.problem)} <span class="muted">(${escapeHtml(issue.part)}, bars ${escapeHtml(issue.bars)})</span></li>`).join("")}</ol>
      <fieldset style="border:0;padding:0;margin:0 0 20px"><legend style="font-size:15px;font-weight:600;margin-bottom:10px">What should the producer do?</legend>
        <div class="stack">${options.map(([id, title, detail]) => `<button type="button" class="option" data-choice="${id}" aria-pressed="${need.choice === id}"><span class="title">${escapeHtml(title)}</span><span class="detail">${escapeHtml(detail)}</span></button>`).join("")}</div></fieldset>
      ${need.choice === "guide" ? `<label for="guidance" class="small muted" style="display:block;margin-bottom:6px">Your guidance for ${escapeHtml(need.section)}</label><textarea id="guidance" rows="3" style="margin-bottom:20px">${escapeHtml(need.guidance || "")}</textarea>` : ""}
      <div class="row" style="justify-content:flex-end"><button type="button" class="button text" id="later">Decide later</button><button type="button" class="button primary" id="confirm">${escapeHtml(current[3])}</button></div>`;
    dialog.querySelectorAll("[data-choice]").forEach((button) => button.addEventListener("click", () => { need.guidance = dialog.querySelector("#guidance")?.value || need.guidance; need.choice = button.dataset.choice; draw(); }));
    dialog.querySelector("#later").addEventListener("click", () => dialog.close());
    dialog.querySelector("#confirm").addEventListener("click", async () => {
      const guidance = dialog.querySelector("#guidance")?.value.trim() || "";
      if (need.choice === "guide" && !guidance) return toast("Write your guidance first.", true);
      try { await send("decide", { choice: need.choice, guidance }); dialog.close(); state.needsYou = null; }
      catch (error) { toast(error.message, true); }
    });
  };
  draw();
  if (!dialog.open) dialog.showModal();
}

// ---------------- Finished track ----------------
async function renderTrack(view, route) {
  view.innerHTML = `<div class="page"><p class="muted">Loading…</p></div>`;
  let track;
  try { track = await send("get_track", { track_id: Number(route.id) }); }
  catch (error) { view.innerHTML = `<div class="page"><p class="card empty">${escapeHtml(error.message)}</p></div>`; return; }
  const version = track.versions.find((item) => item.number === track.current_version) || track.versions[0];
  const files = version?.files || {};
  const totalBars = track.sections.reduce((sum, section) => sum + section.bars, 0) || 1;
  const timeline = sectionTimeline(track);
  sectionTimeline.last = timeline;
  const chips = timeline.map((section, index) => `<button type="button" class="section-chip" data-section-index="${index}" aria-pressed="false" data-scope="${escapeHtml(section.repeat_of || section.name)}" style="--section-color:${section.color}" title="${escapeHtml(section.name)} · bars ${section.firstBar}–${section.lastBar} · ${duration(section.start)}–${duration(section.end)}"><span class="dot" aria-hidden="true"></span><span class="now-playing" aria-hidden="true"></span>${escapeHtml(section.name)}</button>`).join("");
  const concept = track.concept || {};
  const fresh = state.justFinished === track.id;
  const mainFile = files.wav || files.flac || files.mp3;
  const currentVersion = track.versions.find((item) => item.number === track.current_version) || {};
  const renderCount = (currentVersion.renders || []).length;
  const versionText = `Version ${track.current_version}${renderCount > 1 ? ` · render ${currentVersion.current_render || 1}` : ""}`;
  const titleBlock = (editing) => editing
    ? `<div class="title-edit"><input id="title-input" type="text" value="${escapeHtml(track.title)}" aria-label="Track name"><button type="button" class="button primary" id="title-save">Save name</button><button type="button" class="button" id="title-cancel">Cancel</button></div>`
    : `<div class="title-edit"><h1 id="title-text" style="margin:0" title="Click to rename">${escapeHtml(track.title)}</h1><button type="button" class="icon-button round" id="rename" title="Rename" aria-label="Rename ${escapeHtml(track.title)}">${ICONS.pencil}</button></div>`;
  view.innerHTML = `
  <div class="page">
    <div>
      <div class="track-head"><a href="#/library" class="icon-button round back" title="Back to Library" aria-label="Back to Library">${ICONS.back}</a><div id="title-block">${titleBlock(false)}</div></div>
      <div class="row" style="justify-content:space-between;align-items:center;margin-top:12px">
        <div class="facts-line">
          <span>${escapeHtml(track.genre || "")}</span><span class="sep">·</span><span>${duration(track.length_seconds)}</span><span class="sep">·</span>
          <span>${escapeHtml(track.key || "")} · ${escapeHtml(concept.meter || "4/4")} · ${Number(track.tempo || 0).toFixed(1)} BPM</span>
          <button type="button" class="version-button" id="versions" aria-haspopup="menu" aria-expanded="false" title="Versions and renders">${escapeHtml(versionText)}</button>
          ${licenseLabel(files.license_tag)}
          ${statusLabel(track.status)}
        </div>
        <div class="header-actions">
          ${mainFile ? `<button type="button" class="button primary" data-reveal="${escapeHtml(mainFile)}">${ICONS.folder} Open files</button>` : ""}
          ${mainFile ? `<button type="button" class="button" id="files-menu" aria-haspopup="menu" aria-expanded="false">${ICONS.files} Files</button>` : ""}
          ${track.status === "finished" ? `<button type="button" class="button tonal" id="render-again" title="Plays and mixes this version again from its notes, with Tidewell's current sounds and fixes. The notes stay the same; the earlier render is kept.">${ICONS.resume} Render again</button>` : ""}
          <button type="button" class="icon-button round" id="track-more" aria-haspopup="menu" aria-expanded="false" title="More" aria-label="More actions">${ICONS.more}</button>
        </div>
      </div>
    </div>
    ${track.resumable && !(state.production && state.production.trackId === track.id && !state.production.finished && !state.production.failed) ? `<div class="name-banner" style="border-color:#5A4A2A">${ICONS.resume}<span style="flex:1">This track stopped before it was finished${track.status === "failed" ? " (something went wrong)" : ""}. Resume picks up where it left off: finished sections stay, and every agent remembers its earlier work.</span><button type="button" class="button primary" id="resume">${ICONS.resume} Resume</button></div>` : ""}
    ${fresh ? `<div class="name-banner">${ICONS.sparkle}<span style="flex:1">Claude named this track <strong style="color:var(--text)">${escapeHtml(track.title)}</strong>. Listen first, then keep the name or give it your own. You can also rename it any time from the Library.</span><button type="button" class="button text" id="rename-banner">${ICONS.pencil} Rename</button><button type="button" class="button tonal" id="keep-name">Keep name</button></div>` : ""}
    <section class="card" aria-label="Player">
      ${files.wav ? playerHtml(track, files) : `<p class="muted">No audio for this version yet.</p>`}
      <div class="section-chips" role="group" aria-label="Sections: pick one to revise it">${chips}</div>
      <p class="muted small" style="margin:8px 0 0">${track.sections.length} sections · ${totalBars} bars · click a section to play it, click it again to clear it</p>
    </section>
    <div class="columns">
      <section class="card column-main" aria-label="Notes for the producer" id="listener-card">${listenerHtml(track, timeline)}</section>
      <div class="column-side">
        <section class="card"><h2>Concept</h2><p style="margin:0;font-size:14px;line-height:1.6;color:var(--text-soft)">${escapeHtml(concept.theme || "")} ${escapeHtml(concept.arc || "")}</p>
          ${files.sounds?.length ? `<h2 style="margin:16px 0 0">Sounds</h2>${soundsHtml({ sounds: files.sounds, quality: track.request?.quality || (files.sounds.some((sound) => sound.fallback) ? "realistic" : "standard") })}` : ""}
          ${rightsHtml(files)}</section>
      </div>
    </div>
  </div>`;
  if (files.wav) wirePlayer(view, timeline);
  wireSectionChips(view);

  const startRename = () => {
    view.querySelector("#title-block").innerHTML = titleBlock(true);
    const input = view.querySelector("#title-input");
    input.focus(); input.select();
    const save = async () => {
      const title = input.value.trim();
      if (!title) return toast("The name can't be empty.", true);
      try { await send("rename_track", { track_id: track.id, title }); state.justFinished = null; toast("Renamed."); renderTrack(view, route); }
      catch (error) { toast(error.message, true); }
    };
    view.querySelector("#title-save").addEventListener("click", save);
    input.addEventListener("keydown", (event) => { if (event.key === "Enter") save(); if (event.key === "Escape") renderTrack(view, route); });
    view.querySelector("#title-cancel").addEventListener("click", () => renderTrack(view, route));
  };
  view.querySelector("#rename").addEventListener("click", startRename);
  view.querySelector("#title-text").addEventListener("click", startRename);
  view.querySelector("#rename-banner")?.addEventListener("click", startRename);
  view.querySelector("#keep-name")?.addEventListener("click", () => { state.justFinished = null; view.querySelector(".name-banner").remove(); });
  view.querySelector("#resume")?.addEventListener("click", () => resumeTrack(track.id));
  // Render again starts on one click: nothing is lost, the earlier render stays (Versions menu).
  view.querySelector("#render-again")?.addEventListener("click", async () => {
    try { await send("render_again", { track_id: track.id }); }
    catch (error) { toast(error.message, true); render(); }
  });
  view.querySelectorAll("[data-reveal]").forEach((button) => button.addEventListener("click", () => reveal(button.dataset.reveal)));
  view.querySelector("#files-menu")?.addEventListener("click", (event) => {
    const entries = [["WAV", files.wav], ["FLAC", files.flac], ["MP3 320", files.mp3], ["MIDI", files.midi], ["Stems", files.stems?.[0]], ["Rights sheet", files.rights_file], ["Credits", files.credits]].filter(([, path]) => path);
    openMenu(event.currentTarget, entries.map(([label, path]) => ({ label: `Show ${label}`, detail: label === "Stems" ? `${files.stems.length} files` : "", run: () => reveal(path) })));
  });
  view.querySelector("#track-more").addEventListener("click", (event) => openMenu(event.currentTarget, [
    { label: "Use as template", icon: ICONS.copy, run: () => useAsTemplate(track.id) },
    { label: "Rename", icon: ICONS.pencil, run: startRename },
  ]));
  // Versions and their renders, newest first: each can be restored or shown in its folder.
  view.querySelector("#versions").addEventListener("click", (event) => {
    const rows = track.versions.flatMap((item) => {
      const renders = item.renders?.length ? item.renders : [{ render: 1, files: item.files, created_at: item.created_at }];
      return renders.map((entry) => {
        const current = item.number === track.current_version && (entry.render === (item.current_render || 1));
        const name = `Version ${item.number}${renders.length > 1 ? ` · render ${entry.render}` : ""}`;
        const what = entry.render > 1 ? `Played again ${localDateTime(entry.created_at)}` : escapeHtml(item.change_note || "");
        const path = entry.files?.wav || entry.files?.flac || entry.files?.mp3;
        return `<div class="version-item${current ? " current" : ""}"><span class="what"><strong>${escapeHtml(name)}</strong><small>${what}</small></span>
          ${path ? `<button type="button" class="button text small-button" data-version-reveal="${escapeHtml(path)}">Show files</button>` : "<span></span>"}
          ${current ? `<span class="muted small" style="padding:0 10px">Current</span>` : `<button type="button" class="button small-button" data-version-restore="${item.number}" data-render="${entry.render}">Restore</button>`}</div>`;
      });
    });
    const menu = openMenu(event.currentTarget, [{ heading: "Versions and renders" }, { html: rows.join("") }], "versions-menu");
    menu.querySelectorAll("[data-version-reveal]").forEach((button) => button.addEventListener("click", () => { closeMenus(); reveal(button.dataset.versionReveal); }));
    menu.querySelectorAll("[data-version-restore]").forEach((button) => button.addEventListener("click", async () => {
      closeMenus();
      try { await send("restore_version", { track_id: track.id, number: Number(button.dataset.versionRestore), render: Number(button.dataset.render) }); render(); toast("Restored."); }
      catch (error) { toast(error.message, true); }
    }));
  });
  wireListener(view, track, timeline);
}

// Tidewell's own player: a round play button, the track's waveform as the seek bar, time and volume.
// One colour per section, in order; the waveform and the section chips share them.
const SECTION_COLORS = ["#5EC8B8", "#6AA8F0", "#A08CF0", "#E88AC0", "#F09A7A", "#E8C26A", "#A8D872", "#5CC8E8", "#C6A0F0", "#F07890", "#7FD8B0", "#D8A86A"];

// Where each section starts and ends, in seconds. The engine sends start and end; older tracks fall back to their bar share.
function sectionTimeline(track) {
  const totalBars = track.sections.reduce((sum, section) => sum + section.bars, 0) || 1;
  let barsBefore = 0;
  return track.sections.map((section, index) => {
    const start = section.start_seconds ?? (barsBefore / totalBars) * track.length_seconds;
    const firstBar = barsBefore + 1;
    barsBefore += section.bars;
    const end = section.end_seconds ?? (barsBefore / totalBars) * track.length_seconds;
    return { ...section, start, end, firstBar, lastBar: barsBefore, color: SECTION_COLORS[index % SECTION_COLORS.length] };
  });
}

function playerHtml(track, files) {
  const peaks = files.peaks?.length ? files.peaks : [];
  const width = 1000, height = 64, count = peaks.length || 1;
  const step = width / count;
  const timeline = sectionTimeline(track);
  const total = track.length_seconds || 1;
  const sectionOf = (index) => {
    const time = ((index + 0.5) / count) * total;
    const found = timeline.findIndex((section) => time < section.end);
    return found === -1 ? timeline.length - 1 : found;
  };
  const groups = timeline.map(() => []);
  peaks.forEach((peak, index) => {
    const barHeight = Math.max(2, peak * height);
    groups[Math.max(0, sectionOf(index))]?.push(`<rect x="${(index * step).toFixed(2)}" y="${((height - barHeight) / 2).toFixed(2)}" width="${Math.max(1, step * 0.62).toFixed(2)}" height="${barHeight.toFixed(2)}" rx="1"/>`);
  });
  const bars = timeline.length
    ? timeline.map((section, index) => `<g data-section-index="${index}" fill="${section.color}">${groups[index].join("")}</g>`).join("")
    : "";
  return `<div class="player">
    <button type="button" class="play" id="play" aria-label="Play">${ICONS.play}</button>
    <div style="min-width:0">
      <div class="wave" id="wave" role="slider" aria-label="Position" aria-valuemin="0" aria-valuemax="${Math.round(track.length_seconds)}" aria-valuenow="0" tabindex="0">
        <svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" aria-hidden="true">
          <defs><clipPath id="played"><rect id="played-rect" x="0" y="0" width="0" height="${height}"/></clipPath></defs>
          <g class="bar-dim">${bars || `<rect x="0" y="${height / 2 - 1}" width="${width}" height="2"/>`}</g>
          <g class="bar-lit" clip-path="url(#played)">${bars || `<rect x="0" y="${height / 2 - 1}" width="${width}" height="2"/>`}</g>
        </svg>
      </div>
      <div class="times"><span id="time-now">0:00</span><span>${duration(track.length_seconds)}</span></div>
    </div>
    <label class="volume">${ICONS.volume}<input type="range" id="volume" min="0" max="1" step="0.01" value="0.9" aria-label="Volume"></label>
    <audio id="audio" preload="metadata" src="${escapeHtml(fileUrl(files.wav))}"></audio>
  </div>`;
}

// Section chips: hovering a chip lights its stretch of the waveform; clicking a chip picks its section. The waveform
// itself never picks or highlights a section: clicking it only moves the playhead.
function wireSectionChips(view) {
  const highlight = (index) => {
    view.querySelectorAll("[data-section-index]").forEach((element) => element.classList.toggle("hover", index !== null && element.dataset.sectionIndex === String(index)));
    view.querySelector(".player")?.classList.toggle("focusing", index !== null);
  };
  view.querySelectorAll(".section-chip").forEach((chip) => {
    chip.addEventListener("mouseenter", () => highlight(chip.dataset.sectionIndex));
    chip.addEventListener("mouseleave", () => highlight(null));
    chip.addEventListener("click", () => pickSection(view, chip.getAttribute("aria-pressed") === "true" ? null : chip.dataset.sectionIndex));
  });
}

// Picks a section (index) or clears the pick (null): the chip and its stretch of the waveform light up and the
// section plays from its start. Clicking the picked chip again clears it.
function pickSection(view, index, playFromStart = true) {
  const chip = index === null ? null : view.querySelector(`.section-chip[data-section-index="${index}"]`);
  view.querySelectorAll(".section-chip").forEach((element) => element.setAttribute("aria-pressed", String(element === chip)));
  view.querySelectorAll(".wave g[data-section-index]").forEach((group) => group.classList.toggle("chosen", Boolean(chip) && group.dataset.sectionIndex === String(index)));
  view.querySelector(".player")?.classList.toggle("picking", Boolean(chip));
  if (!chip || !playFromStart) return;
  const audio = view.querySelector("#audio");
  const section = sectionTimeline.last?.[Number(index)];
  if (audio && section) { audio.currentTime = section.start; audio.play().catch(() => { /* the listener can press play */ }); }
}

function wirePlayer(view, timeline = []) {
  const audio = view.querySelector("#audio");
  const play = view.querySelector("#play");
  const wave = view.querySelector("#wave");
  const playedRect = view.querySelector("#played-rect");
  audio.volume = 0.9;
  const paint = () => {
    const total = audio.duration || Number(wave.getAttribute("aria-valuemax")) || 1;
    const share = Math.min(1, audio.currentTime / total);
    playedRect.setAttribute("width", String(share * 1000));
    view.querySelector("#time-now").textContent = duration(audio.currentTime);
    wave.setAttribute("aria-valuenow", String(Math.round(audio.currentTime)));
    const playing = timeline.findIndex((section) => audio.currentTime < section.end);
    view.querySelectorAll(".section-chip").forEach((chip) => chip.classList.toggle("playing", audio.currentTime > 0 && chip.dataset.sectionIndex === String(playing)));
  };
  play.addEventListener("click", () => (audio.paused ? audio.play() : audio.pause()));
  audio.addEventListener("play", () => { play.innerHTML = ICONS.pause; play.setAttribute("aria-label", "Pause"); });
  audio.addEventListener("pause", () => { play.innerHTML = ICONS.play; play.setAttribute("aria-label", "Play"); });
  audio.addEventListener("timeupdate", paint);
  const seek = (clientX) => {
    const box = wave.getBoundingClientRect();
    const share = Math.min(1, Math.max(0, (clientX - box.left) / box.width));
    audio.currentTime = share * (audio.duration || Number(wave.getAttribute("aria-valuemax")));
    paint();
  };
  // A click anywhere on the waveform only moves the playhead there (sections are picked with their chips).
  wave.addEventListener("click", (event) => seek(event.clientX));
  wave.addEventListener("keydown", (event) => {
    if (event.key === "ArrowRight") { audio.currentTime += 5; paint(); }
    if (event.key === "ArrowLeft") { audio.currentTime -= 5; paint(); }
    if (event.key === " ") { event.preventDefault(); play.click(); }
  });
  view.querySelector("#volume").addEventListener("input", (event) => { audio.volume = Number(event.target.value); });
}

// ---------------- Library ----------------
async function renderLibrary(view) {
  try { state.tracks = await send("list_tracks"); } catch (error) { toast(error.message, true); }
  const draw = () => {
    // Only the genres your tracks use, with how many tracks each has.
    const counts = new Map();
    state.tracks.forEach((track) => { if (track.genre) counts.set(track.genre, (counts.get(track.genre) || 0) + 1); });
    if (state.library.genre !== "All" && !counts.has(state.library.genre)) state.library.genre = "All";
    const filters = [["All", state.tracks.length], ...[...counts.entries()].sort((a, b) => a[0].localeCompare(b[0]))];
    const search = state.library.search.toLowerCase();
    const rows = state.tracks.filter((track) => (state.library.genre === "All" || track.genre === state.library.genre)
      && (!search || `${track.title} ${track.digest || ""}`.toLowerCase().includes(search)));
    const titleCell = (track) => state.library.renaming === track.id
      ? `<div class="row" style="align-items:center;gap:8px"><input type="text" id="rename-input" value="${escapeHtml(track.title)}" aria-label="New name" style="flex:1 1 100%;height:38px"><button type="button" class="button primary" id="rename-save" style="height:38px">Save</button><button type="button" class="button" id="rename-cancel" style="height:38px">Cancel</button></div>`
      : `<a href="#/track/${track.id}">${escapeHtml(track.title)}</a><div class="muted" style="font-size:12px;margin-top:2px">${escapeHtml(track.digest || "")}</div>`;
    view.innerHTML = `
    <div class="page">
      <div class="row" style="justify-content:space-between;align-items:flex-end">
        <div><h1>Library</h1><p class="lead">${rows.length} ${rows.length === 1 ? "track" : "tracks"}${state.library.genre === "All" ? "" : " · " + escapeHtml(state.library.genre)}</p></div>
        <a href="#/new" class="button primary">New track</a>
      </div>
      <div class="row" style="align-items:center">
        <input id="search" type="search" aria-label="Search tracks" placeholder="Search by title or concept" value="${escapeHtml(state.library.search)}" style="flex:1 1 260px;max-width:360px">
        ${counts.size > 1 ? `<div class="chips" role="group" aria-label="Filter by genre">${filters.map(([genre, count]) => `<button type="button" class="chip" data-filter="${escapeHtml(genre)}" aria-pressed="${state.library.genre === genre}">${escapeHtml(genre)} <span class="muted" style="font-weight:400">${count}</span></button>`).join("")}</div>` : ""}
      </div>
      <div class="table-box"><table class="library-table">
        <thead><tr><th scope="col">Title</th><th scope="col">Genre</th><th scope="col">Length</th><th scope="col">Key · tempo</th><th scope="col">Version</th><th scope="col">Status</th><th scope="col">License</th><th scope="col">Made</th><th scope="col"><span class="visually-hidden">Actions</span></th></tr></thead>
        <tbody>${rows.map((track) => `<tr data-open-track="${track.id}">
          <td class="title-cell">${titleCell(track)}</td>
          <td class="nowrap">${escapeHtml(track.genre || "")}</td><td class="nowrap">${duration(track.length_seconds)}</td>
          <td class="nowrap">${escapeHtml(track.key || "")}${track.tempo ? " · " + Number(track.tempo).toFixed(0) : ""}</td>
          <td>${track.current_version}</td><td>${statusLabel(track.status)}</td><td>${track.license_tag ? licenseLabel(track.license_tag) : ""}</td>
          <td class="muted nowrap">${escapeHtml(localDateTime(track.created_at))}</td>
          <td><div class="row-actions"><button type="button" class="icon-button round" data-track-menu="${track.id}" title="More" aria-label="More actions for ${escapeHtml(track.title)}" aria-haspopup="menu" aria-expanded="false">${ICONS.more}</button></div></td></tr>`).join("") || `<tr><td colspan="9" class="empty">No tracks yet.</td></tr>`}
        </tbody></table></div>
    </div>`;
    view.querySelector("#search").addEventListener("input", (event) => { state.library.search = event.target.value; draw(); const input = view.querySelector("#search"); input.focus(); input.setSelectionRange(input.value.length, input.value.length); });
    view.querySelectorAll("[data-filter]").forEach((chip) => chip.addEventListener("click", () => { state.library.genre = chip.dataset.filter; draw(); }));
    // The whole row opens the track; its actions are in the row's ⋮ menu.
    view.querySelectorAll("[data-open-track]").forEach((row) => row.addEventListener("click", (event) => {
      if (event.target.closest("button, input, a") || state.library.renaming === Number(row.dataset.openTrack)) return;
      location.hash = `#/track/${row.dataset.openTrack}`;
    }));
    view.querySelectorAll("[data-track-menu]").forEach((button) => button.addEventListener("click", () => {
      const track = state.tracks.find((item) => item.id === Number(button.dataset.trackMenu));
      const producingThis = state.production && state.production.trackId === track.id && !state.production.finished && !state.production.failed;
      openMenu(button, [
        ...(track.resumable && !producingThis ? [{ label: "Resume", icon: ICONS.resume, run: () => resumeTrack(track.id) }] : []),
        { label: "Rename", icon: ICONS.pencil, run: () => { state.library.renaming = track.id; draw(); } },
        { label: "Use as template", icon: ICONS.copy, run: () => useAsTemplate(track.id) },
        ...(producingThis ? [] : ["divider", { label: "Delete…", icon: ICONS.trash, run: () => deleteTrack(track, draw) }]),
      ]);
    }));
    const input = view.querySelector("#rename-input");
    if (input) {
      input.focus(); input.select();
      const save = async () => {
        const title = input.value.trim();
        if (!title) return toast("The name can't be empty.", true);
        try {
          await send("rename_track", { track_id: state.library.renaming, title });
          const track = state.tracks.find((item) => item.id === state.library.renaming);
          if (track) track.title = title;
          if (state.justFinished === state.library.renaming) state.justFinished = null;
          state.library.renaming = null; draw(); toast("Renamed.");
        } catch (error) { toast(error.message, true); }
      };
      view.querySelector("#rename-save").addEventListener("click", save);
      input.addEventListener("keydown", (event) => { if (event.key === "Enter") save(); if (event.key === "Escape") { state.library.renaming = null; draw(); } });
      view.querySelector("#rename-cancel").addEventListener("click", () => { state.library.renaming = null; draw(); });
    }
  };
  draw();
}

// ---------------- Settings ----------------
const SETTINGS_TABS = [["claude", "Claude"], ["agents", "Agents"], ["producer", "Producer"], ["notifications", "Notifications"], ["sound", "Sound and export"], ["libraries", "Sound libraries"]];

async function renderSettings(view) {
  try { state.settings = await send("get_settings"); } catch (error) { view.innerHTML = `<div class="page"><p class="card empty">${escapeHtml(error.message)}</p></div>`; return; }
  const settings = state.settings;
  const tab = state.settingsTab || "claude";
  const select = (id, value, options, label = "") => `<select id="${id}"${label ? ` aria-label="${escapeHtml(label)}"` : ""}>${options.map(([key, text]) => `<option value="${escapeHtml(key)}" ${String(value) === String(key) ? "selected" : ""}>${escapeHtml(text)}</option>`).join("")}</select>`;
  const models = [["opus", "Opus"], ["sonnet", "Sonnet"], ["haiku", "Haiku"]];
  const modelValues = AGENTS.map((agent) => settings.models[agent]);
  const sameModel = modelValues.every((value) => value === modelValues[0]);
  const panel = (id, html) => `<div role="tabpanel" id="panel-${id}" aria-labelledby="tab-${id}" ${tab === id ? "" : "hidden"} class="stack" style="gap:20px">${html}</div>`;
  view.innerHTML = `
  <div class="page narrow">
    <h1>Settings</h1>
    <div class="tabs" role="tablist" aria-label="Settings">${SETTINGS_TABS.map(([id, label]) => `<button type="button" role="tab" id="tab-${id}" aria-selected="${tab === id}" aria-controls="panel-${id}" data-tab="${id}">${escapeHtml(label)}</button>`).join("")}</div>
    <p class="muted small" style="margin:-8px 0 0">Changes save as you make them.</p>
    ${panel("claude", `<section class="card"><h2>Claude</h2>
      <div class="setting-line"><span><strong>Claude Code CLI</strong><br><span class="muted small" id="claude-detail">Checking…</span></span><button type="button" class="button" id="check">Check again</button></div>
      <label class="field" style="margin-top:14px">Path to the claude command (leave empty to find it on PATH)<input type="text" id="claude_command" value="${escapeHtml(settings.claude_command)}" placeholder="e.g. ${escapeHtml(EXAMPLE_PATHS.claude)}"></label>
    </section>`)}
    ${panel("agents", `<section class="card"><h2 style="margin-bottom:4px">Agents</h2><p class="muted small" style="margin:0 0 14px">The model the agents run on.</p>
      <label class="field">Model for all agents${select("model-all", sameModel ? modelValues[0] : "", [...(sameModel ? [] : [["", "Different per agent"]]), ...models])}</label>
      <button type="button" class="button text" id="per-agent" style="margin:10px 0 0 -12px">${state.perAgentOpen || !sameModel ? "Hide the per-agent choice" : "Choose per agent"}</button>
      <div class="grid-two" id="per-agent-grid" style="margin-top:12px" ${state.perAgentOpen || !sameModel ? "" : "hidden"}>${AGENTS.map((agent) => `<label class="field">${agent[0].toUpperCase() + agent.slice(1)}${select(`model-${agent}`, settings.models[agent], models)}</label>`).join("")}</div>
    </section>`)}
    ${panel("producer", `<section class="card"><h2>Producer behaviour</h2><div class="stack" style="gap:18px">
      <label class="setting-line"><span>Critic → Fixer rounds per section<br><span class="muted small">After this many, the producer stops and asks you.</span></span><input type="number" id="critic_fixer_rounds" min="1" value="${settings.critic_fixer_rounds}" style="width:120px"></label>
      <label class="setting-line"><span>Mixer rounds per render<br><span class="muted small">After every render the Mixer listens to the measured mix and adjusts it, up to this many times. 0 turns it off.</span></span><input type="number" id="mixer_rounds" min="0" value="${settings.mixer_rounds ?? 3}" style="width:120px"></label>
      <label class="setting-line"><span>Realism check rounds<br><span class="muted small">After the parts are played, Tidewell listens for notes that make no sound and pads that don't sit steady, and the Fixer corrects them, up to this many times. 0 turns it off.</span></span><input type="number" id="realism_rounds" min="0" value="${settings.realism_rounds ?? 1}" style="width:120px"></label>
      <div class="setting-line"><span>Past tracks the producer reads<br><span class="muted small">One line each, so new tracks come out different.</span></span><span style="width:220px">${select("past_tracks_read", settings.past_tracks_read, [["all", "All tracks"], ["same_genre", "Same genre only"], ["none", "None"]], "Past tracks the producer reads")}</span></div>
    </div></section>`)}
    ${panel("notifications", `<section class="card"><h2>Notifications</h2>
      <label class="setting-line"><span>Notify me when a track is ready<br><span class="muted small">A system notification, shown when Tidewell isn't the window in front.</span></span><input type="checkbox" role="switch" class="switch" id="notify_when_ready" ${settings.notify_when_ready === false ? "" : "checked"}></label>
    </section>`)}
    ${panel("sound", `<section class="card"><h2>Sound and export</h2><div class="grid-two">
      <div class="field">Files for new tracks<div class="chips" id="export_formats">${["wav", "flac", "mp3"].map((format) => `<button type="button" class="chip" data-export-format="${format}" aria-pressed="${(settings.export_formats || []).includes(format)}">${format.toUpperCase()}${format === "mp3" ? " 320" : ""}</button>`).join("")}</div><span class="help">${EXPORT_HELP.formats}</span></div>
      <label class="field">Sample rate${select("sample_rate", settings.sample_rate, [["48000", "48 kHz (recommended)"], ["44100", "44.1 kHz"]])}<span class="help" id="sample_rate-help">${EXPORT_HELP.sampleRate[settings.sample_rate] || ""}</span></label>
      <label class="field">Bit depth (WAV and FLAC)${select("bit_depth", settings.bit_depth, [["24", "24-bit (recommended)"], ["16", "16-bit"]])}<span class="help" id="bit_depth-help">${EXPORT_HELP.bitDepth[settings.bit_depth] || ""}</span></label>
      <label class="field">Loudness${select("loudness_lufs", settings.loudness_lufs, [["-14", "YouTube (−14 LUFS)"], ["-18", "Quiet background (−18 LUFS)"]])}</label>
      <label class="field" style="grid-column:1 / -1">Save tracks to (leave empty for Tidewell/Tracks in your home folder)<div class="folder-row"><input type="text" id="save_folder" value="${escapeHtml(settings.save_folder)}" placeholder="e.g. ${escapeHtml(EXAMPLE_PATHS.tracks)}"><button type="button" class="button" data-browse="save_folder">Browse…</button></div></label>
      <label class="setting-line" style="grid-column:1 / -1"><span>Save stems<br><span class="muted small">One lossless file per part next to each track, for mixing it again in another app. They take most of a track's space (about 400 MB for a 4-minute track with 6 parts). Applies to tracks made from now on; tracks already made keep their stems.</span></span><input type="checkbox" role="switch" class="switch" id="save_stems" ${settings.save_stems ? "checked" : ""}></label>
      <p class="muted small" id="tracks-usage" style="grid-column:1 / -1;margin:-4px 0 0"></p>
    </div></section>
`)}
    ${panel("libraries", `<section class="card" id="plugins-card"><h2 style="margin-bottom:4px">Your plugins</h2><p class="muted small" style="margin:0">Loading…</p></section>
      <section class="card" id="libraries-card"><h2 style="margin-bottom:4px">Downloadable libraries</h2><p class="muted small" style="margin:0">Loading…</p></section>
      <section class="card" id="own-libraries-card"></section>
      <section class="card" id="builtin-card"></section>`)}
  </div>`;
  view.querySelectorAll("[data-tab]").forEach((button) => button.addEventListener("click", () => { state.settingsTab = button.dataset.tab; renderSettings(view); }));
  const collect = () => ({
    claude_command: view.querySelector("#claude_command").value.trim(),
    models: Object.fromEntries(AGENTS.map((agent) => [agent, view.querySelector(`#model-${agent}`).value])),
    critic_fixer_rounds: Math.round(Number(view.querySelector("#critic_fixer_rounds").value)),
    mixer_rounds: Math.round(Number(view.querySelector("#mixer_rounds").value)),
    realism_rounds: Math.round(Number(view.querySelector("#realism_rounds").value)),
    past_tracks_read: view.querySelector("#past_tracks_read").value,
    export_formats: [...view.querySelectorAll("[data-export-format][aria-pressed=true]")].map((chip) => chip.dataset.exportFormat),
    sample_rate: Number(view.querySelector("#sample_rate").value),
    bit_depth: Number(view.querySelector("#bit_depth").value),
    loudness_lufs: Number(view.querySelector("#loudness_lufs").value),
    save_stems: view.querySelector("#save_stems").checked,
    save_folder: (state.settings || SETTINGS).save_folder || "",  // changed only through changeSaveFolder (it can move the tracks)
    notify_when_ready: view.querySelector("#notify_when_ready").checked,
  });
  // Every change saves at once (typed text when you leave the field or press Enter); the snackbar says so.
  let saved = JSON.stringify(collect());
  const saveNow = async () => {
    const values = collect();
    if (JSON.stringify(values) === saved) return;
    if (!(values.critic_fixer_rounds >= 1)) return toast("Rounds must be 1 or more.", true);
    if (!(values.mixer_rounds >= 0)) return toast("Mixer rounds must be 0 or more.", true);
    if (!(values.realism_rounds >= 0)) return toast("Realism check rounds must be 0 or more.", true);
    if (!values.export_formats.length) return toast("Pick at least one file type.", true);
    try {
      const before = JSON.parse(saved);
      state.settings = await send("save_settings", { values }); SETTINGS = state.settings; saved = JSON.stringify(values);
      toast("Saved.");
      if (before.claude_command !== values.claude_command) refreshStatus();
    } catch (error) { toast(error.message, true); }
  };
  view.querySelector("#sample_rate").addEventListener("change", (event) => { view.querySelector("#sample_rate-help").textContent = EXPORT_HELP.sampleRate[event.target.value]; });
  view.querySelector("#bit_depth").addEventListener("change", (event) => { view.querySelector("#bit_depth-help").textContent = EXPORT_HELP.bitDepth[event.target.value]; });
  view.querySelectorAll("#export_formats [data-export-format]").forEach((chip) => chip.addEventListener("click", () => {
    chip.setAttribute("aria-pressed", String(chip.getAttribute("aria-pressed") !== "true"));
    if (!view.querySelector("#export_formats [aria-pressed=true]")) { chip.setAttribute("aria-pressed", "true"); return toast("Keep at least one file type.", true); }
    saveNow();
  }));
  view.querySelector("#save_folder").addEventListener("change", (event) => changeSaveFolder(view, event.target.value.trim()));
  view.querySelectorAll("[role=tabpanel]:not(#panel-libraries) select, [role=tabpanel]:not(#panel-libraries) input").forEach((element) => {
    if (element.id === "model-all" || element.id === "save_folder") return;
    element.addEventListener("change", saveNow);
    if (element.type === "text" || element.type === "number") element.addEventListener("keydown", (event) => { if (event.key === "Enter") element.blur(); });
  });
  view.querySelector("#model-all").addEventListener("change", (event) => {
    if (!event.target.value) return;
    AGENTS.forEach((agent) => { const element = view.querySelector(`#model-${agent}`); element.value = event.target.value; element.dispatchEvent(new Event("change")); });
  });
  view.querySelector("#per-agent").addEventListener("click", () => { state.perAgentOpen = view.querySelector("#per-agent-grid").hidden; renderSettings(view); });
  const refreshStatus = async () => {
    try { const status = await send("status"); view.querySelector("#claude-detail").textContent = status.claude_available ? `Found: ${status.claude_detail}. Signed-in subscription is used; no API key needed.` : status.claude_detail; setConnection(status.claude_available, status.claude_available ? `Your subscription · ${status.models.producer}` : status.claude_detail); }
    catch (error) { view.querySelector("#claude-detail").textContent = error.message; }
  };
  refreshStatus();
  view.querySelector("#check").addEventListener("click", refreshStatus);
  // Browse… picks a folder and saves it at once.
  view.querySelectorAll("[role=tabpanel]:not(#panel-libraries) [data-browse]").forEach((button) => button.addEventListener("click", async () => {
    const input = view.querySelector(`#${button.dataset.browse}`);
    const folder = await pickFolder(input.value.trim());
    if (!folder) return;
    input.value = folder;
    if (button.dataset.browse === "save_folder") return changeSaveFolder(view, folder);
    saveNow();
  }));
  refreshLibraries();
  refreshPlugins();
  showTrackUsage();
}

// Settings > Sound and export: how many tracks are saved, how much room they take and where.
async function showTrackUsage() {
  const line = document.getElementById("tracks-usage");
  if (!line) return;
  try {
    const storage = await send("track_storage");
    line.innerHTML = storage.with_files ? `${storage.with_files === 1 ? "Your 1 track takes" : `Your ${storage.with_files} tracks take`} ${bytesText(storage.bytes)} in <span class="selectable">${escapeHtml(storage.folder)}</span>. Pick another folder to move them there.` : `Tracks are saved in <span class="selectable">${escapeHtml(storage.folder)}</span>.`;
  } catch (error) { line.textContent = ""; }
}

// ---------------- Settings > Sound libraries ----------------
// Optional realistic instruments, downloaded one by one into a folder the listener picks (never a default, never
// inside Tidewell's folder), plus the listener's own SFZ folders with the license tag they choose.
async function refreshLibraries() {
  try { state.libraries = await send("library_overview"); } catch (error) { state.libraries = { error: error.message }; }
  try { INSTRUMENTS = await send("list_instruments", { license: "any" }); } catch (error) { /* keep the last list */ }
  drawLibraries();
}

function bytesText(bytes) {
  if (!bytes) return "";
  return bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1e6))} MB`;
}

function drawLibraries() {
  const card = document.getElementById("libraries-card");
  if (!card || !state.libraries) return;
  const overview = state.libraries;
  if (overview.error) { card.innerHTML = `<h2>Sound libraries</h2><p class="notice error">${escapeHtml(overview.error)}</p>`; return; }
  const check = overview.folder_check;
  const ready = Boolean(overview.folder && check?.ok);
  const builtIn = overview.libraries.filter((library) => !library.own);
  const own = overview.libraries.filter((library) => library.own);
  const totalInstalled = overview.libraries.reduce((sum, library) => sum + library.instruments.filter((instrument) => instrument.installed && !library.own).length, 0);
  state.selectedInstruments = state.selectedInstruments || new Set();
  state.openLibraries = state.openLibraries || new Set();
  const selected = state.selectedInstruments;
  const selecting = Boolean(state.librarySelecting);
  const missing = builtIn.flatMap((library) => library.instruments.filter((instrument) => !instrument.installed));
  // Search, family, tier and download-status filters (kept while the card redraws).
  const filter = state.libraryFilter = state.libraryFilter || { search: "", family: "", tier: "", status: "" };
  const families = [...new Set(builtIn.flatMap((library) => library.instruments.map((instrument) => instrument.family)))].sort();
  const words = filter.search.trim().toLowerCase();
  const shownLibraries = builtIn.filter((library) => {
    const installedCount = library.instruments.filter((instrument) => instrument.installed).length;
    if (filter.tier && library.tag !== filter.tier) return false;
    if (filter.status === "downloaded" && !installedCount) return false;
    if (filter.status === "missing" && installedCount === library.instruments.length) return false;
    if (filter.family && !library.instruments.some((instrument) => instrument.family === filter.family)) return false;
    return !words || `${library.name} ${library.by} ${library.instruments.map((instrument) => `${instrument.name} ${instrument.family}`).join(" ")}`.toLowerCase().includes(words);
  });
  const tiersPresent = Object.keys(TAG_LABELS).filter((tag) => builtIn.some((library) => library.tag === tag));
  const filterChip = (kind, value, label) => `<button type="button" class="chip" data-library-filter="${kind}" data-value="${value}" aria-pressed="${filter[kind] === value}">${label}</button>`;
  const filters = `<div class="library-filters">
      <div class="row" style="gap:10px"><input type="search" id="library-search" placeholder="Search ${builtIn.length} libraries, e.g. cello, drums, piano" value="${escapeHtml(filter.search)}" style="flex:1">
        <select id="library-family" aria-label="Instrument family"><option value="">All instrument families</option>${families.map((name) => `<option value="${escapeHtml(name)}" ${filter.family === name ? "selected" : ""}>${escapeHtml(name)}</option>`).join("")}</select></div>
      <div class="row" style="gap:16px;margin-top:10px;flex-wrap:wrap"><div class="chips">${filterChip("tier", "", "All tiers")}${tiersPresent.map((tag) => filterChip("tier", tag, TAG_LABELS[tag])).join("")}</div>
        <div class="chips">${filterChip("status", "", "All")}${filterChip("status", "downloaded", "Downloaded")}${filterChip("status", "missing", "Not downloaded")}</div></div>
    </div>`;
  const selectedBytes = selectionBytes(missing.filter((instrument) => selected.has(instrument.id)));
  const queue = state.downloadQueue;
  // While downloading: progress and Cancel all. In Select mode: Select all / none and Download selected.
  const bar = queue ? (() => {
    const done = queue.done + (state.downloads[queue.current]?.done || 0);
    return `<div class="selection-bar"><span><strong>Downloading ${queue.index} of ${queue.ids.length}</strong> · <span id="queue-amount">${bytesText(done)} of ${bytesText(queue.bytes)}</span></span><button type="button" class="button small-button" id="cancel-all" ${queue.cancelled ? "disabled" : ""}>${queue.cancelled ? "Cancelling…" : "Cancel all"}</button><div class="download-bar"><div id="queue-bar" style="width:${queue.bytes ? Math.round(done / queue.bytes * 100) : 0}%"></div></div></div>`;
  })() : selecting ? `<div class="selection-bar"><span><button type="button" class="link-button" id="select-all">Select all</button> · <button type="button" class="link-button" id="select-none">Select none</button></span>
      <span class="muted small">${selected.size ? `${selected.size} selected · ${bytesText(selectedBytes)}` : "Nothing selected"}</span>
      <button type="button" class="button primary small-button" id="download-selected" ${selected.size ? "" : "disabled"}>Download ${selected.size || ""} selected</button>
      <button type="button" class="button text small-button" id="select-done">Done</button></div>` : "";
  const instrumentRow = (instrument) => {
    const progress = state.downloads[instrument.id];
    const action = instrument.installed
      ? `<span class="status done">Downloaded</span><button type="button" class="button text small-button" data-remove-instrument="${instrument.id}">Remove</button>`
      : progress
        ? `<span class="muted small progress-text">${progress.total ? `${bytesText(progress.done)} of ${bytesText(progress.total)}` : escapeHtml(progress.file)}</span><button type="button" class="button small-button" data-cancel-instrument="${instrument.id}">Cancel</button>`
        : `<span class="size">${bytesText(instrument.bytes)}</span><button type="button" class="button small-button" data-download-instrument="${instrument.id}" ${ready && !queue ? "" : "disabled"}>Download</button>`;
    const pick = !selecting ? "" : instrument.installed ? `<span class="pick-placeholder" title="Downloaded">✓</span>` : `<input type="checkbox" class="pick" data-pick-instrument="${instrument.id}" ${selected.has(instrument.id) ? "checked" : ""} ${!progress && !queue ? "" : "disabled"} aria-label="Select ${escapeHtml(instrument.name)}">`;
    return `<div class="library-instrument" data-row="${instrument.id}">${pick}<span>${escapeHtml(instrument.name)}${instrument.replaces.length ? `<br><span class="muted small">Realistic stand-in for ${escapeHtml(instrument.replaces.map((id) => (INSTRUMENTS.find((item) => item.id === id) || {}).label || id).join(", "))}</span>` : ""}</span>${action}
      ${progress ? `<div class="download-bar"><div style="width:${progress.total ? Math.round(progress.done / progress.total * 100) : 2}%"></div></div>` : ""}</div>`;
  };
  // One card per library: name, license, one line about it, its size, and one Download or Remove button.
  const libraryCard = (library) => {
    const have = library.instruments.filter((instrument) => instrument.installed);
    const lacking = library.instruments.filter((instrument) => !instrument.installed);
    const busy = lacking.some((instrument) => state.downloads[instrument.id]);
    // Instruments of one library share recordings, so the engine counts the library's files once.
    const total = library.bytes ?? library.instruments.reduce((sum, instrument) => sum + instrument.bytes, 0);
    const lackingBytes = library.missing_bytes ?? lacking.reduce((sum, instrument) => sum + instrument.bytes, 0);
    const one = library.instruments.length === 1;
    const button = lacking.length
      ? `<button type="button" class="button ${have.length ? "" : "tonal "}small-button" data-download-library="${library.id}" ${ready && !queue && !busy ? "" : "disabled"}>${one ? "Download" : have.length ? `Download the other ${lacking.length}` : `Download all ${library.instruments.length}`} · ${bytesText(lackingBytes)}</button>`
      : `<button type="button" class="button text small-button" data-remove-library="${library.id}">Remove</button>`;
    const count = lacking.filter((instrument) => selected.has(instrument.id)).length;
    const pickLibrary = !selecting ? "" : lacking.length
      ? `<input type="checkbox" class="pick" data-pick-library="${library.id}" ${count && count === lacking.length ? "checked" : ""} data-partial="${count > 0 && count < lacking.length}" ${queue ? "disabled" : ""} aria-label="Select every instrument of ${escapeHtml(library.name)} that isn't downloaded">`
      : `<span class="pick-placeholder" title="All downloaded">✓</span>`;
    return `<div class="library-card" data-library="${library.id}">
      <div class="library-top">${pickLibrary}<span class="title">${escapeHtml(library.name)} ${licenseLabel(library.tag, false)}${!lacking.length ? ` ${statusLabel("downloaded")}` : have.length ? ` <span class="status done">${have.length} of ${library.instruments.length} downloaded</span>` : ""}</span>${button}</div>
      <div class="library-meta">${escapeHtml(library.by)} · ${escapeHtml(library.license)} · ${library.instruments.length} instrument${one ? "" : "s"} · ${bytesText(total)} · <span class="selectable">${escapeHtml(library.source.replace("https://", ""))}</span></div>
      ${library.credit ? `<div class="library-meta">Music made with it needs this credit (Tidewell writes it into a credits file next to your track): ${escapeHtml(library.credit)}</div>` : ""}
      <details ${busy || state.openLibraries.has(library.id) ? "open" : ""} data-library-details="${library.id}"><summary>${one ? "Show the instrument" : `Show the ${library.instruments.length} instruments`}</summary><div>${library.instruments.map(instrumentRow).join("")}</div></details>
    </div>`;
  };
  card.innerHTML = `
    <h2 style="margin-bottom:4px">Downloadable libraries</h2>
    <p class="muted small" style="margin:0 0 14px">Optional real instruments, played by the free sfizz player (fetched with your first one). Tidewell's built-in sounds always work without them. Download only what you need; each can be removed again.</p>
    <label class="field">Folder for libraries (pick one outside Tidewell's folder, ideally not on your system drive)
      <div class="folder-row"><input type="text" id="library-folder" value="${escapeHtml(overview.folder)}" placeholder="e.g. ${escapeHtml(EXAMPLE_PATHS.libraries)}"><button type="button" class="button" data-browse="library-folder">Browse…</button><button type="button" class="button text" id="use-folder">Use this folder</button></div></label>
    ${check && !check.ok ? `<p class="notice error">${escapeHtml(check.problem)}</p>` : ""}
    ${check?.warning ? `<p class="notice warn">${escapeHtml(check.warning)}</p>` : ""}
    <div class="row" style="align-items:center;justify-content:space-between;margin-top:10px">
      ${ready ? `<p class="muted small" style="margin:0">${totalInstalled} instrument${totalInstalled === 1 ? "" : "s"} downloaded · ${bytesText(check.free_bytes)} free on that drive · sfizz ${overview.sfizz ? "ready" : "comes with your first download"}</p>` : `<p class="muted small" style="margin:0">Pick a folder to start downloading.</p>`}
      ${ready && !queue && !selecting && missing.length ? `<button type="button" class="button text small-button" id="select-mode">Select several</button>` : ""}
    </div>
    ${ready ? bar : ""}
    ${filters}
    <div class="stack${selecting ? " selecting" : ""}" style="margin-top:12px;gap:10px">${shownLibraries.map(libraryCard).join("") || `<p class="muted small" style="margin:0">No library matches these filters.</p>`}</div>`;
  const ownCard = document.getElementById("own-libraries-card");
  if (ownCard) {
    ownCard.innerHTML = `<div class="row" style="justify-content:space-between;align-items:center;margin:0 0 4px"><h2 style="margin:0">Your own libraries</h2><button type="button" class="button tonal small-button" id="add-own-open">Add library</button></div>
    <p class="muted small" style="margin:0 0 12px">A folder of SFZ instruments you have. You choose its tier; you are responsible for what its license allows.</p>
    <div class="stack" style="gap:10px">${own.map((library) => `<div class="library-card"><div class="library-top"><span class="title">${escapeHtml(library.name)} ${licenseLabel(library.tag, false)}</span><button type="button" class="button text small-button" data-remove-own="${escapeHtml(library.id)}">Forget</button></div><div class="library-meta">${escapeHtml(library.source)} · ${library.instruments.length} instrument${library.instruments.length === 1 ? "" : "s"}</div></div>`).join("") || `<p class="muted small" style="margin:0">None added.</p>`}</div>`;
    ownCard.querySelectorAll("[data-remove-own]").forEach((button) => button.addEventListener("click", async () => {
      try { state.libraries = await send("remove_own_library", { library: button.dataset.removeOwn }); refreshLibraries(); }
      catch (error) { toast(error.message, true); }
    }));
    ownCard.querySelector("#add-own-open").addEventListener("click", openAddLibrary);
  }
  drawBuiltIn();
  card.querySelector("#library-search").addEventListener("input", (event) => {
    filter.search = event.target.value;
    const caret = event.target.selectionStart;
    drawLibraries();
    const search = document.getElementById("library-search");
    search.focus();
    search.setSelectionRange(caret, caret);
  });
  card.querySelector("#library-family").addEventListener("change", (event) => { filter.family = event.target.value; drawLibraries(); });
  card.querySelectorAll("[data-library-filter]").forEach((chip) => chip.addEventListener("click", () => { filter[chip.dataset.libraryFilter] = chip.dataset.value; drawLibraries(); }));
  card.querySelectorAll("details[data-library-details]").forEach((details) => details.addEventListener("toggle", () => {
    if (details.open) state.openLibraries.add(details.dataset.libraryDetails); else state.openLibraries.delete(details.dataset.libraryDetails);
  }));
  card.querySelectorAll("[data-partial=true]").forEach((box) => { box.indeterminate = true; });
  card.querySelectorAll("[data-pick-library]").forEach((box) => box.addEventListener("change", () => {
    const library = builtIn.find((item) => item.id === box.dataset.pickLibrary);
    library.instruments.filter((instrument) => !instrument.installed).forEach((instrument) => box.checked ? selected.add(instrument.id) : selected.delete(instrument.id));
    drawLibraries();
  }));
  card.querySelectorAll("[data-pick-instrument]").forEach((box) => box.addEventListener("change", () => {
    if (box.checked) selected.add(box.dataset.pickInstrument); else selected.delete(box.dataset.pickInstrument);
    drawLibraries();
  }));
  card.querySelector("#select-mode")?.addEventListener("click", () => { state.librarySelecting = true; drawLibraries(); });
  card.querySelector("#select-done")?.addEventListener("click", () => { state.librarySelecting = false; selected.clear(); drawLibraries(); });
  card.querySelector("#select-all")?.addEventListener("click", () => { missing.forEach((instrument) => selected.add(instrument.id)); drawLibraries(); });
  card.querySelector("#select-none")?.addEventListener("click", () => { selected.clear(); drawLibraries(); });
  const useFolder = async (folder) => {
    try {
      const check = await send("check_library_folder", { folder });
      if (!check.ok) { state.libraries.folder_check = check; state.libraries.folder = folder; drawLibraries(); return; }
      state.settings = await send("save_settings", { values: { library_folder: folder } });
      SETTINGS = state.settings;
      toast("Saved.");
      refreshLibraries();
    } catch (error) { toast(error.message, true); }
  };
  card.querySelector("#use-folder").addEventListener("click", () => useFolder(card.querySelector("#library-folder").value.trim()));
  card.querySelector("#library-folder").addEventListener("keydown", (event) => { if (event.key === "Enter") useFolder(event.target.value.trim()); });
  card.querySelector("[data-browse=library-folder]").addEventListener("click", async () => {
    const folder = await pickFolder(card.querySelector("#library-folder").value.trim());
    if (folder) { card.querySelector("#library-folder").value = folder; useFolder(folder); }
  });
  card.querySelector("#download-selected")?.addEventListener("click", () => downloadSelected(missing.filter((instrument) => selected.has(instrument.id))));
  card.querySelectorAll("[data-download-library]").forEach((button) => button.addEventListener("click", () => {
    const library = builtIn.find((item) => item.id === button.dataset.downloadLibrary);
    state.openLibraries.add(library.id);
    downloadSelected(library.instruments.filter((instrument) => !instrument.installed));
  }));
  card.querySelectorAll("[data-remove-library]").forEach((button) => button.addEventListener("click", async () => {
    const library = builtIn.find((item) => item.id === button.dataset.removeLibrary);
    try { for (const instrument of library.instruments.filter((item) => item.installed)) await send("remove_library_instrument", { instrument: instrument.id }); toast(`${library.name} removed.`); }
    catch (error) { toast(error.message, true); }
    refreshLibraries();
  }));
  card.querySelector("#cancel-all")?.addEventListener("click", () => {
    if (!state.downloadQueue) return;
    state.downloadQueue.cancelled = true;
    drawLibraries();
    send("cancel_library_download", { instrument: state.downloadQueue.current }).catch((error) => toast(error.message, true));
  });
  card.querySelectorAll("[data-download-instrument]").forEach((button) => button.addEventListener("click", async () => {
    const instrument = button.dataset.downloadInstrument;
    state.downloads[instrument] = { done: 0, total: 0, file: "Starting…" };
    drawLibraries();
    try { await send("download_library_instrument", { instrument }); }
    catch (error) { delete state.downloads[instrument]; toast(error.message, true); drawLibraries(); }
  }));
  card.querySelectorAll("[data-cancel-instrument]").forEach((button) => button.addEventListener("click", () => send("cancel_library_download", { instrument: button.dataset.cancelInstrument }).catch((error) => toast(error.message, true))));
  card.querySelectorAll("[data-remove-instrument]").forEach((button) => button.addEventListener("click", async () => {
    try { state.libraries = await send("remove_library_instrument", { instrument: button.dataset.removeInstrument }); refreshLibraries(); }
    catch (error) { toast(error.message, true); }
  }));
}

// Settings > Sound libraries > Your plugins: instruments the listener owns (VST3, and AU on a Mac). Tidewell never ships or
// installs them; it scans the standard plugin folders and any the listener adds. Per plugin: its tier, whether it's a
// real instrument (only then can Realistic tracks use it), a description for the agents, and optional preset files
// (.vstpreset), each one a separate sound.
async function refreshPlugins(rescan = false) {
  try { state.plugins = await send("plugin_overview", { rescan }); } catch (error) { state.plugins = { error: error.message }; }
  drawPlugins();
}

async function pickPresetFile() {
  if (!tauri) return "";
  try {
    const chosen = await tauri.core.invoke("plugin:dialog|open", { options: { directory: false, multiple: false, title: "Choose a preset file",
      filters: [{ name: "VST3 preset", extensions: ["vstpreset"] }] } });
    return typeof chosen === "string" ? chosen : (chosen?.path || "");
  } catch (error) { toast(String(error), true); return ""; }
}

function drawPlugins() {
  const card = document.getElementById("plugins-card");
  if (!card || !state.plugins) return;
  const overview = state.plugins;
  if (overview.error) { card.innerHTML = `<h2>Your plugins</h2><p class="notice error">${escapeHtml(overview.error)}</p>`; return; }
  const fileName = (path) => path.split(/[\\/]/).pop();
  const folderChips = [
    ...overview.standard_folders.map((folder) => `<span class="chip">${escapeHtml(folder)} <span class="muted small">(standard)</span></span>`),
    ...overview.folders.map((folder) => `<span class="chip">${escapeHtml(folder)}<button type="button" class="remove" data-remove-plugin-folder="${escapeHtml(folder)}" aria-label="Stop scanning ${escapeHtml(folder)}">×</button></span>`),
  ].join("");
  const presetLine = (plugin, preset, index) => `<div class="preset-row">
      <span><strong>${escapeHtml(preset.name)}</strong> <span class="muted small">${escapeHtml(fileName(preset.path))}</span>${preset.found ? "" : ` <span class="status bad">File not found</span>`}</span>
      <input type="text" value="${escapeHtml(preset.description || "")}" placeholder="What it sounds like, e.g. strummed steel-string guitar" data-preset-description="${escapeHtml(plugin.id)}" data-index="${index}" aria-label="Description of ${escapeHtml(preset.name)}">
      <button type="button" class="link-button" data-change-preset="${escapeHtml(plugin.id)}" data-index="${index}">Change</button>
      <button type="button" class="link-button" data-remove-preset="${escapeHtml(plugin.id)}" data-index="${index}">Remove</button></div>`;
  const pluginCard = (plugin) => `<div class="library-card" data-plugin="${escapeHtml(plugin.id)}">
      <div class="library-top"><span class="title">${escapeHtml(plugin.name)} ${licenseLabel(plugin.tag, false)} ${plugin.unusable ? `<span class="status bad">Can't load</span>` : statusLabel("found")}</span>
        ${plugin.unusable ? "" : `<span class="row" style="gap:12px;align-items:center"><label class="row" style="gap:8px;align-items:center">Real instrument<input type="checkbox" role="switch" class="switch" data-plugin-real="${escapeHtml(plugin.id)}" ${plugin.real ? "checked" : ""}></label>
        <select data-plugin-tag="${escapeHtml(plugin.id)}" aria-label="Tier of ${escapeHtml(plugin.name)}">${Object.entries(TAG_LABELS).map(([key, label]) => `<option value="${key}" ${plugin.tag === key ? "selected" : ""}>${label}</option>`).join("")}</select></span>`}</div>
      <div class="library-meta selectable">${escapeHtml(plugin.path)}</div>
      ${plugin.unusable ? `<div class="library-meta">${escapeHtml(plugin.unusable)}</div>` : `
      <input type="text" class="plugin-description" value="${escapeHtml(plugin.description)}" placeholder="What it is, for the agents, e.g. orchestral strings library" data-plugin-description="${escapeHtml(plugin.id)}" aria-label="Description of ${escapeHtml(plugin.name)}">
      <div class="library-meta">${plugin.presets.length ? `Presets: each one is a separate sound.` : "No preset: plays the plugin's default sound."} <button type="button" class="link-button" data-add-preset="${escapeHtml(plugin.id)}">${plugin.presets.length ? "Add another preset" : "Add a preset"}</button></div>
      ${plugin.presets.map((preset, index) => presetLine(plugin, preset, index)).join("")}`}
    </div>`;
  card.innerHTML = `<h2 style="margin-bottom:4px">Your plugins</h2>
    <p class="muted small" style="margin:0 0 14px">Instruments you own (VST3, and AU on Mac). Tidewell never ships or shares them: you install each one yourself, and every track made with one is tagged with its tier.</p>
    <div class="field">Plugin folders<div class="chips">${folderChips}</div></div>
    <div class="row" style="gap:10px;margin:10px 0 14px"><button type="button" class="button small-button" id="add-plugin-folder">Add folder…</button><button type="button" class="button text small-button" id="rescan-plugins">Scan again</button></div>
    <div class="stack" style="gap:10px">${overview.plugins.map(pluginCard).join("") || `<p class="muted small" style="margin:0">No plugins found in these folders.</p>`}</div>`;
  const plugin = (id) => overview.plugins.find((item) => item.id === id);
  const save = async (id, values, message = "Saved.") => {
    try { state.plugins = await send("save_plugin", { plugin: id, values }); toast(message); }
    catch (error) { toast(error.message, true); }
    try { INSTRUMENTS = await send("list_instruments", { license: "any" }); } catch (error) { /* keep the last list */ }
    drawPlugins();
  };
  const presetsOf = (id) => plugin(id).presets.map(({ name, path, description, range }) => ({ name, path, description, range }));
  card.querySelector("#rescan-plugins").addEventListener("click", () => refreshPlugins(true));
  card.querySelector("#add-plugin-folder").addEventListener("click", async () => {
    const folder = await pickFolder("");
    if (!folder) return;
    try { state.plugins = await send("set_plugin_folders", { folders: [...overview.folders, folder] }); toast("Folder added."); } catch (error) { toast(error.message, true); }
    try { INSTRUMENTS = await send("list_instruments", { license: "any" }); } catch (error) { /* keep the last list */ }
    drawPlugins();
  });
  card.querySelectorAll("[data-remove-plugin-folder]").forEach((button) => button.addEventListener("click", async () => {
    try { state.plugins = await send("set_plugin_folders", { folders: overview.folders.filter((folder) => folder !== button.dataset.removePluginFolder) }); } catch (error) { toast(error.message, true); }
    drawPlugins();
  }));
  card.querySelectorAll("[data-plugin-real]").forEach((box) => box.addEventListener("change", () => save(box.dataset.pluginReal, { real: box.checked })));
  card.querySelectorAll("[data-plugin-tag]").forEach((element) => element.addEventListener("change", () => save(element.dataset.pluginTag, { tag: element.value })));
  card.querySelectorAll("[data-plugin-description]").forEach((input) => {
    input.addEventListener("change", () => save(input.dataset.pluginDescription, { description: input.value }));
    input.addEventListener("keydown", (event) => { if (event.key === "Enter") input.blur(); });
  });
  card.querySelectorAll("[data-preset-description]").forEach((input) => {
    input.addEventListener("change", () => {
      const presets = presetsOf(input.dataset.presetDescription);
      presets[Number(input.dataset.index)].description = input.value;
      save(input.dataset.presetDescription, { presets });
    });
    input.addEventListener("keydown", (event) => { if (event.key === "Enter") input.blur(); });
  });
  card.querySelectorAll("[data-add-preset]").forEach((button) => button.addEventListener("click", async () => {
    const path = await pickPresetFile();
    if (path) save(button.dataset.addPreset, { presets: [...presetsOf(button.dataset.addPreset), { path }] }, "Preset added.");
  }));
  card.querySelectorAll("[data-change-preset]").forEach((button) => button.addEventListener("click", async () => {
    const path = await pickPresetFile();
    if (!path) return;
    const presets = presetsOf(button.dataset.changePreset);
    presets[Number(button.dataset.index)] = { ...presets[Number(button.dataset.index)], path, name: "" };
    save(button.dataset.changePreset, { presets });
  }));
  card.querySelectorAll("[data-remove-preset]").forEach((button) => button.addEventListener("click", () => {
    const presets = presetsOf(button.dataset.removePreset);
    presets.splice(Number(button.dataset.index), 1);
    save(button.dataset.removePreset, { presets }, "Preset removed.");
  }));
}

// Settings > Sound libraries > Built in: what Tidewell ships, always there without downloading anything.
function drawBuiltIn() {
  const card = document.getElementById("builtin-card");
  if (!card) return;
  const builtIn = INSTRUMENTS.filter((instrument) => instrument.source === "builtin");
  const count = (test) => builtIn.filter(test).length;
  const rooms = state.libraries?.rooms || 0;
  const row = (name, detail, tag, real) => `<div class="setting-line"><span>${escapeHtml(name)} ${licenseLabel(tag, false)}${real ? ` <span class="label realistic">Real</span>` : ""}<br><span class="muted small">${detail}</span></span></div>`;
  card.innerHTML = `<h2 style="margin-bottom:4px">Built in</h2><p class="muted small" style="margin:0 0 12px">Ships with Tidewell: always there, nothing to download.</p><div class="stack" style="gap:12px">
    ${row("Martin HD28 acoustic guitar", "A real recorded steel-string guitar. Used only when nothing better is installed.", "free", true)}
    ${row(`Tidewell synths (${count((instrument) => instrument.kind === "synth")})`, "Pads, basses, leads, keys and plucks made in code. Real synths, so Realistic tracks may use them. 0 MB.", "free", true)}
    ${row("Rain and ocean waves", "Real recordings (CC0, from Freesound): rain from a balcony, and waves on a beach in Punta Allen, Mexico.", "free", true)}
    ${row("Vinyl crackle", "Made in code to imitate a record, so Standard tracks only.", "free", false)}
    ${row(`General MIDI set (${count((instrument) => instrument.kind === "soundfont" || instrument.kind === "drums")})`, "GeneralUser GS: every instrument, small and fast. Standard tracks only; Realistic never uses it.", "free", false)}
    ${row("Real rooms (Voxengo IM Reverbs)", rooms ? `${rooms} recorded rooms and halls the producer can place a track in. 6.9 MB.` : "Not installed: tracks use Tidewell's own reverb instead.", "free", true)}
  </div>`;
}

// Settings > Sound libraries > Add library: a dialog with the folder, name, license tag and credit line.
function openAddLibrary() {
  let dialog = document.getElementById("add-library");
  if (!dialog) { dialog = document.createElement("dialog"); dialog.id = "add-library"; dialog.setAttribute("aria-labelledby", "add-library-title"); document.body.appendChild(dialog); }
  dialog.innerHTML = `
    <h1 id="add-library-title" style="font-size:24px;margin-bottom:6px">Add your own library</h1>
    <p class="muted small" style="margin:0">A folder of SFZ instruments you have. You decide its license tag; you are responsible for what its license allows.</p>
    <div class="grid-two">
      <label class="field" style="grid-column:1 / -1">Folder<div class="folder-row"><input type="text" id="own-folder" placeholder="e.g. ${escapeHtml(EXAMPLE_PATHS.own)}"><button type="button" class="button" id="own-browse">Browse…</button></div></label>
      <label class="field">Name<input type="text" id="own-name" placeholder="e.g. My Oud"></label>
      <label class="field">License tag<select id="own-tag">${Object.entries(TAG_LABELS).map(([key, label]) => `<option value="${key}" ${key === "license" ? "selected" : ""}>${label}</option>`).join("")}</select></label>
      <label class="field" style="grid-column:1 / -1">Credit line (only if its license asks for one)<input type="text" id="own-credit" placeholder="e.g. Oud samples by …"></label>
    </div>
    <div class="row" style="justify-content:flex-end;margin-top:22px"><button type="button" class="button text" id="own-cancel">Cancel</button><button type="button" class="button primary" id="own-add">Add library</button></div>`;
  dialog.querySelector("#own-browse").addEventListener("click", async () => {
    const folder = await pickFolder(dialog.querySelector("#own-folder").value.trim());
    if (!folder) return;
    dialog.querySelector("#own-folder").value = folder;
    const name = dialog.querySelector("#own-name");
    if (!name.value.trim()) name.value = folder.split(/[\\/]/).filter(Boolean).pop() || "";
  });
  dialog.querySelector("#own-cancel").addEventListener("click", () => dialog.close());
  dialog.querySelector("#own-add").addEventListener("click", async () => {
    try {
      state.libraries = await send("add_own_library", { folder: dialog.querySelector("#own-folder").value.trim(), name: dialog.querySelector("#own-name").value.trim(), tag: dialog.querySelector("#own-tag").value, credit: dialog.querySelector("#own-credit").value.trim() });
      dialog.close();
      refreshLibraries();
      toast("Library added.");
    } catch (error) { toast(error.message, true); }
  });
  dialog.showModal();
}

// The download size of some instruments: a library taken whole counts its shared recordings once.
function selectionBytes(instruments) {
  const ids = new Set(instruments.map((instrument) => instrument.id));
  return (state.libraries?.libraries || []).filter((library) => !library.own).reduce((sum, library) => {
    const lacking = library.instruments.filter((instrument) => !instrument.installed);
    const picked = lacking.filter((instrument) => ids.has(instrument.id));
    if (!picked.length) return sum;
    return sum + (picked.length === lacking.length && library.missing_bytes != null ? library.missing_bytes : picked.reduce((total, instrument) => total + instrument.bytes, 0));
  }, 0);
}

// Downloads the picked instruments one after another (each one already fetches several files at once).
// Cancel all stops the one downloading now and skips the rest; finished ones stay downloaded.
async function downloadSelected(instruments) {
  if (!instruments.length || state.downloadQueue) return;
  const queue = { ids: instruments.map((instrument) => instrument.id), index: 0, current: "", done: 0, bytes: selectionBytes(instruments), cancelled: false };
  state.downloadQueue = queue;
  let failed = 0;
  for (const instrument of instruments) {
    if (queue.cancelled) break;
    queue.index += 1;
    queue.current = instrument.id;
    state.downloads[instrument.id] = { done: 0, total: 0, file: "Starting…" };
    drawLibraries();
    try {
      const result = await send("download_library_instrument", { instrument: instrument.id });
      if (result.finished) state.selectedInstruments.delete(instrument.id);
    } catch (error) { failed += 1; toast(`${instrument.name}: ${error.message}`, true); }
    queue.done += state.downloads[instrument.id]?.done || 0; // what really came down (shared files come once)
    delete state.downloads[instrument.id];
  }
  state.downloadQueue = null;
  if (queue.cancelled) toast("Downloads cancelled. The ones that finished are kept.");
  else if (!failed) toast(`${instruments.length} instrument${instruments.length === 1 ? "" : "s"} downloaded.`);
  refreshLibraries();
}

// Updates one download's numbers and bar without redrawing the whole card (progress arrives many times a second).
function drawDownloadProgress(instrumentId) {
  const queue = state.downloadQueue;
  if (queue && queue.current === instrumentId && state.downloads[instrumentId]?.total) {
    const done = queue.done + state.downloads[instrumentId].done;
    const amount = document.getElementById("queue-amount");
    if (amount) amount.textContent = `${bytesText(done)} of ${bytesText(queue.bytes)}`;
    const bar = document.getElementById("queue-bar");
    if (bar) bar.style.width = `${Math.round(done / queue.bytes * 100)}%`;
  }
  const row = document.querySelector(`[data-row="${CSS.escape(instrumentId)}"]`);
  const progress = state.downloads[instrumentId];
  if (!row || !progress) return;
  if (!row.querySelector(".download-bar")) { drawLibraries(); return; }
  row.querySelector(".download-bar > div").style.width = `${progress.total ? Math.round(progress.done / progress.total * 100) : 2}%`;
  const text = row.querySelector(".progress-text");
  if (text && progress.total) text.textContent = `${bytesText(progress.done)} of ${bytesText(progress.total)}`;
}

// ---------------- start ----------------
async function start() {
  // Every screen's selects become Material 3 dropdown menus as soon as they appear.
  new MutationObserver(() => enhanceSelects(document)).observe(document.body, { childList: true, subtree: true });
  if (!tauri) {
    setConnection(false, "Open Tidewell through the desktop app.");
    render();
    return;
  }
  // The engine takes a few seconds to start: show the well and "Loading Tidewell" until everything has arrived.
  document.getElementById("view").innerHTML = `<div class="loading-screen" role="status">${wellArt(0.55, true, 112)}<span class="thinking">Loading Tidewell</span></div>`;
  await tauri.event.listen("engine", (event) => onEngineMessage(event.payload));
  await tauri.event.listen("engine-log", (event) => onEngineLog(event.payload));
  // The start-up questions go out together, so the slowest one sets the wait instead of all of them in a row.
  const ask = (command, fields, use) => send(command, fields).then(use).catch(() => { /* each screen shows its own error */ });
  await Promise.all([
    checkConnection(),
    ask("list_genres", {}, (value) => { GENRES = value; }),
    ask("list_genre_groups", {}, (value) => { GENRE_GROUPS = value; }),
    ask("list_instruments", { license: "any" }, (value) => { INSTRUMENTS = value; }),
    ask("list_tracks", {}, (value) => { state.tracks = value; }),
    ask("get_settings", {}, (value) => { state.settings = value; SETTINGS = value; }),
  ]);
  if (!state.form.template) state.form = { ...emptyForm(), ...pickFormKeys(state.form) };
  render();
}

// Keeps what the listener already typed when the settings arrive and the form's export defaults change.
function pickFormKeys(form) {
  const { minimum, maximum, genres, vibe, inspiration, instruments, onlyTheseInstruments, license, quality, reference, sources } = form;
  return { minimum, maximum, genres, vibe, inspiration, instruments, onlyTheseInstruments, license, quality, reference, sources: sources || [] };
}

start();


// ---------------- Listener: notes for the producer ----------------
// The user writes notes in their own words, pinned to the whole track, a section or a moment. The Listener agent
// works out where and what to change, asks when a note is unclear, and shows its plan before the Reviser runs.
function listenerState(trackId) {
  if (!state.listener[trackId]) state.listener[trackId] = { notes: [], pin: { kind: "track" }, detail: false, reading: false, plan: null };
  return state.listener[trackId];
}

function pinLabel(pin, timeline) {
  if (pin.kind === "section") {
    const section = timeline[pin.index];
    return { text: `${section.name} · ${duration(section.start)}–${duration(section.end)}`, color: section.color };
  }
  if (pin.kind === "moment") return { text: `At ${duration(pin.seconds)}`, color: (timeline.find((section) => pin.seconds < section.end) || {}).color };
  return { text: "Whole track", color: null };
}

// "1:03" or "63" -> 63 seconds; anything else -> null.
function parseTime(text) {
  const value = String(text || "").trim();
  if (!value) return null;
  const match = value.match(/^(\d+):([0-5]?\d)$/) || value.match(/^(\d+)$/);
  if (!match) return null;
  return match[2] !== undefined ? Number(match[1]) * 60 + Number(match[2]) : Number(match[1]);
}

// Where a time falls: "in A, bar 19".
function whereTime(seconds, timeline) {
  const section = timeline.find((item) => seconds < item.end) || timeline[timeline.length - 1];
  if (!section) return "";
  const share = Math.min(0.999, Math.max(0, (seconds - section.start) / Math.max(0.001, section.end - section.start)));
  return `in ${section.name}, bar ${section.firstBar + Math.floor(share * section.bars)}`;
}

function pinChip(pin, timeline) {
  const label = pinLabel(pin, timeline);
  return `<span class="pin"${label.color ? ` style="--section-color:${label.color}"` : ""}>${ICONS.pin}${escapeHtml(label.text)}</span>`;
}

function listenerHtml(track, timeline) {
  const listener = listenerState(track.id);
  const plan = listener.plan;
  // A note whose every change was dropped won't be used; say so next to it.
  const unused = (note) => {
    if (!plan) return false;
    const from = plan.changes.filter((change) => change.from_note.trim() === note.text.trim());
    return from.length > 0 && from.every((change) => change.dropped);
  };
  const notes = listener.notes.map((note, index) => `<li class="note-row${unused(note) ? " unused" : ""}">${pinChip(note.pin, timeline)}<span class="note-text">${escapeHtml(note.text)}</span>${unused(note) ? `<span class="muted small">won't be used</span>` : ""}<button type="button" class="icon-only" data-remove-note="${index}" aria-label="Remove note">×</button></li>`).join("");
  return `
    <div class="row" style="justify-content:space-between;align-items:flex-start;gap:12px">
      <div><h2 style="margin-bottom:4px">Notes for the producer</h2>
        <p class="muted small" style="margin:0">Say what you hear in your own words, or point at exact bars and parts. Pin each note to the whole track, a section or a time.</p></div>
    </div>
    ${notes ? `<ul class="note-list">${notes}</ul>` : ""}
    ${plan ? planHtml(plan, timeline, listener.detail) : `
    <div class="note-compose">
      <div class="pin-picker">
        <span class="pin-label" id="pin-label">Pin this note to</span>
        <div class="chips" role="group" aria-labelledby="pin-label">
          <button type="button" class="pin-chip" data-pin-track aria-pressed="${listener.pin.kind === "track"}" style="--section-color:var(--accent)">Whole track</button>
          ${timeline.map((section, index) => `<button type="button" class="pin-chip" data-pin-section="${index}" aria-pressed="${listener.pin.kind === "section" && listener.pin.index === index}" style="--section-color:${section.color}" title="${escapeHtml(section.name)} · bars ${section.firstBar}–${section.lastBar} · ${duration(section.start)}–${duration(section.end)}"><span class="dot" aria-hidden="true"></span>${escapeHtml(section.name)}</button>`).join("")}
        </div>
        <div class="pin-time"><label class="or" for="pin-time">or at a time</label>
          <input id="pin-time" type="text" inputmode="numeric" placeholder="m:ss" value="${listener.pin.kind === "moment" ? duration(listener.pin.seconds) : ""}" class="${listener.pin.kind === "moment" ? "active" : ""}">
          <button type="button" class="button text small-button" id="pin-now">Use the playing position</button>
          <span class="falls" id="pin-falls">${listener.pin.kind === "moment" ? `· ${escapeHtml(whereTime(listener.pin.seconds, timeline))}` : ""}</span></div>
      </div>
      <textarea id="note-text" rows="3" placeholder="${listener.detail ? "e.g. bars 33–36, bass: drop the ghost note on beat 3, velocity 70 max" : "e.g. it gets boring here, the drums feel weak"}">${escapeHtml(listener.draft || "")}</textarea>
      <div class="listener-footer">
        <button type="button" class="button" id="add-note">Add note</button>
        <span class="spacer"></span>
        <span class="reply-label" id="reply-label">Listener replies in</span>
        <div class="segmented" role="group" aria-labelledby="reply-label">
          <button type="button" data-detail="false" aria-pressed="${!listener.detail}">Plain words</button>
          <button type="button" data-detail="true" aria-pressed="${listener.detail}">Musical detail</button>
        </div>
        <button type="button" class="button primary" id="send-notes"${listener.notes.length ? "" : " disabled"}>${listener.reading ? `<span class="spinner" aria-hidden="true"></span> Listener is reading your notes…` : `${ICONS.sparkle} Send ${listener.notes.length || ""} ${listener.notes.length === 1 ? "note" : "notes"} to the Listener`}</button>
      </div>
    </div>`}`;
}

function planHtml(plan, timeline, detail) {
  const questions = plan.questions.map((question, index) => `
    <div class="listener-question">
      <p><strong>Listener asks:</strong> ${escapeHtml(question.question)}</p>
      <div class="chips">${question.choices.map((choice) => `<button type="button" class="chip" data-answer="${index}" data-choice="${escapeHtml(choice)}" aria-pressed="${question.answer === choice}">${escapeHtml(choice)}</button>`).join("")}</div>
    </div>`).join("");
  // Your notes show once at the top of the plan; each change only says what it does (and which note, if several).
  const notes = [...new Set(plan.changes.map((change) => change.from_note.trim()).filter(Boolean))];
  const changes = plan.changes.map((change, index) => {
    const section = timeline.find((item) => item.name === change.section) || {};
    const noteNumber = notes.indexOf(change.from_note.trim()) + 1;
    return `<li class="change-row${change.dropped ? " dropped" : ""}">
      <span class="pin" style="--section-color:${section.color || "var(--accent)"}">${escapeHtml(change.section)} · ${change.bars[0] === change.bars[1] ? `bar ${change.bars[0]}` : `bars ${change.bars[0]}–${change.bars[1]}`} · ${duration(change.start)}–${duration(change.end)}</span>
      <span class="part-labels"><span class="label">${escapeHtml(change.part)}</span>${notes.length > 1 && noteNumber ? ` <span class="label" title="${escapeHtml(change.from_note)}">Note ${noteNumber}</span>` : ""}</span>
      <span class="change-text">${escapeHtml(detail ? change.detail : change.plain)}</span>
      <button type="button" class="button small-button" data-drop="${index}">${change.dropped ? "Keep" : "Drop"}</button>
    </li>`;
  }).join("");
  const notesBox = notes.length ? `<div class="plan-notes"><strong style="color:var(--text)">${notes.length === 1 ? "From your note" : "From your notes"}</strong>${notes.length === 1 ? `<p style="margin:6px 0 0">“${escapeHtml(notes[0])}”</p>` : `<ol>${notes.map((note) => `<li>“${escapeHtml(note)}”</li>`).join("")}</ol>`}</div>` : "";
  const open = plan.questions.filter((question) => !question.answer).length;
  const kept = plan.changes.filter((change) => !change.dropped).length;
  return `
    <div class="plan">
      <h3>${ICONS.sparkle} Here's what I'll change</h3>
      ${notesBox}
      ${questions}
      <ol class="change-list">${changes}</ol>
      <div class="row" style="gap:10px;align-items:center">
        <button type="button" class="button primary" id="revise-plan"${open || !kept ? " disabled" : ""}>Proceed</button>
        <button type="button" class="button" id="edit-notes">Edit notes</button>
        <button type="button" class="button" id="cancel-plan">Cancel</button>
        <span class="muted small">${open ? `Answer the Listener's ${open === 1 ? "question" : `${open} questions`} first.` : kept ? `${kept} of ${plan.changes.length} changes will be made.` : "Every change is dropped."}</span>
      </div>
    </div>`;
}

function wireListener(view, track, timeline) {
  const card = view.querySelector("#listener-card");
  const listener = listenerState(track.id);
  const redraw = () => { card.innerHTML = listenerHtml(track, timeline); wireListener(view, track, timeline); };
  card.querySelectorAll("[data-detail]").forEach((button) => button.addEventListener("click", () => { listener.detail = button.dataset.detail === "true"; redraw(); }));
  card.querySelectorAll("[data-remove-note]").forEach((button) => button.addEventListener("click", () => { listener.notes.splice(Number(button.dataset.removeNote), 1); listener.plan = null; redraw(); }));
  // One pin at a time: a chip (whole track or a section) or a time. Picking a chip clears the time and the other way round.
  card.querySelector("#note-text")?.addEventListener("input", (event) => { listener.draft = event.target.value; });
  const repin = (pin) => { listener.pin = pin; redraw(); };
  card.querySelector("[data-pin-track]")?.addEventListener("click", () => repin({ kind: "track" }));
  card.querySelectorAll("[data-pin-section]").forEach((chip) => chip.addEventListener("click", () => repin({ kind: "section", index: Number(chip.dataset.pinSection) })));
  const timeInput = card.querySelector("#pin-time");
  timeInput?.addEventListener("input", () => {
    const seconds = parseTime(timeInput.value);
    const valid = seconds !== null && seconds <= (track.length_seconds || Infinity);
    timeInput.classList.toggle("active", valid);
    card.querySelector("#pin-falls").textContent = valid ? `· ${whereTime(seconds, timeline)}` : timeInput.value.trim() ? "· type a time like 1:03" : "";
    if (valid) { listener.pin = { kind: "moment", seconds }; card.querySelectorAll(".pin-chip").forEach((chip) => chip.setAttribute("aria-pressed", "false")); }
    else if (!timeInput.value.trim()) { listener.pin = { kind: "track" }; card.querySelector("[data-pin-track]").setAttribute("aria-pressed", "true"); }
  });
  card.querySelector("#pin-now")?.addEventListener("click", () => repin({ kind: "moment", seconds: Math.round(view.querySelector("#audio")?.currentTime || 0) }));
  card.querySelector("#add-note")?.addEventListener("click", () => {
    const text = card.querySelector("#note-text").value.trim();
    if (!text) return toast("Write the note first.", true);
    listener.notes.push({ pin: listener.pin, text });
    listener.draft = "";
    listener.pin = { kind: "track" };
    redraw();
  });
  card.querySelector("#send-notes")?.addEventListener("click", async () => {
    listener.reading = true; redraw();
    try { listener.plan = await send("listen_to_notes", { track_id: track.id, notes: listener.notes, detail: listener.detail }); }
    catch (error) { toast(error.message, true); }
    listener.reading = false; redraw();
  });
  card.querySelectorAll("[data-answer]").forEach((button) => button.addEventListener("click", () => { listener.plan.questions[Number(button.dataset.answer)].answer = button.dataset.choice; redraw(); }));
  card.querySelectorAll("[data-drop]").forEach((button) => button.addEventListener("click", () => { const change = listener.plan.changes[Number(button.dataset.drop)]; change.dropped = !change.dropped; redraw(); }));
  card.querySelector("#edit-notes")?.addEventListener("click", () => { listener.plan = null; redraw(); });
  card.querySelector("#cancel-plan")?.addEventListener("click", () => { state.listener[track.id] = null; redraw(); });
  card.querySelector("#revise-plan")?.addEventListener("click", async () => {
    try { await send("revise_with_plan", { track_id: track.id, plan: listener.plan }); state.listener[track.id] = null; }
    catch (error) { toast(error.message, true); }
  });
}
