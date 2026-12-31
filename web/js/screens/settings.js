const PHOTO_LOOKS = [
  ["clean", "Clean"],
  ["soft", "Soft"],
  ["warm", "Warm"],
  ["mono", "Mono"],
  ["bold", "Bold"],
];

const MINUS_ICON = '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M5 12h14"/></svg>';
const PLUS_ICON = '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>';

const PREVIEW_FREEZE_MS = 700;
let pendingPatch = {};
let settingsTimer = null;
let lastInteraction = 0;

export async function waitForRestartCycle({
  checkStatus,
  wait = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds)),
  startChecks = 25,
  returnChecks = 90,
}) {
  // A successful status response only proves Piccie is still online. Require an
  // observed outage before treating a later response as a completed restart.
  for (let attempt = 0; attempt < startChecks; attempt += 1) {
    await wait(1000);
    try {
      await checkStatus();
    } catch (_) {
      for (let returnAttempt = 0; returnAttempt < returnChecks; returnAttempt += 1) {
        await wait(2000);
        try {
          await checkStatus();
          return;
        } catch (_) {
          // Expected while Linux, the engine and Wi-Fi are coming back.
        }
      }
      throw new Error("Piccie did not come back online after restarting.");
    }
  }
  throw new Error("Piccie did not begin restarting. Nothing was changed.");
}

async function showRestart(app, api, render, escapeHtml) {
  // Nothing opened now would survive the restart.
  document.getElementById("rail").hidden = true;
  document.getElementById("booth-frame").classList.remove("has-rail");
  app.innerHTML = `<div class="screen centered"><div class="spinner"></div><h1>Restarting Piccie</h1><p>This can take a minute.</p></div>`;
  try {
    await waitForRestartCycle({ checkStatus: () => api.status() });
    location.reload();
  } catch (error) {
    app.innerHTML = `
      <div class="screen centered">
        <h1>Restart unsuccessful</h1>
        <p class="error-text">${escapeHtml(error.message)}</p>
        <button class="btn" id="restart-return" type="button">Return to settings</button>
      </div>`;
    document.getElementById("restart-return").onclick = () => render();
  }
}

function titleCaseOption(value) {
  return String(value).replace(/_/g, " ").replace(/\b\w/g, (character) => character.toUpperCase());
}

function formatValue(key, value) {
  const number = Number(value);
  if (key === "filter_strength") return `${Math.round(number * 100)}%`;
  if (key === "exposure_value") return `${number >= 0 ? "+" : ""}${number.toFixed(1)}`;
  return number.toFixed(1);
}

function slider({ id, label, key, value, min, max, step = 0.1, rowId = "", hidden = false }) {
  return `<div class="set-slider${hidden ? " hidden" : ""}"${rowId ? ` id="${rowId}"` : ""}>
    <label class="set-label" for="${id}">${label}</label>
    <output id="${id}-out" class="set-val">${formatValue(key, value)}</output>
    <span class="set-control">
      <button type="button" class="set-step" data-target="${id}" data-delta="-${step}" aria-label="Decrease ${label}">${MINUS_ICON}</button>
      <input type="range" id="${id}" data-key="${key}" min="${min}" max="${max}" step="${step}" value="${value}" />
      <button type="button" class="set-step" data-target="${id}" data-delta="${step}" aria-label="Increase ${label}">${PLUS_ICON}</button>
    </span>
  </div>`;
}

function toggle({ id, label, key, checked }) {
  return `<label class="set-toggle">
    <span class="set-label">${label}</span>
    <input type="checkbox" id="${id}" data-key="${key}" ${checked ? "checked" : ""} />
    <span class="set-switch" aria-hidden="true"></span>
  </label>`;
}

function select({ id, label, key, value, options }) {
  return `<label class="set-select">
    <span class="set-label">${label}</span>
    <select id="${id}" data-key="${key}">
      ${options.map((option) => `<option value="${option}"${option === value ? " selected" : ""}>${titleCaseOption(option)}</option>`).join("")}
    </select>
  </label>`;
}

function lookButtons(selected) {
  return `<div class="segments" role="group" aria-label="Photo look">${PHOTO_LOOKS.map(([name, label]) => `
    <button class="look-card${name === selected ? " active" : ""}" type="button" data-look="${name}" aria-pressed="${name === selected}">${label}</button>`).join("")}</div>`;
}

