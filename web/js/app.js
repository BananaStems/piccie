import { api } from "./api.js";
import { startCountdown, stopCountdown } from "./countdown.js";
import { initCornerTap, runProtectedCornerExit } from "./corner-tap.js";
import { closeOnScreenKeyboard, initOnScreenKeyboard } from "./osk.js";
import { renderAdminScreen, renderGalleryScreen } from "./screens/admin.js";
import {
  defaultTemplateIndex,
  longDate,
  renderEditorScreen,
  templateIndexForId,
} from "./screens/editor.js";
import { renderSettingsScreen } from "./screens/settings.js";
import { renderTemplatesScreen } from "./screens/templates.js";
import { renderWifiScreen } from "./screens/wifi.js";
import { renderOnboardingScreen } from "./screens/onboarding.js";

const app = document.getElementById("app");
const UNLOCK_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="10" width="14" height="10" rx="2"/><path d="M9 10V7a4 4 0 0 1 7.5-2"/><path d="M12 14v2"/></svg>';
const BACKSPACE_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m10 6-6 6 6 6h8a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2Z"/><path d="m13 10 4 4m0-4-4 4"/></svg>';

const state = {
  latestStrips: {},
  view: "loading",
  status: null,
  events: [],
  templates: [],
  templateView: "active",
  wifiNetworks: [],
  wifiSelected: null,
  wifiReturnView: null,
  onboardingStep: "wifi",
  editingEvent: null,
  selectedEventId: null,
  galleryEvent: null,
  gallerySessions: [],
  selectedGallerySession: null,
  templateIndex: 0,
  activeEvent: null,
  partyState: "idle",
  sessionId: null,
  activeTemplate: null,
  resultTimer: 120,
  resultInterval: null,
  pollInterval: null,
  qrUrl: null,
  stripUrl: null,
  resultOffline: false,
  shots: {},
};

function photoCountdownSeconds(photoIndex) {
  return photoIndex === 1 ? 8 : 5;
}

const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function escapeHtml(value) {
  return String(value).replace(
    /[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]),
  );
}

// Pass cancelLabel: null for a message that only needs acknowledging.
function showConfirm({ title, message, items, critical = false, confirmLabel = "Confirm", cancelLabel = "Cancel", danger = false }) {
  return new Promise((resolve) => {
    const frame = document.getElementById("booth-frame");
    const overlay = document.createElement("div");
    overlay.className = "confirm-overlay";

    const panel = document.createElement("div");
    panel.className = "confirm-panel";
    panel.setAttribute("role", "alertdialog");
    panel.setAttribute("aria-modal", "true");

    const titleEl = document.createElement("h2");
    titleEl.className = "confirm-title";
    titleEl.textContent = title;

    const messageEl = document.createElement(items ? "ul" : "p");
    messageEl.className = items ? `confirm-list drag-scroll${critical ? " is-critical" : ""}` : "confirm-message";
    if (items) {
      messageEl.append(...items.map((text) => {
        const item = document.createElement("li");
        item.textContent = text;
        return item;
      }));
    } else messageEl.textContent = message;

    const actions = document.createElement("div");
    actions.className = "confirm-actions";

    const cancelBtn = document.createElement("button");
    cancelBtn.className = "btn btn-secondary";
    cancelBtn.type = "button";
    cancelBtn.textContent = cancelLabel;

    const confirmBtn = document.createElement("button");
    confirmBtn.className = danger ? "btn btn-danger" : "btn";
    confirmBtn.type = "button";
    confirmBtn.textContent = confirmLabel;

    const cleanup = (result) => {
      overlay.remove();
      resolve(result);
    };

    cancelBtn.onclick = () => cleanup(false);
    confirmBtn.onclick = () => cleanup(true);
    overlay.onclick = (e) => {
      if (e.target === overlay) cleanup(false);
    };

    if (cancelLabel) actions.append(cancelBtn);
    actions.append(confirmBtn);
    panel.append(titleEl, messageEl, actions);
    overlay.append(panel);
    frame.appendChild(overlay);
    (cancelLabel ? cancelBtn : confirmBtn).focus();
  });
}

