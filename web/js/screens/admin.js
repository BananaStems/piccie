import { BACK_ICON } from "./wifi.js";

const icon = (path, size = 20) => `<svg viewBox="0 0 24 24" width="${size}" height="${size}" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${path}</svg>`;
const PLUS_ICON = icon('<path d="M12 5v14M5 12h14"/>', 22);
const WARNING_ICON = icon('<path d="M12 4 2.8 19.5h18.4Z"/><path d="M12 10.5v4M12 17h.01"/>');
const ONLINE_ICON = icon('<circle cx="12" cy="12" r="8.5"/><path d="m8.5 12.2 2.4 2.4 4.6-5"/>');

// Next event first, then the ones that have ended, latest first.
const byDate = (a, b) => a.concluded - b.concluded || (a.concluded ? -1 : 1) * a.date.localeCompare(b.date);

const freeSpace = ({ disk_free_mb: mb }) => (mb < 1024 ? `${mb} MB free` : `${Math.round(mb / 1024)} GB free`);

// Worst first, in plain text.
function warnings(status) {
  const list = [];
  if (status?.data_degraded) list.push("Storage fault. Photos and events will be lost after power-off. Check /data.");
  if (status?.event_list_repaired) list.push("The event list was damaged and has been repaired. Some events or strips may be missing. Their photos are still on the card.");
  // In a storage fault the disk is a small RAM disk; deleting events would not help.
  if (status?.disk_low && !status.data_degraded) list.push(`Storage low (${freeSpace(status)}). Delete old events to keep shooting.`);
  if (status?.r2_reachable === false) list.push(`Guests can't download yet: the booth can't reach your cloud storage. Check the Wi-Fi.${status.r2_last_error ? ` Details: ${status.r2_last_error}` : ""}`);
  else if (!status?.wifi_ssid) list.push("No Wi-Fi. Guests can't download their photos until the booth is online.");
  if (status?.upload_failed) list.push(`${status.upload_failed} photo upload${status.upload_failed === 1 ? "" : "s"} failed and will retry automatically.`);
  return list;
}

const warningCount = (list) => `${list.length} warning${list.length === 1 ? "" : "s"}`;

function statusMarkup(status, escapeHtml) {
  const list = warnings(status);
  if (list.length) return `<button class="warning-box${status?.data_degraded ? " is-critical" : ""}" type="button" id="warnings-btn">${WARNING_ICON}${warningCount(list)}. Tap to view</button>`;
  const free = status.disk_free_mb ? ` ${freeSpace(status)}.` : "";
  return `<p class="online-line">${ONLINE_ICON}<span>Online on ${escapeHtml(status.wifi_ssid)}.${free}</span></p>`;
}

