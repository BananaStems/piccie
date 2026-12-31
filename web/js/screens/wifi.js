export const BACK_ICON = '<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M19 12H5m6-6-6 6 6 6"/></svg>';
const PLUS_ICON = '<svg viewBox="0 0 24 24" width="24" height="24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>';

// The network list, also used by first setup.
export function networkRows(networks, hiddenId, escapeHtml) {
  const weak = (on) => (on ? "" : ' class="weak"');
  return `${networks.map((network, index) => `
    <button class="network" type="button" data-network="${index}">
      <svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" role="img" aria-label="Signal ${network.signal ?? "unknown"}">
        <path${weak(network.signal == null || network.signal >= 70)} d="M2.5 9.5a14 14 0 0 1 19 0"/><path${weak(network.signal == null || network.signal >= 40)} d="M5.8 13.2a9 9 0 0 1 12.4 0"/><path d="M9.1 16.8a4.2 4.2 0 0 1 5.8 0"/><path d="M12 20h.01"/>
      </svg>
      <span>${escapeHtml(network.ssid)}</span>
      ${network.connected ? "<em>Connected</em>" : ""}
    </button>`).join("")}
    <button class="network" type="button" id="${hiddenId}">${PLUS_ICON}<span>Join a hidden network</span></button>`;
}