// Resolves to the typed text, or null when cancelled. The input focuses on open,
// which raises the on-screen keyboard.
function promptText({ title, value = "", confirmLabel }) {
  return new Promise((resolve) => {
    const frame = document.getElementById("booth-frame");
    const overlay = document.createElement("div");
    overlay.className = "confirm-overlay prompt-overlay";

    const panel = document.createElement("div");
    panel.className = "confirm-panel prompt-panel";
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-modal", "true");

    const titleEl = document.createElement("h2");
    titleEl.className = "confirm-title";
    titleEl.textContent = title;

    const input = document.createElement("input");
    input.className = "prompt-input";
    input.type = "text";
    input.value = value;
    input.maxLength = 80;
    input.setAttribute("autocomplete", "off");
    const actions = document.createElement("div");
    actions.className = "confirm-actions";

    const cancelBtn = document.createElement("button");
    cancelBtn.className = "btn btn-secondary";
    cancelBtn.type = "button";
    cancelBtn.textContent = "Cancel";

    const confirmBtn = document.createElement("button");
    confirmBtn.className = "btn";
    confirmBtn.type = "button";
    confirmBtn.textContent = confirmLabel;

    const cleanup = (result) => {
      closeOnScreenKeyboard();
      overlay.remove();
      resolve(result);
    };
    const submit = () => {
      const v = input.value.trim();
      if (!v) {
        input.focus();
        return;
      }
      cleanup(v);
    };

    cancelBtn.onclick = () => cleanup(null);
    confirmBtn.onclick = submit;
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        submit();
      }
    });
    overlay.onclick = (e) => {
      // Only let a backdrop tap dismiss when nothing's been typed — otherwise a
      // stray tap on a touch panel would silently discard the entered name.
      if (e.target === overlay && !input.value.trim()) cleanup(null);
    };

    actions.append(cancelBtn, confirmBtn);
    panel.append(titleEl, input, actions);
    overlay.append(panel);
    frame.appendChild(overlay);
    input.focus();
  });
}

// Pause/resume only HIDE the live <img>; the MJPEG connection stays open so resume
// is instant (no multipart re-handshake / black flash). The stream is torn down
// once at teardownCaptureShell. The flash overlay covers the hidden frame.
function pauseLivePreview() {
  document.getElementById("live-preview")?.classList.add("is-paused");
}

function resumeLivePreview() {
  document.getElementById("live-preview")?.classList.remove("is-paused");
}

// The white that a tap or a photo leaves on the screen dies away onto whatever is under it.
function endFlash() {
  document.getElementById("flash-overlay")?.classList.remove("is-active", "is-flood");
}

// The flash stays up until its photo is ready to show (showPhoto), or the photo fails.
function captureWithFlash(sessionId, photoIndex) {
  pauseLivePreview();
  const capturePromise = api.capture(sessionId, photoIndex);
  document.getElementById("flash-overlay")?.classList.add("is-active");
  capturePromise.catch(endFlash);
  return capturePromise.finally(resumeLivePreview);
}