// What the update panel says and offers for each step of an update.
export function updatePanelState(update) {
  const version = `Piccie v${update.version || update.latest}`;
  switch (update.phase) {
    case "downloading":
      return { text: `Downloading ${version}. You can leave this page. Keep the booth plugged in.`, progress: update.progress };
    case "checking":
      return { text: `Checking ${version}. Keep the booth plugged in.`, progress: update.progress };
    case "ready":
      return { text: `${version} is downloaded. Restart the booth to start using it.`, action: "restart", label: "Restart now" };
    case "restarting":
      return { text: "Restarting. The booth checks the new version for a few minutes and goes back by itself if anything is wrong." };
    default: {
      const text = update.error || update.message;
      if (!update.available) return { text: text || "Piccie is up to date.", action: "check", label: "Check for updates" };
      const offer = `Piccie v${update.latest} is available (${update.size_mb} MB).`;
      return { text: text ? `${text} ${offer}` : offer, action: "start", label: "Install update" };
    }
  }
}

function startPreview() {
  const canvas = document.getElementById("settings-preview");
  if (!canvas?.getContext) return;
  const context = canvas.getContext("2d");
  const interacting = () => Date.now() - lastInteraction < PREVIEW_FREEZE_MS;

  const drawCover = (bitmap) => {
    const width = canvas.clientWidth || 320;
    const height = canvas.clientHeight || 240;
    if (canvas.width !== width) canvas.width = width;
    if (canvas.height !== height) canvas.height = height;
    const scale = Math.max(width / bitmap.width, height / bitmap.height);
    const drawnWidth = bitmap.width * scale;
    const drawnHeight = bitmap.height * scale;
    context.drawImage(bitmap, (width - drawnWidth) / 2, (height - drawnHeight) / 2, drawnWidth, drawnHeight);
  };

  const poll = () => {
    if (document.getElementById("settings-preview") !== canvas) return;
    if (interacting() || !canvas.offsetParent) { // offsetParent: null while another tab is open
      setTimeout(poll, 200);
      return;
    }
    const next = new Image();
    next.onload = () => {
      if (document.getElementById("settings-preview") !== canvas) return;
      if (!interacting()) {
        try {
          drawCover(next);
        } catch (_) {
          // A transient sizing race is harmless; the next poll redraws.
        }
      }
      // The request long-polls for one newly produced frame, so the backend's
      // FPS clock provides pacing. Keep only a small decode/paint breather.
      setTimeout(poll, 20);
    };
    next.onerror = () => {
      if (document.getElementById("settings-preview") === canvas) setTimeout(poll, 500);
    };
    next.src = `/api/camera/frame?t=${Date.now()}`;
  };
  poll();
}