export function renderAdminScreen({
  app,
  state,
  render,
  api,
  escapeHtml,
  formatDate,
  promptText,
  showConfirm,
  defaultTemplateIndex,
  templateIndexForId,
  enterParty,
}) {
  const events = [...state.events].sort(byDate);
  const event = events.find((item) => item.id === state.selectedEventId) || events[0];
  const stripCount = (item) => `${item.photo_count} strip${item.photo_count === 1 ? "" : "s"}`;
  // A template edited on a phone keeps its id, so its save time makes the address new.
  const saved = encodeURIComponent(state.templates.find((item) => item.id === event?.template_id)?.created_at || "");
  // An event with photos hangs its latest strip instead of the empty template.
  const stripKey = event && `${event.id}:${event.photo_count}`;
  const latestStrip = state.latestStrips[stripKey];
  app.innerHTML = event ? `
    <div class="screen admin-screen">
      <div class="feature-strip hung${event.concluded ? " is-concluded" : ""}">
        <img id="feature-strip" src="${latestStrip || `${api.previewUrl(event.template_id, event.line1, event.date, event.line2, event.date_separator)}&v=${saved}`}" alt="Strip for ${escapeHtml(event.name)}" draggable="false" />
      </div>
      <section class="feature-copy">
        <h1${event.name.length > 24 ? ' class="is-long"' : ""}>${escapeHtml(event.name)}</h1>
        <p>${escapeHtml(event.line2)}</p>
        <p>${escapeHtml(formatDate(event.date))}</p>
        <p class="quiet">${event.concluded ? `${stripCount(event)}. This event has ended. Edit its end time to launch it again.` : event.photo_count ? stripCount(event) : "No strips yet"}</p>
        <div class="feature-actions">
          <button class="btn event-action event-launch" type="button" data-action="launch" data-id="${event.id}" ${event.concluded ? "disabled" : ""}>${event.concluded ? "Ended" : "Launch"}</button>
          <button class="btn btn-secondary event-action" type="button" data-action="edit" data-id="${event.id}">Edit</button>
          <button class="btn btn-secondary event-action" type="button" data-action="gallery" data-id="${event.id}">Gallery</button>
        </div>
      </section>
      <section class="events">
        <div class="events-head">
          <h2>Events</h2>
          <button class="btn btn-secondary" type="button" id="new-event-btn">${PLUS_ICON}New event</button>
        </div>
        <div class="event-grid drag-scroll" id="event-grid">
          ${events.map((item) => `
            <button class="event-row${item.concluded ? " is-concluded" : ""}" type="button" data-event="${item.id}" aria-pressed="${item.id === event.id}">
              <span><strong>${escapeHtml(item.name)}</strong><span>${escapeHtml(formatDate(item.date))}</span></span>
              <span>${item.concluded ? "Ended" : item.photo_count || ""}</span>
            </button>`).join("")}
        </div>
        ${statusMarkup(state.status, escapeHtml)}
      </section>
    </div>` : `
    <div class="screen admin-screen is-empty">
      <div class="empty-state" id="event-grid">
        <h1>No events yet</h1>
        <p>Give your event a name, a date and a strip design. Then launch it here and hand the booth to your guests.</p>
        <button class="btn" type="button" id="new-event-btn">${PLUS_ICON}New event</button>
      </div>
      ${statusMarkup(state.status, escapeHtml)}
    </div>`;

  document.getElementById("warnings-btn")?.addEventListener("click", () => {
    const items = warnings(state.status);
    showConfirm({ title: warningCount(items), items, critical: state.status?.data_degraded, confirmLabel: "Done", cancelLabel: null });
  });
  // The list keeps its place when another event is picked or the status changes.
  const list = document.getElementById("event-grid");
  list.scrollTop = state.eventListTop || 0;
  list.onscroll = () => { state.eventListTop = list.scrollTop; };
  app.querySelectorAll(".event-row").forEach((row) => {
    row.onclick = () => {
      state.selectedEventId = row.dataset.event;
      render();
    };
  });
  if (event?.photo_count && !latestStrip) {
    const strip = document.getElementById("feature-strip");
    api.listEventSessions(event.id, 1).then(([latest]) => {
      if (!latest?.strip_local_url) return;
      state.latestStrips[stripKey] = latest.strip_local_url;
      if (strip.isConnected) strip.src = latest.strip_local_url;
    }).catch(() => {});
  }
  // A phone can save a template at any time, so the list is read again when it is needed.
  const refreshTemplates = async () => {
    state.templates = await api.listTemplates().catch(() => state.templates);
  };
  document.getElementById("new-event-btn")?.addEventListener("click", async () => {
    const name = await promptText({ title: "Name your event", confirmLabel: "Create" });
    if (!name) return;
    await refreshTemplates();
    if (state.view !== "admin") return; // a slow Edit opened under the prompt: keep its event
    state.editingEvent = {
      id: null,
      name,
      line1: "",
      line2: "",
      date: "",
      ends_at: "",
      date_separator: "/",
      template_id: "",
      photo_count: 0,
    };
    state.templateIndex = defaultTemplateIndex();
    state.view = "edit-event";
    render();
  });

  app.querySelectorAll(".event-action").forEach((button) => {
    button.addEventListener("click", async () => {
      const launching = button.dataset.action === "launch";
      const checking = launching ? showLaunchCheck() : null;
      try {
        const event = await api.getEvent(button.dataset.id);
        state.selectedEventId = event.id;
        if (button.dataset.action === "edit") {
          await refreshTemplates();
          if (state.view !== "admin") return;
          state.editingEvent = event;
          state.templateIndex = templateIndexForId(event.template_id);
          state.view = "edit-event";
        } else if (button.dataset.action === "gallery") {
          const sessions = await api.listEventSessions(event.id);
          if (state.view !== "admin") return;
          state.galleryEvent = event;
          state.gallerySessions = sessions;
          state.selectedGallerySession = state.gallerySessions[0] || null;
          state.galleryScrollTop = 0;
          state.view = "gallery";
        } else {
          await enterParty(event);
          return;
        }
        render();
      } catch (error) {
        showConfirm({
          title: launching ? "Could not launch" : "Could not open the event",
          message: error.message,
          confirmLabel: "OK",
          cancelLabel: null,
        });
      } finally {
        checking?.remove();
      }
    });
  });
}