function formatResultCountdown(seconds) {
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

function returnToPartyIdle() {
  teardownCaptureShell();
  clearTimers();
  // A PIN pad that a guest opened and left would block the next group.
  document.querySelector(".operator-pin-overlay")?.click();
  state.partyState = "idle";
  state.sessionId = null;
  state.qrUrl = null;
  state.stripUrl = null;
  state.resultOffline = false;
  // The result countdown can end while a guest left the Wi-Fi screen open.
  if (state.view === "wifi") {
    state.view = "party";
    state.wifiReturnView = null;
    render();
    return;
  }
  renderParty();
}

function teardownCaptureShell() {
  stopCountdown();
  endFlash();
  document.getElementById("live-preview")?.removeAttribute("src");
}

function clearTimers() {
  stopCountdown();
  if (state.resultInterval) clearInterval(state.resultInterval);
  if (state.pollInterval) clearInterval(state.pollInterval);
  state.resultInterval = null;
  state.pollInterval = null;
}

function getActiveTemplate() {
  const event = state.activeEvent;
  if (!event) {
    return { photo_width: 600, photo_height: 400 };
  }
  return (
    state.activeTemplate ||
    state.templates.find((t) => t.id === event.template_id) || {
      photo_width: 600,
      photo_height: 400,
    }
  );
}

async function bootstrap() {
  initOnScreenKeyboard();
  initCornerTap(handleCornerTap);
  initRail();
  // The kiosk Chromium races the engine service at power-on; a single failed
  // status() would otherwise leave #app blank forever. Show a spinner and retry
  // with backoff until the engine answers (it has Restart=always, so it will).
  app.innerHTML = `<div class="screen centered"><div class="spinner"></div></div>`;
  state.status = await fetchStatusWithRetry();
  if (state.status.onboarding_required) {
    state.view = "onboarding";
    render();
    return;
  }
  await loadAdminData();
  const activeEvent = state.events.find((event) => event.id === state.status.active_event_id);
  if (activeEvent) {
    await enterParty(activeEvent, { persist: false });
    return;
  }
  state.view = state.status.admin_pin_set ? "locked" : "admin";
  render();
}

async function fetchStatusWithRetry() {
  let backoff = 500;
  for (;;) {
    try {
      return await api.status();
    } catch (e) {
      await delay(backoff);
      backoff = Math.min(backoff * 1.5, 3000);
    }
  }
}

async function loadAdminData() {
  state.latestStrips = {}; // guests may have taken new ones
  try {
    state.events = await api.listEvents();
    state.templates = await api.listTemplates();
  } catch (error) {
    console.error(error);
  }
}

function operatorKeypadMarkup({ cancellable = false } = {}) {
  const digits = ["1", "2", "3", "4", "5", "6", "7", "8", "9"];
  return `
    <form class="operator-pin-panel" data-operator-pin-form autocomplete="off" tabindex="-1">
      <div class="operator-pin-heading">
        <h2 class="confirm-title">Operator PIN</h2>
        ${cancellable ? '<button class="operator-pin-cancel" type="button" data-operator-pin-cancel>Cancel</button>' : ""}
      </div>
      <div class="operator-pin-display" data-operator-pin-display role="status" aria-label="No digits entered">
        ${[0, 1, 2, 3].map((index) => `<span class="operator-pin-slot" data-operator-pin-slot="${index}"></span>`).join("")}
      </div>
      <p class="form-error" data-operator-pin-error role="alert"></p>
      <div class="operator-pin-grid">
        ${digits.map((digit) => `<button class="operator-pin-key" type="button" data-operator-digit="${digit}">${digit}</button>`).join("")}
        <button class="operator-pin-key operator-pin-action" type="button" data-operator-backspace aria-label="Delete last digit">${BACKSPACE_ICON}</button>
        <button class="operator-pin-key" type="button" data-operator-digit="0">0</button>
        <button class="operator-pin-key operator-pin-action operator-pin-unlock" type="submit" data-operator-unlock aria-label="Unlock" disabled>${UNLOCK_ICON}</button>
      </div>
    </form>`;
}

function bindOperatorKeypad(root, { onSubmit, onCancel = null }) {
  const form = root.matches?.("[data-operator-pin-form]")
    ? root
    : root.querySelector("[data-operator-pin-form]");
  const display = form.querySelector("[data-operator-pin-display]");
  const slots = [...form.querySelectorAll("[data-operator-pin-slot]")];
  const error = form.querySelector("[data-operator-pin-error]");
  const unlock = form.querySelector("[data-operator-unlock]");
  let code = "";
  let busy = false;

  const update = () => {
    slots.forEach((slot, index) => {
      slot.textContent = index < code.length ? "*" : "";
      slot.classList.toggle("is-filled", index < code.length);
    });
    display.setAttribute("aria-label", `${code.length} of 4 digits entered`);
    unlock.disabled = busy || code.length !== 4;
  };

  const addDigit = (digit) => {
    if (busy || code.length >= 4) return;
    code += digit;
    error.textContent = "";
    update();
  };

  const removeDigit = () => {
    if (busy || !code) return;
    code = code.slice(0, -1);
    error.textContent = "";
    update();
  };

  form.querySelectorAll("[data-operator-digit]").forEach((button) => {
    button.addEventListener("click", () => addDigit(button.dataset.operatorDigit));
  });
  form.querySelector("[data-operator-backspace]").addEventListener("click", removeDigit);
  form.querySelector("[data-operator-pin-cancel]")?.addEventListener("click", () => onCancel?.());

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (busy || code.length !== 4) return;
    busy = true;
    error.textContent = "";
    update();
    try {
      await onSubmit(code);
    } catch (submitError) {
      code = "";
      busy = false;
      error.textContent = submitError?.message || "Incorrect PIN";
      update();
      form.focus();
    }
  });

  form.addEventListener("keydown", (event) => {
    if (/^\d$/.test(event.key)) {
      event.preventDefault();
      addDigit(event.key);
    } else if (event.key === "Backspace") {
      event.preventDefault();
      removeDigit();
    } else if (event.key === "Enter") {
      event.preventDefault();
      form.requestSubmit();
    } else if (event.key === "Escape" && onCancel) {
      event.preventDefault();
      onCancel();
    }
  });

  update();
  form.focus();
}