export async function renderSettingsScreen({ app, state, render, api, escapeHtml, showConfirm }) {
  const queueUpdate = (key, value) => {
    lastInteraction = Date.now();
    pendingPatch[key] = value;
    clearTimeout(settingsTimer);
    settingsTimer = setTimeout(async () => {
      const patch = pendingPatch;
      pendingPatch = {};
      if (!Object.keys(patch).length) return;
      try {
        await api.updateCameraSettings(patch);
      } catch (error) {
        console.warn("Camera settings update failed:", error.message);
      }
    }, 140);
  };

  app.innerHTML = `<div class="screen centered"><div class="spinner"></div></div>`;
  const loading = app.firstElementChild; // gone once the operator opens something else
  let data;
  try {
    data = await api.getCameraSettings();
  } catch (error) {
    if (!loading.isConnected) return;
    app.innerHTML = `
      <div class="screen settings-screen">
        <header class="screen-head"><h1>Settings</h1></header>
        <div class="settings-tab"><p class="error-text">${escapeHtml(error.message)}</p></div>
      </div>`;
    return;
  }
  const [performance, access] = await Promise.all([
    api.getPerformanceSettings().catch((error) => ({ error: error.message })),
    api.getAccessSettings().catch((error) => ({ error: error.message })),
  ]);
  if (!loading.isConnected) return;

  const settings = data.settings;
  const options = data.options || {};
  const cameraAvailable = data.camera_available !== false;
  const performanceDevices = performance.devices || [];
  const selectedDevice = performance.selected_device || "pi4";
  const selectedMode = performance.mode === "performance" ? "performance" : "standard";
  const detectedOption = performanceDevices.find((device) => device.id === performance.detected_device);
  const detectedLabel = detectedOption
    ? `${detectedOption.label}${performance.detected_memory_gb ? ` · ${performance.detected_memory_gb} GB` : ""}`
    : "No supported Raspberry Pi detected";
  const performancePanel = performance.error
    ? `<p class="error-text">${escapeHtml(performance.error)}</p>`
    : `<div class="settings-text performance-panel" data-detected-device="${escapeHtml(performance.detected_device || "")}" data-current-device="${escapeHtml(selectedDevice)}" data-current-mode="${selectedMode}" data-can-apply="${performance.can_apply ? "true" : "false"}">
        <div>
          <label class="field">
            <span>Device</span>
            <select id="performance-device">
              ${performanceDevices.map((device) => `<option value="${escapeHtml(device.id)}" data-performance-available="${device.performance_available ? "true" : "false"}" data-detail="${escapeHtml(device.performance_detail)}"${device.id === selectedDevice ? " selected" : ""}>${escapeHtml(device.label)}</option>`).join("")}
            </select>
          </label>
          <p>Detected: ${escapeHtml(detectedLabel)}</p>
          <div class="segments" role="group" aria-label="Performance mode">
            <button type="button" class="performance-option${selectedMode === "standard" ? " active" : ""}" data-performance-mode="standard" aria-pressed="${selectedMode === "standard"}">Standard</button>
            <button type="button" class="performance-option${selectedMode === "performance" ? " active" : ""}" data-performance-mode="performance" aria-pressed="${selectedMode === "performance"}">Performance</button>
          </div>
          <p id="performance-detail"></p>
        </div>
        <div>
          <div class="performance-warning" id="performance-warning">
            <strong>Overclocking can reduce stability.</strong>
            <span>Use active cooling and a reliable power supply. Run Piccie for at least one hour and complete several test sessions before using it at an event.</span>
            <label><input type="checkbox" id="performance-ack" /> I understand that performance mode can cause overheating, crashes or data loss.</label>
          </div>
          <p id="performance-status" role="status"></p>
          <button type="button" class="btn" id="performance-apply">Apply & restart</button>
        </div>
      </div>`;
  const accessPanel = access.error
    ? `<p class="error-text">${escapeHtml(access.error)}</p>`
    : `<div class="access-settings-panel">
        <form class="access-form" id="operator-pin-form" autocomplete="off">
          <h2>Operator access</h2>
          <p>Change the PIN used to open the menu and settings.</p>
          <div class="field-pair">
          <label class="field">
            <span>New PIN</span>
            <input class="pin-input" id="new-operator-pin" type="text" inputmode="numeric" data-osk-layout="pin" pattern="[0-9]{4}" minlength="4" maxlength="4" autocomplete="off" autocapitalize="none" spellcheck="false" data-1p-ignore="true" data-lpignore="true" required />
          </label>
          <label class="field">
            <span>Confirm PIN</span>
            <input class="pin-input" id="confirm-operator-pin" type="text" inputmode="numeric" data-osk-layout="pin" pattern="[0-9]{4}" minlength="4" maxlength="4" autocomplete="off" autocapitalize="none" spellcheck="false" data-1p-ignore="true" data-lpignore="true" required />
          </label>
          </div>
          <button class="btn btn-secondary" id="operator-pin-save" type="submit">Save PIN</button>
          <p id="operator-pin-status" role="status"></p>
        </form>
        <div class="access-form">
          <h2>Cloud and remote access</h2>
          <p>Change cloud storage, the custom domain or the SSH key from a phone or computer on the same Wi-Fi.</p>
          <button class="btn btn-secondary" id="setup-link-open" type="button">Open on phone or computer</button>
          <p id="setup-link-status" role="status"></p>
        </div>
      </div>`;
  const appVersion = escapeHtml(state.status?.version || "Unknown");
  const buildId = escapeHtml(state.status?.build || "Unknown");
  const versionPanel = `<div class="settings-text">
  <div class="version-panel">
    <strong>Piccie v${appVersion}</strong>
    <span>Build ${buildId}</span>
  </div>
  <div class="access-form hidden" id="update-panel">
    <p id="update-text" role="status"></p>
    <div class="share-progress" id="update-progress" role="progressbar" aria-labelledby="update-text" aria-valuemin="0" aria-valuemax="100"><div></div></div>
    <button class="btn" id="update-action" type="button"></button>
  </div></div>`;
  const pictureControls = [
    lookButtons(settings.filter_name),
    slider({ id: "set-filter-strength", label: "Strength", key: "filter_strength", value: settings.filter_strength, min: 0, max: 1, step: 0.05 }),
    slider({ id: "set-ev", label: "Light", key: "exposure_value", value: settings.exposure_value, min: -2, max: 2, step: 0.1 }),
    select({ id: "set-awb", label: "White balance", key: "awb_mode", value: settings.awb_mode, options: options.awb_mode || ["auto", "indoor", "daylight"] }),
    toggle({ id: "set-af", label: "Continuous autofocus", key: "af_continuous", checked: settings.af_continuous }),
    slider({ id: "set-lens", label: "Manual focus", key: "lens_position", value: settings.lens_position, min: 0, max: 10, step: 0.1, rowId: "row-lens", hidden: settings.af_continuous }),
  ];
  const tabs = [
    ["picture", "Picture", `<div class="settings-preview-col">
        <div class="settings-preview-frame">
          ${cameraAvailable
            ? `<canvas id="settings-preview" class="settings-preview-img" aria-label="Live camera preview"></canvas>`
            : `<p>Camera unavailable</p>`}
        </div>
        <button class="btn btn-quiet" type="button" id="settings-reset">Reset picture settings</button>
      </div>
      <div class="settings-controls drag-scroll">${pictureControls.join("")}</div>`],
    ["performance", "Performance", performancePanel],
    ["access", "Access", accessPanel],
    ["about", "About", versionPanel],
  ];

  app.innerHTML = `
    <div class="screen settings-screen">
      <header class="screen-head">
        <h1>Settings</h1>
        <div class="tabs push" role="tablist" aria-label="Settings">
          ${tabs.map(([name, label], index) => `<button type="button" role="tab" id="tab-${name}" aria-controls="panel-${name}" aria-selected="${!index}">${label}</button>`).join("")}
        </div>
      </header>
      ${tabs.map(([name, , body], index) => `<section class="settings-tab is-${name}${name === "picture" ? "" : " drag-scroll"}" role="tabpanel" id="panel-${name}" aria-labelledby="tab-${name}"${index ? " hidden" : ""}>${body}</section>`).join("")}
    </div>`;

  const openTab = (name) => tabs.forEach(([other]) => {
    document.getElementById(`tab-${other}`).setAttribute("aria-selected", other === name);
    document.getElementById(`panel-${other}`).hidden = other !== name;
  });
  tabs.forEach(([name]) => { document.getElementById(`tab-${name}`).onclick = () => openTab(name); });
  if (cameraAvailable) startPreview();
  document.getElementById("settings-reset").onclick = async () => {
    try {
      await api.resetCameraSettings();
      if (state.view !== "settings") return;
      renderSettingsScreen({ app, state, render, api, escapeHtml, showConfirm });
    } catch (error) {
      showConfirm({ title: "Could not reset the camera", message: error.message, confirmLabel: "OK", cancelLabel: null });
    }
  };

  const controls = app.querySelector(".settings-controls");
  controls.querySelectorAll('input[type="range"]').forEach((input) => {
    input.addEventListener("input", () => {
      const value = parseFloat(input.value);
      const output = document.getElementById(`${input.id}-out`);
      if (output) output.textContent = formatValue(input.dataset.key, value);
      queueUpdate(input.dataset.key, value);
    });
  });
  controls.querySelectorAll('input[type="checkbox"][data-key]').forEach((input) => {
    input.addEventListener("change", () => {
      queueUpdate(input.dataset.key, input.checked);
      if (input.dataset.key === "af_continuous") {
        document.getElementById("row-lens")?.classList.toggle("hidden", input.checked);
      }
    });
  });
  controls.querySelectorAll("select[data-key]").forEach((input) => {
    input.addEventListener("change", () => queueUpdate(input.dataset.key, input.value));
  });
  controls.querySelectorAll(".set-step").forEach((button) => {
    button.addEventListener("click", () => {
      const input = document.getElementById(button.dataset.target);
      if (!input) return;
      const min = parseFloat(input.min);
      const max = parseFloat(input.max);
      const step = parseFloat(input.step);
      let value = parseFloat(input.value) + parseFloat(button.dataset.delta);
      value = Math.round(value / step) * step;
      value = Math.min(max, Math.max(min, value));
      input.value = value;
      const output = document.getElementById(`${input.id}-out`);
      if (output) output.textContent = formatValue(input.dataset.key, value);
      queueUpdate(input.dataset.key, value);
    });
  });
  controls.querySelectorAll(".look-card").forEach((card) => {
    card.addEventListener("click", () => {
      controls.querySelectorAll(".look-card").forEach((item) => {
        const active = item === card;
        item.classList.toggle("active", active);
        item.setAttribute("aria-pressed", active);
      });
      queueUpdate("filter_name", card.dataset.look);
    });
  });

  const pinForm = document.getElementById("operator-pin-form");
  pinForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const pin = document.getElementById("new-operator-pin").value;
    const confirmation = document.getElementById("confirm-operator-pin").value;
    const button = document.getElementById("operator-pin-save");
    const status = document.getElementById("operator-pin-status");
    status.classList.remove("error-text");
    if (!/^\d{4}$/.test(pin)) {
      status.textContent = "Use exactly 4 digits.";
      status.classList.add("error-text");
      return;
    }
    if (pin !== confirmation) {
      status.textContent = "The PINs do not match.";
      status.classList.add("error-text");
      return;
    }
    button.disabled = true;
    try {
      await api.updateOperatorPin(pin);
      pinForm.reset();
      status.textContent = "Operator PIN updated.";
    } catch (error) {
      status.textContent = error.message;
      status.classList.add("error-text");
    } finally {
      button.disabled = false;
    }
  });

  document.getElementById("setup-link-open")?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    const status = document.getElementById("setup-link-status");
    button.disabled = true;
    status.textContent = "";
    let link;
    try {
      link = await api.createSetupLink();
    } catch (error) {
      status.textContent = error.message;
      status.classList.add("error-text");
      return;
    } finally {
      button.disabled = false;
    }
    const overlay = document.createElement("div");
    overlay.className = "confirm-overlay";
    overlay.innerHTML = `<section class="wide-panel template-pair-panel" role="dialog" aria-modal="true" aria-labelledby="setup-link-title">
      <div class="template-pair-copy"><h2 id="setup-link-title">Continue on your phone or computer</h2><p>Use the same Wi-Fi as the booth, and only a Wi-Fi you trust. The link stops working when you close this.</p><code>${escapeHtml(link.url)}</code><p>Setup code</p><strong class="setup-code">${escapeHtml(link.code)}</strong></div>
      <img src="/api/qr?data=${encodeURIComponent(link.link)}" alt="QR code to open booth settings" />
      <button class="btn" type="button">Done</button>
    </section>`;
    overlay.querySelector("button").onclick = async () => {
      overlay.remove();
      await api.revokeSetupLink().catch(() => {});
    };
    document.getElementById("booth-frame").appendChild(overlay);
  });

  const updatePanel = document.getElementById("update-panel");
  let updating = false;
  let nextLook;
  const showUpdate = async (check = false) => {
    const update = await api.getSystemUpdate(check).catch((error) => ({ supported: true, error: error.message }));
    if (!updatePanel.isConnected) return;
    // Only an installed booth can update itself, not a computer running Piccie.
    updatePanel.classList.toggle("hidden", !update.supported);
    if (!update.supported) return;
    const { text, progress, action, label } = updatePanelState(update);
    document.getElementById("update-text").textContent = text;
    const bar = document.getElementById("update-progress");
    bar.classList.toggle("hidden", progress === undefined);
    bar.setAttribute("aria-valuenow", progress || 0);
    bar.firstElementChild.style.transform = `scaleX(${(progress || 0) / 100})`;
    const button = document.getElementById("update-action");
    button.classList.toggle("hidden", !action);
    button.disabled = false;
    button.textContent = label || "";
    button.onclick = async () => {
      if (action === "start" && !(await showConfirm({
        title: `Install Piccie v${update.latest}?`,
        message: "The booth downloads the update and restarts by itself, unless an event is open then. Allow about 20 minutes and keep it plugged in. Photos, events and settings stay.",
        confirmLabel: "Install update",
      }))) return;
      button.disabled = true;
      if (action !== "check") {
        try {
          await api.runSystemUpdate(action);
          updating = true;
        } catch (error) {
          document.getElementById("update-text").textContent = error.message;
          button.disabled = false;
          return;
        }
      }
      if (action === "restart") showRestart(app, api, render, escapeHtml);
      else showUpdate(action === "check");
    };
    // A failed request has no "current". Keep asking only while an update runs, with one timer:
    // without internet each look takes the booth up to 40 seconds.
    if (update.current) updating = !action;
    clearTimeout(nextLook);
    if (updating) nextLook = setTimeout(showUpdate, 3000);
  };
  showUpdate();

  const performanceElement = document.querySelector(".performance-panel");
  if (performanceElement) {
    const deviceSelect = document.getElementById("performance-device");
    const modeButtons = [...performanceElement.querySelectorAll(".performance-option")];
    const warning = document.getElementById("performance-warning");
    const acknowledge = document.getElementById("performance-ack");
    const detail = document.getElementById("performance-detail");
    const status = document.getElementById("performance-status");
    const apply = document.getElementById("performance-apply");
    let mode = selectedMode;

    const refreshPerformance = () => {
      const option = deviceSelect.selectedOptions[0];
      const available = option?.dataset.performanceAvailable === "true";
      if (mode === "performance" && !available) mode = "standard";
      modeButtons.forEach((button) => {
        const active = button.dataset.performanceMode === mode;
        button.classList.toggle("active", active);
        button.setAttribute("aria-pressed", String(active));
        button.disabled = button.dataset.performanceMode === "performance" && !available;
      });
      detail.textContent = option?.dataset.detail || "";

      const selected = deviceSelect.value;
      const detected = performanceElement.dataset.detectedDevice;
      const unchanged = selected === performanceElement.dataset.currentDevice
        && mode === performanceElement.dataset.currentMode;
      // The warning guards turning performance on; once it's on there is nothing to agree to.
      warning.hidden = mode !== "performance" || unchanged;
      let message = "A restart is required to change this setting.";
      let blocked = performanceElement.dataset.canApply !== "true";
      if (!detected) message = "Open this page on Piccie to apply hardware settings.";
      else if (selected !== detected) {
        message = "Select the Raspberry Pi detected above.";
        blocked = true;
      } else if (unchanged) message = "This mode is already selected.";
      status.textContent = message;
      status.classList.remove("error-text");
      apply.disabled = blocked || unchanged || (mode === "performance" && !acknowledge.checked);
    };

    deviceSelect.addEventListener("change", refreshPerformance);
    acknowledge.addEventListener("change", refreshPerformance);
    modeButtons.forEach((button) => {
      button.addEventListener("click", () => {
        if (button.disabled) return;
        mode = button.dataset.performanceMode;
        refreshPerformance();
      });
    });
    apply.addEventListener("click", async () => {
      const enabling = mode === "performance";
      const confirmed = await showConfirm({
        title: enabling ? "Enable performance mode?" : "Return to standard mode?",
        message: enabling
          ? "Piccie will restart. Active cooling is strongly recommended. Test the booth for at least one hour before relying on it at an event."
          : "Piccie will remove its performance profile and restart.",
        confirmLabel: "Apply & restart",
      });
      if (!confirmed) return;
      apply.disabled = true;
      apply.textContent = "Applying…";
      try {
        await api.updatePerformanceSettings({
          device: deviceSelect.value,
          mode,
          warning_acknowledged: enabling && acknowledge.checked,
        });
        await showRestart(app, api, render, escapeHtml);
      } catch (error) {
        apply.textContent = "Apply & restart";
        refreshPerformance();
        status.textContent = error.message;
        status.classList.add("error-text");
      }
    });
    refreshPerformance();
  }
}
