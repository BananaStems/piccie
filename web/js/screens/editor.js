import { api } from "../api.js";
import { BACK_ICON } from "./wifi.js";

const EDIT_ICON_SVG =
  '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg>';
const TEMPLATE_TICK_SVG =
  '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7"/></svg>';

const LONG_DATE = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

export function longDate(iso) {
  const date = new Date(`${iso}T00:00:00Z`);
  return Number.isNaN(date.getTime()) ? iso || "" : LONG_DATE.format(date);
}

export function isoToDisplay(iso, separator = "/") {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || "");
  if (!match) return iso || "";
  return `${match[3]}${separator}${match[2]}${separator}${match[1].slice(2)}`;
}

function displayToIso(display) {
  const match = /^(\d{1,2})[./](\d{1,2})[./](\d{2,4})$/.exec((display || "").trim());
  if (!match) return (display || "").trim();
  const year = match[3].length === 2 ? `20${match[3]}` : match[3];
  return `${year}-${match[2].padStart(2, "0")}-${match[1].padStart(2, "0")}`;
}

function endFields(endsAt, fallbackDate) {
  const match = /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/.exec(endsAt || "");
  return {
    date: isoToDisplay(match?.[1] || fallbackDate || ""),
    time: match?.[2] || "23:59",
  };
}

export function defaultTemplateIndex(state) {
  const index = state.templates.findIndex((template) => template.default && !template.archived);
  if (index >= 0) return index;
  const active = state.templates.findIndex((template) => !template.archived);
  return active >= 0 ? active : 0;
}

export function templateIndexForId(state, templateId) {
  const index = state.templates.findIndex((template) => template.id === templateId);
  return index >= 0 ? index : defaultTemplateIndex(state);
}

function selectedTemplate(state) {
  return state.templates[state.templateIndex] || null;
}

function previewSource(templateId, line1, date, line2, separator) {
  return `${api.previewUrl(templateId, line1, date, line2, separator)}&t=${Date.now()}`;
}

function templateRailMarkup(state, escapeHtml, { line1, line2, date, date_separator }, selectedId) {
  if (!state.templates.length) return '<p class="quiet">No templates available</p>';
  const cards = state.templates.map((template, index) => ({ template, index }))
    .filter(({ template }) => !template.archived || template.id === selectedId)
    .map(({ template, index }) => `
    <div class="template-card${index === state.templateIndex ? " selected" : ""}" data-idx="${index}" role="button" tabindex="0" aria-label="Select ${escapeHtml(template.name)} template">
      <div class="hung"><img class="template-card-img" src="${previewSource(template.id, line1, date, line2, date_separator)}" alt="${escapeHtml(template.name)} preview" draggable="false" /></div>
      <span class="template-name">${TEMPLATE_TICK_SVG}<span>${escapeHtml(template.name)}</span></span>
    </div>`).join("");
  return `<div class="template-rail" id="tpl-rail">${cards}</div>`;
}

function bindTemplateRail(state) {
  const rail = document.getElementById("tpl-rail");
  if (!rail) return;
  const cards = rail.querySelectorAll(".template-card");
  cards.forEach((card) => {
    const select = () => {
      state.templateIndex = Number(card.dataset.idx);
      cards.forEach((item) => item.classList.remove("selected"));
      card.classList.add("selected");
      card.scrollIntoView({ behavior: "smooth", inline: "center", block: "nearest" });
    };
    card.addEventListener("click", select);
    card.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        select();
      }
    });
  });
  rail.querySelector(".template-card.selected")?.scrollIntoView({ inline: "center", block: "nearest" });
}

function previewFields() {
  const displayDate = document.getElementById("edit-ev-date")?.value || "";
  return {
    line1: document.getElementById("edit-ev-line1")?.value.trim() || "",
    line2: document.getElementById("edit-ev-line2")?.value.trim() || "",
    date: displayToIso(displayDate) || "",
    date_separator: document.getElementById("edit-date-separator")?.value || "/",
  };
}