// Covers the menu, which can redraw itself during the check, so nothing else can be tapped.
function showLaunchCheck() {
  const overlay = document.createElement("div");
  overlay.className = "confirm-overlay";
  overlay.innerHTML = `<section class="confirm-panel" role="status">
    <h2 class="confirm-title">Checking the booth…</h2>
    <p class="confirm-message">Taking a test photo and testing guest downloads. This can take a few minutes on slow Wi-Fi.</p>
  </section>`;
  document.getElementById("booth-frame").appendChild(overlay);
  return overlay;
}

function galleryQrMarkup(session, escapeHtml) {
  if (session?.r2_strip_url) {
    if (!session.guest_qr_url) return `<p>Link expired. Use Download all event strips.</p>`;
    return `<img class="qr-code" src="/api/qr?data=${encodeURIComponent(session.guest_qr_url)}" alt="QR code to download this photo strip" /><p>Scan to download</p>`;
  }
  if (session?.upload_status === "failed" || session?.upload_status === "corrupt") {
    return `<p class="error-text">Upload failed</p><p>${escapeHtml(session.upload_error || "Piccie will retry automatically.")}</p>`;
  }
  return `<p>Upload pending</p>`;
}

export function renderGalleryScreen({ app, state, render, api, escapeHtml, showConfirm }) {
  const event = state.galleryEvent;
  if (!event) {
    state.view = "admin";
    render();
    return;
  }
  const sessions = state.gallerySessions;
  const selected = state.selectedGallerySession;
  app.innerHTML = `
    <div class="screen gallery-screen">
      <header class="screen-head">
        <button class="icon-btn" type="button" id="gallery-back" aria-label="Back to events">${BACK_ICON}</button>
        <h1>${escapeHtml(event.name)}</h1>
        <span class="quiet">${sessions.length} strip${sessions.length === 1 ? "" : "s"}</span>
        <button class="btn push" type="button" id="gallery-share" ${sessions.length ? "" : "hidden"}>Download all event strips</button>
      </header>
      ${sessions.length === 0 ? `<div class="empty-state gallery-empty"><h1>No strips yet</h1><p>Strips appear here as guests take them.</p></div>` : `
        <div class="gallery-body">
          <div class="gallery-grid drag-scroll">
            ${sessions.map((session, index) => `<button class="gallery-thumb${session.id === selected?.id ? " selected" : ""}" type="button" data-session="${session.id}" aria-label="View photo strip ${sessions.length - index}" aria-pressed="${session.id === selected?.id}">
                ${session.photo_local_urls.map((url, photoIndex) => `<img src="${url}?thumb=1" alt="Photo ${photoIndex + 1} from strip ${sessions.length - index}" loading="lazy" decoding="async" draggable="false" />`).join("")}
              </button>`).join("")}
          </div>
          <div class="gallery-detail">
            <div class="gallery-strip-panel">
              <div class="hung"><img id="gallery-strip" src="${selected.strip_local_url}" alt="Selected photo strip" /></div>
              <button class="btn btn-quiet is-danger gallery-delete" type="button" id="gallery-delete">Delete strip</button>
            </div>
            <div class="gallery-qr-panel">${galleryQrMarkup(selected, escapeHtml)}</div>
          </div>
        </div>`}
    </div>`;

  const grid = app.querySelector(".gallery-grid");
  // Any re-render (a delete, for one) keeps the operator's place in a long event.
  if (grid) {
    grid.scrollTop = state.galleryScrollTop || 0;
    grid.addEventListener("scroll", () => { state.galleryScrollTop = grid.scrollTop; }, { passive: true });
  }

  document.getElementById("gallery-back").onclick = () => {
    state.galleryScrollTop = 0;
    state.galleryEvent = null;
    state.gallerySessions = [];
    state.selectedGallerySession = null;
    state.view = "admin";
    render();
  };
  document.getElementById("gallery-share")?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    button.textContent = "Preparing…";
    try {
      // The booth returns the live link at once, or rebuilds one near its 7-day expiry.
      const share = await withShareProgress(() => api.createEventShare(state.galleryEvent.id));
      state.galleryEvent.share_url = share.url;
      const stored = state.events.find((item) => item.id === state.galleryEvent.id);
      if (stored) stored.share_url = share.url;
      showEventShare(share.url);
    } catch (error) {
      showConfirm({ title: "Could not prepare download", message: error.message, confirmLabel: "OK", cancelLabel: null });
    } finally {
      button.disabled = false;
      button.textContent = "Download all event strips";
    }
  });
  app.querySelectorAll(".gallery-thumb").forEach((thumb) => {
    thumb.onclick = () => {
      const next = sessions.find((session) => session.id === thumb.dataset.session);
      if (!next || next.id === state.selectedGallerySession?.id) return;
      state.selectedGallerySession = next;
      app.querySelector(".gallery-thumb.selected")?.classList.remove("selected");
      app.querySelectorAll(".gallery-thumb").forEach((item) => item.setAttribute("aria-pressed", item === thumb));
      thumb.classList.add("selected");
      document.getElementById("gallery-strip").src = next.strip_local_url;
      app.querySelector(".gallery-qr-panel").innerHTML = galleryQrMarkup(next, escapeHtml);
    };
  });
  const deleteButton = document.getElementById("gallery-delete");
  if (deleteButton) {
    deleteButton.onclick = async () => {
      const sessionId = state.selectedGallerySession?.id;
      const sessionIndex = sessions.findIndex((item) => item.id === sessionId);
      if (sessionIndex < 0) return;
      const shared = Boolean(state.galleryEvent.share_url);
      const confirmed = await showConfirm({
        title: "Delete this strip?",
        message: shared
          ? "This permanently removes the strip from Piccie and R2. The existing event gallery link will be disabled until you share the event again."
          : "This permanently removes the strip from Piccie and R2. This cannot be undone.",
        confirmLabel: "Delete strip",
        danger: true,
      });
      if (!confirmed) return;
      deleteButton.disabled = true;
      deleteButton.textContent = "Deleting…";
      try {
        const result = await api.deleteSession(sessionId);
        const remaining = sessions.filter((item) => item.id !== sessionId);
        state.gallerySessions = remaining;
        if (state.selectedGallerySession?.id === sessionId) {
          state.selectedGallerySession = remaining[Math.min(sessionIndex, remaining.length - 1)] || null;
        }
        state.galleryEvent.photo_count = Math.max(0, state.galleryEvent.photo_count - 1);
        if (result.share_disabled) state.galleryEvent.share_url = null;
        const stored = state.events.find((item) => item.id === state.galleryEvent.id);
        if (stored) {
          stored.photo_count = state.galleryEvent.photo_count;
          if (result.share_disabled) stored.share_url = null;
        }
        render();
      } catch (error) {
        deleteButton.disabled = false;
        deleteButton.textContent = "Delete strip";
        showConfirm({ title: "Could not delete strip", message: error.message, confirmLabel: "OK", cancelLabel: null });
      }
    };
  }

  // Packing and uploading a big event takes minutes; poll the booth so the bar keeps moving.
  async function withShareProgress(publish) {
    const eventId = state.galleryEvent.id;
    const overlay = document.createElement("div");
    overlay.className = "confirm-overlay";
    overlay.innerHTML = `<section class="confirm-panel" role="dialog" aria-modal="true" aria-labelledby="share-progress-title">
      <h2 class="confirm-title" id="share-progress-title">Preparing download</h2>
      <p class="confirm-message" id="share-progress-label">Starting…</p>
      <div class="share-progress" role="progressbar" aria-labelledby="share-progress-label" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0"><div></div></div>
    </section>`;
    // A link that is still valid comes back at once; don't flash the dialog for it.
    const shown = setTimeout(() => document.getElementById("booth-frame").appendChild(overlay), 300);
    const label = overlay.querySelector("#share-progress-label");
    const bar = overlay.querySelector(".share-progress");
    const mb = (bytes) => (bytes / 1e6).toFixed(bytes < 1e7 ? 1 : 0);
    const timer = setInterval(async () => {
      const progress = await api.getEventShareProgress(eventId).catch(() => null);
      if (!progress?.total) return;
      const part = Math.min(1, progress.done / progress.total);
      // Packing is quick local disk work; the upload is most of the wait.
      const overall = progress.stage === "packing" ? part * 0.1 : 0.1 + part * 0.9;
      bar.firstElementChild.style.transform = `scaleX(${overall})`;
      bar.setAttribute("aria-valuenow", String(Math.round(overall * 100)));
      label.textContent = progress.stage === "packing"
        ? `Packing strip ${progress.done + 1} of ${progress.total}`
        : `Uploading ${mb(progress.done)} of ${mb(progress.total)} MB`;
    }, 1000);
    try {
      return await publish();
    } finally {
      clearTimeout(shown);
      clearInterval(timer);
      overlay.remove();
    }
  }

  function showEventShare(url) {
    const overlay = document.createElement("div");
    overlay.className = "confirm-overlay";
    overlay.innerHTML = `<section class="wide-panel event-share-panel" role="dialog" aria-modal="true" aria-labelledby="event-share-title">
      <div class="event-share-copy">
        <h2 id="event-share-title">Ready to share</h2>
        <p>Scan this code to download every strip and original photo, or copy the private link. Photos taken after this link was made are not included: tap New link to add them.</p>
        <code id="event-share-url">${escapeHtml(url)}</code>
        <p id="event-share-status" role="status"></p>
      </div>
      <img src="/api/qr?data=${encodeURIComponent(url)}" alt="QR code for this event gallery" />
      <div class="event-share-actions">
        <button class="btn btn-secondary" type="button" id="event-share-disable">Disable</button>
        <button class="btn btn-secondary" type="button" id="event-share-regenerate">New link</button>
        <button class="btn btn-secondary" type="button" id="event-share-copy">Copy link</button>
        <button class="btn" type="button" id="event-share-done">Done</button>
      </div>
    </section>`;
    document.getElementById("booth-frame").appendChild(overlay);
    const status = overlay.querySelector("#event-share-status");
    const setBusy = (busy) => overlay.querySelectorAll("button").forEach((item) => { item.disabled = busy; });
    overlay.querySelector("#event-share-done").onclick = () => overlay.remove();
    overlay.querySelector("#event-share-copy").onclick = async () => {
      try {
        await navigator.clipboard.writeText(state.galleryEvent.share_url);
        status.textContent = "Link copied";
      } catch {
        status.textContent = "Copy unavailable. Scan the QR code instead.";
      }
    };
    overlay.querySelector("#event-share-regenerate").onclick = async () => {
      setBusy(true);
      status.textContent = "Creating a new link…";
      try {
        const share = await withShareProgress(() => api.regenerateEventShare(state.galleryEvent.id));
        state.galleryEvent.share_url = share.url;
        overlay.remove();
        showEventShare(share.url);
      } catch (error) {
        status.textContent = error.message;
        setBusy(false);
      }
    };
    overlay.querySelector("#event-share-disable").onclick = async () => {
      setBusy(true);
      status.textContent = "Disabling link…";
      try {
        await api.disableEventShare(state.galleryEvent.id);
        state.galleryEvent.share_url = null;
        const stored = state.events.find((item) => item.id === state.galleryEvent.id);
        if (stored) stored.share_url = null;
        overlay.remove();
      } catch (error) {
        status.textContent = error.message;
        setBusy(false);
      }
    };
  }
}