export function renderWifiScreen({ app, state, api, escapeHtml, closeOnScreenKeyboard, returnFromWifi, showRail }) {
  const loadNetworks = async () => {
    const listEl = document.getElementById("wifi-list");
    if (!listEl) return;
    listEl.innerHTML = `<div class="spinner"></div>`;
    state.status = await api.status().catch(() => state.status);
    if (document.getElementById("wifi-list") !== listEl) return;
    document.getElementById("wifi-note").innerHTML = noteMarkup();
    showRail();
    try {
      state.wifiNetworks = await api.listWifiNetworks();
      listEl.innerHTML = `${state.wifiNetworks.length ? "" : `<p class="quiet">No visible networks found</p>`}${networkRows(state.wifiNetworks, "wifi-hidden-network", escapeHtml)}`;
      listEl.querySelectorAll("[data-network]").forEach((item) => {
        item.onclick = () => showConnect(state.wifiNetworks[Number(item.dataset.network)]?.ssid);
      });
      document.getElementById("wifi-hidden-network").onclick = () => showConnect("", true);
      markChosen();
    } catch (error) {
      listEl.innerHTML = `<p class="error-text">${escapeHtml(error.message)}</p>`;
    }
  };

  const hideConnect = () => {
    state.wifiSelected = null;
    const panel = document.getElementById("wifi-connect");
    if (panel) panel.hidden = true;
    document.getElementById("wifi-note").hidden = false;
    markChosen();
    closeOnScreenKeyboard();
  };

  const markChosen = () => document.getElementById("wifi-list")?.querySelectorAll("[data-network]").forEach((item) => {
    item.classList.toggle("is-chosen", state.wifiSelected === state.wifiNetworks[Number(item.dataset.network)]?.ssid);
  });

  const showConnect = (ssid, hidden = false) => {
    if (!ssid && !hidden) return;
    state.wifiSelected = ssid;
    state.wifiHidden = hidden;
    const panel = document.getElementById("wifi-connect");
    if (!panel) return;
    const label = document.getElementById("wifi-ssid-label");
    const hiddenInput = document.getElementById("wifi-hidden-ssid");
    label.textContent = ssid;
    label.hidden = hidden;
    hiddenInput.hidden = !hidden;
    hiddenInput.value = "";
    const message = document.getElementById("wifi-msg");
    message.textContent = "";
    message.className = "wifi-msg";
    const password = document.getElementById("wifi-pw");
    password.value = "";
    password.classList.remove("is-visible");
    document.getElementById("wifi-pw-toggle").textContent = "Show";
    document.getElementById("wifi-connect-btn").disabled = false;
    panel.hidden = false;
    document.getElementById("wifi-note").hidden = true;
    markChosen();
    (hidden ? hiddenInput : password).focus();
  };

  const connect = async () => {
    const ssid = state.wifiHidden
      ? document.getElementById("wifi-hidden-ssid").value.trim()
      : state.wifiSelected;
    if (!ssid) return;
    const password = document.getElementById("wifi-pw").value;
    const message = document.getElementById("wifi-msg");
    const button = document.getElementById("wifi-connect-btn");
    message.className = "wifi-msg";
    message.textContent = `Connecting to ${ssid}...`;
    button.disabled = true;
    closeOnScreenKeyboard();
    try {
      const result = await api.connectWifi(ssid, password || null, state.wifiHidden);
      state.status = await api.status();
      showRail();
      message.className = result.warning ? "wifi-msg error" : "wifi-msg success";
      message.textContent = result.warning
        ? `Connected to ${ssid}, but guest delivery is unavailable: ${result.warning}`
        : `Connected to ${ssid}. Guest delivery verified.`;
      if (result.warning) {
        button.disabled = false;
        loadNetworks();
      } else {
        setTimeout(() => {
          if (message.isConnected) returnFromWifi();
        }, 900);
      }
    } catch (error) {
      message.className = "wifi-msg error";
      message.textContent = error.message;
      button.disabled = false;
    }
  };

  const noteMarkup = () => {
    const { wifi_ssid: current, r2_reachable: online } = state.status || {};
    return `<h2>${current ? escapeHtml(current) : "Not connected"}</h2>
      <p>${!current
        ? "Choose a network. Guests can download their photos only while the booth is online."
        : online === false
          ? "Connected, but guest downloads are not working. Check that this network has internet."
          : "Connected. Guests can download their photos."}</p>`;
  };
  app.innerHTML = `
    <div class="screen wifi-screen">
      <header class="screen-head">
        ${state.wifiReturnView ? `<button class="icon-btn" type="button" id="wifi-back" aria-label="Back to the photo strip">${BACK_ICON}</button>` : ""}
        <h1>Wi-Fi</h1>
        <button class="btn btn-secondary push" type="button" id="wifi-refresh">Refresh</button>
      </header>
      <div class="wifi-body">
        <div class="network-list drag-scroll" id="wifi-list"><div class="spinner"></div></div>
        <div class="wifi-note" id="wifi-note">${noteMarkup()}</div>
        <div class="wifi-connect" id="wifi-connect" hidden>
          <h2 id="wifi-ssid-label"></h2>
          <input id="wifi-hidden-ssid" type="text" aria-label="Network name"
            inputmode="none" autocomplete="off" placeholder="Hidden network name" hidden />
          <div class="password-field">
            <input class="masked-secret" id="wifi-pw" type="text"
              inputmode="none" autocomplete="off" autocapitalize="none" spellcheck="false"
              data-1p-ignore="true" data-lpignore="true" placeholder="Password" aria-label="Wi-Fi password" />
            <button class="btn btn-secondary password-toggle" type="button" id="wifi-pw-toggle">Show</button>
          </div>
          <div class="form-actions">
            <button class="btn btn-secondary" type="button" id="wifi-cancel-btn">Cancel</button>
            <button class="btn" type="button" id="wifi-connect-btn">Connect</button>
          </div>
          <p id="wifi-msg" class="wifi-msg" role="status"></p>
        </div>
      </div>
    </div>`;

  document.getElementById("wifi-back")?.addEventListener("click", returnFromWifi);
  document.getElementById("wifi-refresh").onclick = loadNetworks;
  document.getElementById("wifi-cancel-btn").onclick = hideConnect;
  document.getElementById("wifi-connect-btn").onclick = connect;
  const password = document.getElementById("wifi-pw");
  const toggle = document.getElementById("wifi-pw-toggle");
  toggle.onpointerdown = (event) => event.preventDefault();
  toggle.onclick = () => {
    const visible = password.classList.toggle("is-visible");
    toggle.textContent = visible ? "Hide" : "Show";
  };
  loadNetworks();
}