function bindPreviewInputs(state) {
  let timer = null;
  const refresh = () => {
    const fields = previewFields();
    const rail = document.getElementById("tpl-rail");
    if (!rail) return;
    rail.querySelectorAll(".template-card").forEach((card) => {
      const template = state.templates[Number(card.dataset.idx)];
      const image = card.querySelector(".template-card-img");
      if (template && image) image.src = previewSource(template.id, fields.line1, fields.date, fields.line2, fields.date_separator);
    });
  };
  const schedule = () => {
    clearTimeout(timer);
    timer = setTimeout(refresh, 350);
  };
  ["edit-ev-line1", "edit-ev-line2", "edit-ev-date"].forEach((id) => {
    document.getElementById(id)?.addEventListener("input", schedule);
  });
  document.getElementById("edit-date-separator")?.addEventListener("change", schedule);
}

export function renderEditorScreen({ app, state, render, escapeHtml, promptText, showConfirm }) {
  const event = state.editingEvent;
  if (!event) {
    state.view = "admin";
    render();
    return;
  }
  const existing = Boolean(event.id);
  const end = endFields(event.ends_at, event.date);
  const initialPreview = {
    line1: event.line1 || "",
    line2: event.line2 || "",
    date: event.date || "",
    date_separator: event.date_separator || "/",
  };
  app.innerHTML = `
    <div class="screen event-editor-screen">
      <header class="screen-head">
        <button class="icon-btn" type="button" id="cancel-edit-event" aria-label="Back to events">${BACK_ICON}</button>
        <h1 id="ev-title">${escapeHtml(event.name || "New event")}</h1>
        <button class="icon-btn is-plain" type="button" id="edit-name-btn" aria-label="Edit event name">${EDIT_ICON_SVG}</button>
        <button class="btn push" type="button" id="save-event">${existing ? "Save" : "Create"}</button>
      </header>
      <div class="edit-columns">
        <div class="edit-col-main drag-scroll">
          <div class="form-stack">
            <label class="field"><span>Heading</span><input id="edit-ev-line1" autocomplete="off" value="${escapeHtml(event.line1)}" /></label>
            <label class="field"><span>Subheading</span><input id="edit-ev-line2" autocomplete="off" value="${escapeHtml(event.line2)}" /></label>
            <div class="field-pair">
              <label class="field"><span>Event date</span><input id="edit-ev-date" class="osk-date" type="text" maxlength="10" value="${escapeHtml(isoToDisplay(event.date))}" placeholder="DD/MM/YY" /></label>
              <label class="field"><span>Date on strip</span><select id="edit-date-separator">
                <option value="/"${(event.date_separator || "/") === "/" ? " selected" : ""}>DD/MM/YY</option>
                <option value="."${event.date_separator === "." ? " selected" : ""}>DD.MM.YY</option>
              </select></label>
            </div>
            <div class="field-pair">
              <label class="field"><span>Event ends</span><input id="edit-ev-end-date" class="osk-date" type="text" maxlength="10" value="${escapeHtml(end.date)}" placeholder="DD/MM/YY" /></label>
              <label class="field"><span>End time</span><input id="edit-ev-end-time" class="osk-date" type="text" maxlength="5" value="${escapeHtml(end.time)}" placeholder="23:59" /></label>
            </div>
          </div>
          <p id="edit-ev-err" class="error-text" role="alert"></p>
          ${existing ? `<div class="edit-remove">
            <button class="btn btn-quiet" type="button" id="clear-photos" ${event.photo_count === 0 ? "disabled" : ""}>Clear photos (${event.photo_count})</button>
            <button class="btn btn-quiet is-danger" type="button" id="delete-event">Delete event</button>
          </div>` : ""}
        </div>
        ${templateRailMarkup(state, escapeHtml, initialPreview, event.template_id)}
      </div>
    </div>`;

  bindTemplateRail(state);
  bindPreviewInputs(state);
  document.getElementById("edit-ev-date")?.addEventListener("input", (inputEvent) => {
    const endDate = document.getElementById("edit-ev-end-date");
    if (endDate && !endDate.value && /^\d{1,2}[./]\d{1,2}[./]\d{2,4}$/.test(inputEvent.currentTarget.value)) {
      endDate.value = inputEvent.currentTarget.value;
    }
  });

  document.getElementById("edit-name-btn").onclick = async () => {
    const name = await promptText({
      title: "Event name",
      value: state.editingEvent.name || "",
      confirmLabel: "Done",
    });
    if (name === null) return;
    state.editingEvent.name = name;
    document.getElementById("ev-title").textContent = name;
  };

  document.getElementById("save-event").onclick = async () => {
    const line1 = document.getElementById("edit-ev-line1").value.trim();
    const line2 = document.getElementById("edit-ev-line2").value.trim();
    const date = displayToIso(document.getElementById("edit-ev-date").value);
    const endDate = displayToIso(document.getElementById("edit-ev-end-date").value);
    const endTime = document.getElementById("edit-ev-end-time").value.trim();
    const date_separator = document.getElementById("edit-date-separator").value;
    const template = selectedTemplate(state);
    const error = document.getElementById("edit-ev-err");
    const name = (state.editingEvent.name || "").trim();
    error.textContent = "";
    if (!name) error.textContent = "Tap the title to name the event";
    else if (!line1) error.textContent = "Heading is required";
    else if (!line2) error.textContent = "Subheading is required";
    else if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) error.textContent = "Enter the event date";
    else if (!/^\d{4}-\d{2}-\d{2}$/.test(endDate)) error.textContent = "Enter the event end date";
    else if (!/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(endTime)) error.textContent = "Enter the end time as HH:MM";
    else if (endDate < date) error.textContent = "End date cannot be before the event date";
    else if (!template) error.textContent = "Choose a template";
    if (error.textContent) return;

    const saveButton = document.getElementById("save-event");
    saveButton.disabled = true; // a second tap must not create a second event
    try {
      const payload = {
        name,
        line1,
        line2,
        date,
        ends_at: `${endDate}T${endTime}:00`,
        date_separator,
        template_id: template.id,
      };
      const saved = existing ? await api.updateEvent(event.id, payload) : await api.createEvent(payload);
      state.selectedEventId = saved.id;
      state.events = await api.listEvents();
      state.editingEvent = null;
      state.view = "admin";
      render();
    } catch (saveError) {
      error.textContent = saveError.message;
      saveButton.disabled = false;
    }
  };

  document.getElementById("clear-photos")?.addEventListener("click", async ({ currentTarget: button }) => {
    const { name, photo_count: photoCount, id } = event;
    if (!photoCount) return;
    const confirmed = await showConfirm({
      title: "Clear photos?",
      message: `Remove all ${photoCount} photo strips from "${name}"? Local copies and cloud uploads will be deleted. This cannot be undone.`,
      confirmLabel: "Clear photos",
      danger: true,
    });
    if (!confirmed) return;
    try {
      await api.clearEventPhotos(id);
      // Redrawing the form would throw away edits that are not saved yet.
      event.photo_count = 0;
      button.disabled = true;
      button.textContent = "Clear photos (0)";
      state.events = await api.listEvents();
      if (state.view === "admin") render(); // Back was tapped meanwhile: refresh the strip count
    } catch (error) {
      document.getElementById("edit-ev-err").textContent = error.message;
    }
  });

  document.getElementById("delete-event")?.addEventListener("click", async () => {
    const { name, id } = state.editingEvent;
    const confirmed = await showConfirm({
      title: "Delete event?",
      message: `Delete "${name}" and all its photos? This cannot be undone.`,
      confirmLabel: "Delete",
      danger: true,
    });
    if (!confirmed) return;
    try {
      await api.deleteEvent(id);
      state.editingEvent = null;
      state.events = await api.listEvents();
      state.view = "admin";
      render();
    } catch (error) {
      document.getElementById("edit-ev-err").textContent = error.message;
    }
  });

  document.getElementById("cancel-edit-event").onclick = () => {
    state.editingEvent = null;
    state.view = "admin";
    render();
  };
}