function requestOperatorUnlock() {
  closeOnScreenKeyboard();
  return new Promise((resolve) => {
    const frame = document.getElementById("booth-frame");
    const overlay = document.createElement("div");
    overlay.className = "confirm-overlay operator-pin-overlay";
    overlay.setAttribute("role", "dialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.innerHTML = operatorKeypadMarkup({ cancellable: true });

    let settled = false;
    const finish = (result) => {
      if (settled) return;
      settled = true;
      overlay.remove();
      resolve(result);
    };

    // A guest who opened it on the start screen and left must not block the booth.
    let unused;
    const keepOpen = () => {
      clearTimeout(unused);
      unused = setTimeout(() => finish(false), 60_000);
    };
    overlay.addEventListener("click", (event) => {
      if (event.target === overlay) finish(false);
      else keepOpen();
    });
    frame.appendChild(overlay);
    keepOpen();
    bindOperatorKeypad(overlay, {
      onCancel: () => finish(false),
      onSubmit: async (pin) => {
        await api.unlockAdmin(pin);
        finish(true);
      },
    });
  });
}

let cornerExitInProgress = false;

async function handleCornerTap() {
  if (cornerExitInProgress) return;
  cornerExitInProgress = true;
  try {
    await runProtectedCornerExit({
      isParty: state.view.startsWith("party"),
      requestUnlock: requestOperatorUnlock,
      deactivateParty: async () => {
        await api.setActiveEvent(null);
        state.status.active_event_id = null;
      },
      exitParty,
    });
  } finally {
    cornerExitInProgress = false;
  }
}

function renderAdminLock() {
  app.innerHTML = `
    <div class="screen centered">
      ${operatorKeypadMarkup()}
    </div>`;
  bindOperatorKeypad(app, {
    onSubmit: async (pin) => {
      await api.unlockAdmin(pin);
      // An event may have been removed outside the UI while it was persisted.
      if (state.status.active_event_id) await api.setActiveEvent(null);
      state.status.active_event_id = null;
      state.view = "admin";
      render();
    },
  });
}

async function exitParty() {
  teardownCaptureShell();
  clearTimers();
  state.activeEvent = null;
  state.activeTemplate = null;
  state.partyState = "idle";
  state.sessionId = null;
  state.view = "admin";
  await loadAdminData();
  render();
}

const RAIL_BUTTONS = { admin: "events-btn", templates: "templates-btn", settings: "settings-btn", wifi: "wifi-btn" };

// The rail shows on the menu's four main screens. A guest's way to the Wi-Fi screen gets Back instead.
function showRail() {
  const shown = state.view in RAIL_BUTTONS && !state.wifiReturnView;
  document.getElementById("rail").hidden = !shown;
  document.getElementById("booth-frame").classList.toggle("has-rail", shown);
  for (const [view, id] of Object.entries(RAIL_BUTTONS)) {
    const button = document.getElementById(id);
    if (view === state.view) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  const network = state.status?.wifi_ssid;
  const wifi = document.getElementById("wifi-btn");
  wifi.classList.toggle("is-offline", !network);
  wifi.setAttribute("aria-label", network ? `Wi-Fi. Connected to ${network}` : "Wi-Fi. No network connected");
}

function initRail() {
  const open = (view) => {
    state.templateView = "active";
    state.view = view;
    render();
  };
  document.getElementById("events-btn").onclick = () => open("admin");
  document.getElementById("settings-btn").onclick = () => open("settings");
  document.getElementById("wifi-btn").onclick = () => open("wifi");
  document.getElementById("templates-btn").onclick = async () => {
    const from = state.view;
    // A phone can save a template at any time, so the list is read again when it is needed.
    state.templates = await api.listTemplates().catch(() => state.templates);
    if (state.view === from) open("templates"); // the operator may have gone on while the list loaded
  };
  document.getElementById("shutdown-btn").onclick = async ({ currentTarget: button }) => {
    const confirmed = await showConfirm({
      title: "Shut down Piccie?",
      message: "Piccie will finish pending writes and power off safely. Do not unplug it until the screen is black and the green activity light has stopped.",
      confirmLabel: "Shut down",
      danger: true,
    });
    if (!confirmed) return;
    button.disabled = true;
    try {
      await api.shutdown();
      state.view = "shutting-down";
      render();
    } catch (error) {
      button.disabled = false;
      showConfirm({ title: "Could not shut down", message: error.message, confirmLabel: "OK", cancelLabel: null });
    }
  };
}

function render() {
  closeOnScreenKeyboard();
  clearTimers();
  document.getElementById("booth-frame")?.classList.toggle("party-mode", state.view === "party");
  showRail();
  switch (state.view) {
    case "admin":
      renderAdminScreen({
        app,
        state,
        render,
        api,
        escapeHtml,
        formatDate: longDate,
        promptText,
        showConfirm,
        defaultTemplateIndex: () => defaultTemplateIndex(state),
        templateIndexForId: (templateId) => templateIndexForId(state, templateId),
        enterParty,
      });
      startAdminStatusPolling();
      break;
    case "shutting-down":
      app.innerHTML = `
        <div class="screen centered">
          <div class="spinner"></div>
          <h1>Shutting down safely</h1>
          <p>Wait until the screen is black and the green activity light has stopped before unplugging Piccie.</p>
        </div>`;
      break;
    case "locked":
      renderAdminLock();
      break;
    case "onboarding":
      renderOnboardingScreen({
        app,
        state,
        render,
        api,
        escapeHtml,
        closeOnScreenKeyboard,
      });
      break;
    case "wifi":
      renderWifiScreen({ app, state, api, escapeHtml, closeOnScreenKeyboard, returnFromWifi, showRail });
      break;
    case "settings":
      renderSettingsScreen({ app, state, render, api, escapeHtml, showConfirm });
      break;
    case "templates":
      renderTemplatesScreen({ app, state, render, api, escapeHtml, showConfirm });
      break;
    case "edit-event":
      renderEditorScreen({ app, state, render, escapeHtml, promptText, showConfirm });
      break;
    case "gallery":
      renderGalleryScreen({ app, state, render, api, escapeHtml, showConfirm });
      break;
    case "party":
      renderParty();
      break;
    default:
      app.innerHTML = `<div class="screen centered"><div class="spinner"></div></div>`;
  }
}

function returnFromWifi() {
  // The success timer can fire after Back already left this screen.
  if (state.view !== "wifi") return;
  const returnView = state.wifiReturnView || "admin";
  const returningToResult = returnView === "party" && state.partyState === "result";
  state.wifiReturnView = null;
  state.view = returnView;
  if (returningToResult) {
    state.resultOffline =
      !state.status?.wifi_ssid || state.status?.r2_reachable === false;
  }
  render();
  if (returningToResult) {
    startResultTimer();
    if (!state.qrUrl) pollUpload();
  }
}

function startAdminStatusPolling() {
  state.pollInterval = setInterval(async () => {
    if (state.view !== "admin") return;
    const latest = await api.status().catch(() => null);
    // The operator may have opened another screen while this was in flight.
    if (!latest || state.view !== "admin") return;
    const changed = ["wifi_ssid", "r2_reachable", "upload_failed", "disk_low", "data_degraded"]
      .some((key) => latest[key] !== state.status?.[key]);
    state.status = latest;
    if (changed) render();
  }, 5000);
}

async function enterParty(event, { persist = true } = {}) {
  if (persist) {
    const preflight = await api.preflight();
    if (!preflight.capture_ready) {
      throw new Error(preflight.errors.join(" ") || "The booth is not ready to take photos.");
    }
    if (!preflight.ready) {
      const launchOffline = await showConfirm({
        title: "Guest delivery is not ready",
        message: `${preflight.warnings.join(" ")} Photos will remain safely on this booth and upload automatically when the connection returns.`,
        confirmLabel: "Launch offline",
        cancelLabel: "Go back",
      });
      if (!launchOffline) return;
    }
    state.status = await api.status();
    await api.setActiveEvent(event.id);
    state.status.active_event_id = event.id;
  }
  const template =
    state.templates.find((t) => t.id === event.template_id) ||
    (await api.listTemplates().catch(() => [])).find((t) => t.id === event.template_id);
  state.activeEvent = event;
  state.activeTemplate = template || null;
  state.partyState = "idle";
  state.view = "party";
  render();
}

let idleMotionTimer = null;

// Pause the idle pulse after 60s of no interaction so an unattended booth isn't
// compositing an animation on the GPU around the clock. Any tap on the idle
// screen starts a session and re-renders, which reschedules this.
function scheduleIdleMotionPause() {
  if (idleMotionTimer) clearTimeout(idleMotionTimer);
  idleMotionTimer = setTimeout(() => {
    document.querySelector(".party-idle")?.classList.add("motion-idle");
  }, 60000);
}

// The event's six newest strips hang around the circle, the newest in the biggest place; blank paper until then.
async function hangRecentStrips() {
  const places = document.querySelectorAll(".room-prints > div");
  const sessions = await api.listEventSessions(state.activeEvent.id, places.length).catch(() => []);
  sessions.forEach((session, index) => {
    places[index].innerHTML = `<img src="${session.strip_local_url}?thumb=1" alt="" draggable="false" />`;
  });
}

function renderParty() {
  if (idleMotionTimer) {
    clearTimeout(idleMotionTimer);
    idleMotionTimer = null;
  }

  if (state.partyState === "idle") {
    app.innerHTML = `
      <div class="screen party-idle" id="party-tap">
        <div class="room">
          <div class="room-wall"></div>
          <div class="room-prints">${"<div></div>".repeat(6)}</div>
        </div>
        <div class="tap-ring"><h1>Tap to snap</h1></div>
        <img class="party-logo" src="/assets/piccie-wordmark.svg" alt="piccie" />
      </div>`;
    const start = document.getElementById("party-tap");
    setTimeout(() => { start.onclick = startSession; }, 400); // not for the second half of a double tap on "Take another"
    hangRecentStrips();
    scheduleIdleMotionPause();
    return;
  }

  if (state.partyState === "capturing") {
    return;
  }

  // The next two screens keep the boxes themselves, so the photos in them never reload or blink.
  const boxes = document.getElementById("side-strip");

  if (state.partyState === "composing") {
    app.innerHTML = `
      <div class="screen result-screen">
        <div class="result-layout">
          <div class="strip-panel hung">${sideStripMarkup()}</div>
          <div class="qr-panel" role="status"><h1>Nearly ready</h1><div class="qr-wait"></div></div>
        </div>
      </div>`;
    if (boxes) document.getElementById("side-strip").replaceWith(boxes);
    return;
  }

  if (state.partyState === "result") {
    const showQr = state.qrUrl;
    app.innerHTML = `
      <div class="screen result-screen">
        <div class="result-layout">
          <div class="strip-panel hung">
            ${sideStripMarkup()}
            <img class="strip-preview" src="${state.stripUrl}" alt="Your photo strip" />
          </div>
          <div class="qr-panel">
            ${showQr
              ? `<h1>Scan to keep it</h1><img class="qr-code" src="/api/qr?data=${encodeURIComponent(state.qrUrl)}" alt="QR code to download photos" />`
              : state.resultOffline
                ? `<div class="result-offline" role="status">
                    <h1>Your strip is saved</h1>
                    <p>The booth is offline, so there is no code to scan yet. Your strip will upload when it is back online.</p>
                  </div>
                  <button class="btn btn-secondary" type="button" id="result-reconnect">Connect to Wi-Fi</button>`
                : `<h1 role="status">Nearly ready</h1><div class="qr-wait"></div>`}
            <div class="result-actions">
              <button class="btn btn-secondary result-new-session" type="button" id="new-session-btn">Take another</button>
              <p class="result-timer">Starts over in <span id="result-timer">${formatResultCountdown(state.resultTimer)}</span></p>
            </div>
          </div>
        </div>
      </div>`;
    if (boxes) document.getElementById("side-strip").replaceWith(boxes);
    document.getElementById("new-session-btn").onclick = returnToPartyIdle;
    document.getElementById("result-reconnect")?.addEventListener("click", async () => {
      // Guests can reach this button, and after a power cut no operator has unlocked the booth.
      if (!(await requestOperatorUnlock()) || state.partyState !== "result") return;
      state.wifiReturnView = "party";
      state.view = "wifi";
      render();
      state.resultTimer = 120; // a full window to type the Wi-Fi password
      startResultTimer();
    });
  }
}

function photoAspect() {
  const template = getActiveTemplate();
  return (template.photo_width || 600) / (template.photo_height || 400);
}

function sideStripMarkup() {
  const slot = (index) => `<div class="side-slot" data-slot="${index}">${state.shots[index] ? `<img src="${state.shots[index]}" alt="Photo ${index}" />` : ""}</div>`;
  return `<div class="side-strip" id="side-strip" style="--aspect: ${photoAspect()}">${[1, 2, 3].map(slot).join("")}</div>`;
}

function mountCaptureShell() {
  state.shots = {};
  app.innerHTML = `
    <div class="screen capture-shell" id="capture-shell">
      <div class="capture-layout" id="capture-layout" style="--aspect: ${photoAspect()}">
        <div class="count-line" id="count-line"></div>
        <div class="preview-media" id="preview-frame">
          <img id="live-preview" class="preview-image" alt="" />
          <div class="countdown" id="countdown" role="timer"></div>
          <div class="capture-error" id="capture-error" hidden></div>
        </div>
        <div class="side-column">
          ${sideStripMarkup()}
          <div class="photo-dots" id="photo-dots" role="img"></div>
        </div>
      </div>
    </div>`;

  state.partyState = "capturing";
  document.getElementById("live-preview").addEventListener("load", endFlash, { once: true }); // it appears out of the light
  startPreviewStream();
  setTimeout(endFlash, 1200); // a camera that sends no picture must not leave the screen white
}

// Retries for as long as the capture screen is up: photos use a separate still
// path, so a missing preview is harmless and a dead camera shows up as a failed photo.
function startPreviewStream() {
  const preview = document.getElementById("live-preview");
  if (!preview) return;
  preview.onerror = () => setTimeout(startPreviewStream, 1500);
  preview.src = `${api.cameraPreviewUrl()}?t=${Date.now()}`;
}

function setActiveSlot(index) {
  document.querySelectorAll(".side-slot").forEach((slot) => {
    slot.classList.toggle("is-active", Number(slot.dataset.slot) === index);
  });
  // While the countdown runs, a line goes round the picture and the coming photo's dot fills.
  document.getElementById("capture-layout").style.setProperty("--count", `${photoCountdownSeconds(index)}s`);
  document.getElementById("count-line").innerHTML = "<i></i>".repeat(4);
  const dots = document.getElementById("photo-dots");
  dots.setAttribute("aria-label", `Photo ${index} of 3`);
  dots.innerHTML = [1, 2, 3].map((n) => `<i class="${n < index ? "is-full" : n === index ? "is-filling" : ""}"></i>`).join("");
}

function updateSideStrip(index, url) {
  state.shots[index] = url;
  const slot = document.querySelector(`.side-slot[data-slot="${index}"]`);
  if (!slot) return;
  slot.innerHTML = `<img src="${url}" alt="Photo ${index}" />`;
  slot.classList.remove("is-active");
}

// Under the white of the flash the photo goes into its box, so nothing moves across the screen.
async function showPhoto(index, imageUrl) {
  updateSideStrip(index, imageUrl);
  const photo = document.querySelector(`.side-slot[data-slot="${index}"] img`);
  await Promise.race([photo?.decode().catch(() => {}), delay(400)]);
  endFlash();
}

async function showCaptureError(message) {
  const el = document.getElementById("capture-error");
  if (!el) throw new Error(message);
  clearTimers();
  el.hidden = false;
  el.innerHTML = `<p>${escapeHtml(message)}</p><button class="btn" type="button" id="capture-retry">Try again</button><button class="btn btn-secondary" type="button" id="capture-restart">Start over</button>`;
  document.getElementById("capture-restart").onclick = returnToPartyIdle;
  // If this group walks away, the next one must not add to their photos.
  state.resultTimer = 60;
  startResultTimer();
  return new Promise((resolve) => {
    document.getElementById("capture-retry").onclick = () => {
      clearTimers();
      el.hidden = true;
      el.innerHTML = "";
      resolve();
    };
  });
}

async function finalizeSession(sessionId) {
  // The strip is always built, but only drawn while its session is still on screen.
  const left = () => state.sessionId !== sessionId;
  if (!left()) {
    teardownCaptureShell();
    state.partyState = "composing";
    renderParty();
  }
  try {
    const session = await api.finalize(sessionId);
    if (left()) return;
    state.stripUrl = `${window.location.origin}${session.strip_local_url}?t=${Date.now()}`;
    state.qrUrl = session.guest_qr_url || session.r2_strip_url || null;
    state.resultOffline =
      !state.status?.wifi_ssid || state.status?.r2_reachable === false;
    state.partyState = "result";
    state.resultTimer = 120;
    renderParty();
    document.querySelector(".result-screen")?.classList.add("is-revealed");
    startResultTimer();
    if (!session.r2_strip_url) pollUpload();
  } catch (e) {
    if (left()) return;
    // Keep the session: its three photos are saved and the strip can be built again.
    app.innerHTML = `
      <div class="screen result-screen">
        <div class="result-layout">
          <div class="strip-panel hung">${sideStripMarkup()}</div>
          <div class="strip-failed"><p class="error-text">${escapeHtml(e.message)}</p><button class="btn" id="finalize-retry">Try again</button><button class="btn btn-secondary" id="back-idle">Back to start</button></div>
        </div>
      </div>`;
    state.resultTimer = 60; // if this group walks away, their photos must not stay up
    startResultTimer();
    document.getElementById("finalize-retry").onclick = () => {
      clearTimers();
      finalizeSession(sessionId);
    };
    document.getElementById("back-idle").onclick = returnToPartyIdle;
  }
}

async function runPhotoSequence() {
  const { sessionId } = state;
  // The operator can leave guest mode while a photo is being taken.
  const left = () => state.sessionId !== sessionId;
  setActiveSlot(1);
  let pendingShot = startCountdown(photoCountdownSeconds(1), () => captureWithFlash(sessionId, 1));

  for (let i = 1; i <= 3; i += 1) {
    while (true) {
      if (left()) return;
      try {
        await pendingShot;
        if (left()) break;
        const photoUrl = `${api.photoUrl(sessionId, i)}?filtered=true&t=${Date.now()}`;
        await showPhoto(i, photoUrl);
        if (left()) break;
        if (i < 3) {
          setActiveSlot(i + 1);
          pendingShot = startCountdown(photoCountdownSeconds(i + 1), () => captureWithFlash(sessionId, i + 1));
        }
        break;
      } catch (e) {
        if (left() || e?.name === "AbortError") return;
        await showCaptureError(e.message);
        // An <img> gives no error when a stream that was playing drops, so always reopen it.
        startPreviewStream();
        setActiveSlot(i);
        pendingShot = startCountdown(photoCountdownSeconds(i), () => captureWithFlash(sessionId, i));
      }
    }
  }
  await finalizeSession(sessionId);
}

async function startSession() {
  // Re-entrancy guard: a double-tap on the touchscreen would otherwise create
  // two sessions and run two capture loops fighting over the one countdown.
  // Flip state synchronously (before the first await) so the second tap bails.
  if (state.partyState !== "idle") return;
  state.partyState = "starting";
  // The light fills the screen while the session is made; the live picture then appears out of it.
  document.getElementById("party-tap").classList.add("is-rising");
  document.getElementById("flash-overlay").classList.add("is-flood");
  try {
    const [session] = await Promise.all([api.startSession(state.activeEvent.id), delay(330)]);
    if (state.partyState === "idle") return; // the operator left meanwhile
    state.sessionId = session.id;
    mountCaptureShell();
    await runPhotoSequence();
  } catch (e) {
    if (state.partyState === "idle") return;
    teardownCaptureShell();
    state.partyState = "idle";
    app.innerHTML = `<div class="screen centered"><p class="error-text">${escapeHtml(e.message)}</p><button class="btn" id="retry">Try again</button></div>`;
    document.getElementById("retry").onclick = () => {
      state.partyState = "idle";
      render();
    };
  }
}

function pollUpload() {
  const { sessionId } = state;
  let failures = 0;
  let checking = false;
  const stop = () => {
    if (state.pollInterval) clearInterval(state.pollInterval);
    state.pollInterval = null;
  };
  const check = async () => {
    if (checking) return;
    checking = true;
    try {
      const [session, status] = await Promise.all([
        api.getSession(sessionId),
        api.status(),
      ]);
      // The guest or the operator may have left the result screen while this was in flight.
      if (state.sessionId !== sessionId || state.view !== "party") return;
      state.status = status;
      failures = 0;
      if (session.r2_strip_url) {
        state.qrUrl = session.guest_qr_url || session.r2_strip_url;
        stop();
        renderParty();
        return;
      }
      const offline = !status.wifi_ssid || status.r2_reachable === false;
      if (offline !== state.resultOffline) {
        state.resultOffline = offline;
        renderParty();
      }
    } catch (e) {
      // Offline venue: don't flood the console for the whole result window.
      // Give up after a few tries — the backend upload rescan will finish it,
      // and the guest already has the on-screen strip.
      failures += 1;
      if (failures >= 5) stop();
    } finally {
      checking = false;
    }
  };
  check();
  state.pollInterval = setInterval(check, 1000);
}

function startResultTimer() {
  if (state.resultInterval) clearInterval(state.resultInterval);
  state.resultInterval = setInterval(() => {
    state.resultTimer -= 1;
    const el = document.getElementById("result-timer");
    if (el) el.textContent = formatResultCountdown(state.resultTimer);
    if (state.resultTimer <= 0) {
      clearInterval(state.resultInterval);
      state.resultInterval = null;
      returnToPartyIdle();
    }
  }, 1000);
}

// Liveness heartbeat: the engine's kiosk watchdog (appliance only) restarts
// Chromium when these stop — a crashed renderer is a permanent blank screen in
// --app kiosk mode and this ping is the only way anything can notice. Plain
// fetch, no JSON, errors ignored (engine restarts are covered by its own retry).
setInterval(() => {
  fetch("/api/kiosk/heartbeat", { method: "POST" }).catch(() => {});
}, 5000);

bootstrap().catch(console.error);
