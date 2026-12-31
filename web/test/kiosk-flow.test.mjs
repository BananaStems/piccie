// Runs the real kiosk code against a stand-in page and engine.
import assert from "node:assert/strict";
import { beforeEach, test } from "node:test";

// Timers fire on the next turn and settling counts turns, so a busy test machine changes nothing.
const settle = async () => {
  for (let turn = 0; turn < 100; turn += 1) await new Promise((resolve) => setImmediate(resolve));
};
const intervals = new Set();
const tick = (seconds = 1) => { while (seconds--) for (const run of intervals) run(); };
let byId;
let created;
let engine;
let calls;
let imports = 0;
let minuteTimers;

// Every lookup returns the same element each time, so a test can press what the code wired up.
function element() {
  const classes = new Set();
  const listeners = {};
  const found = {};
  const el = {
    dataset: {}, style: { setProperty() {} }, innerHTML: "", value: "",
    classList: {
      add: (name) => classes.add(name), remove: (...names) => names.forEach((name) => classes.delete(name)), contains: (name) => classes.has(name),
      toggle: (name, on = !classes.has(name)) => (on ? classes.add(name) : classes.delete(name)),
    },
    querySelector: (selector) => (found[selector] ||= element()),
    querySelectorAll: (selector) => (found[selector] ? [found[selector]] : []),
    addEventListener: (type, listener) => { listeners[type] = listener; },
    fire: (type, event = {}) => (el[`on${type}`] || listeners[type])({ preventDefault() {}, target: el, currentTarget: el, ...event }),
    click: () => el.fire("click"), append() {}, appendChild(child) { child.shown = true; }, remove() { el.shown = false; },
    setAttribute() {}, removeAttribute() {}, focus() {}, scrollIntoView() {}, isConnected: true,
    decode: async () => {}, replaceWith() {},
  };
  return el;
}

const page = (id) => (byId[id] ||= element());
const button = (label) => created.findLast((el) => el.textContent === label);
const pinPad = () => created.findLast((el) => el.className?.includes("operator-pin-overlay"));

async function enterPin(root, pin) {
  const form = root.querySelector("[data-operator-pin-form]");
  for (const key of pin) form.fire("keydown", { key });
  form.fire("submit");
  await settle();
}

async function leaveGuestMode() {
  for (let tap = 0; tap < 5; tap += 1) page("corner-tap-zone").fire("pointerdown");
  await enterPin(pinPad(), "1234");
}

const EVENT = { id: "e1", name: "Party", line1: "ANN", line2: "", date: "2026-12-29", photo_count: 3 };
const STRIP = { id: "s1", strip_local_url: "/strip.jpg", photo_local_urls: [] };

async function bootKiosk({ guestMode = false } = {}) {
  engine["GET /status"] = () => ({ admin_pin_set: true, wifi_ssid: "Venue", active_event_id: guestMode ? "e1" : null });
  await import(`../js/app.js?${imports += 1}`);
  await settle();
}

beforeEach(() => {
  byId = {};
  created = [];
  minuteTimers = [];
  calls = [];
  intervals.clear();
  engine = {
    "GET /events": () => [EVENT],
    "GET /templates": () => [],
    "POST /admin/unlock": ({ pin }) => {
      if (pin !== "1234") throw new Error("Incorrect PIN");
      return { token: "t" };
    },
    "GET /events/e1/sessions": () => [],
    "POST /events/e1/sessions": () => ({ id: "s1" }),
    "POST /sessions/s1/finalize": () => STRIP,
    "GET /sessions/s1": () => STRIP,
  };
  globalThis.window = { location: { origin: "", reload() {} } };
  globalThis.document = {
    documentElement: element(), getElementById: page, querySelectorAll: () => [],
    querySelector: (selector) => (selector === ".operator-pin-overlay" ? pinPad() : null),
    createElement: () => created[created.push(element()) - 1],
  };
  globalThis.setTimeout = (run, ms) => (ms === 60_000 ? void minuteTimers.push(run) : setImmediate(run));
  globalThis.clearTimeout = clearImmediate;
  globalThis.setInterval = (run) => { intervals.add(run); return run; };
  globalThis.clearInterval = (run) => intervals.delete(run);
  globalThis.fetch = async (url, { method = "GET", body } = {}) => {
    const call = `${method} ${url.replace("/api", "")}`;
    calls.push(call);
    try {
      return Response.json((await engine[call]?.(body && JSON.parse(body))) ?? {});
    } catch (error) {
      return Response.json({ detail: error.message }, { status: 400 });
    }
  };
});

test("a wrong PIN keeps the booth locked", async () => {
  await bootKiosk();
  await enterPin(page("app"), "9999");
  assert.match(page("app").innerHTML, /data-operator-pin-form/);
  await enterPin(page("app"), "1234");
  assert.match(page("app").innerHTML, /id="event-grid"/);
});

test("the start screen hangs the event's newest strips and keeps blank paper in the other places", async () => {
  const places = [element(), element()];
  document.querySelectorAll = (selector) => (selector === ".room-prints > div" ? places : []);
  engine["GET /events/e1/sessions?limit=2"] = () => [STRIP];
  await bootKiosk({ guestMode: true });
  assert.match(places[0].innerHTML, /src="\/strip\.jpg\?thumb=1"/);
  assert.ok(!places[1].innerHTML);
});

test("a guest session retakes the failed photo, builds one strip and shows its QR code", async () => {
  await bootKiosk({ guestMode: true });
  engine["POST /sessions/s1/capture/2"] = () => { throw new Error("Camera stalled"); };
  page("party-tap").fire("click");
  page("party-tap").fire("click");
  await settle();
  assert.match(page("capture-error").innerHTML, /Camera stalled/);
  assert.ok(!page("flash-overlay").classList.contains("is-active"));

  delete engine["POST /sessions/s1/capture/2"];
  page("live-preview").src = "frozen";
  page("capture-retry").fire("click");
  tick(60); // the walk-away timeout has stopped
  await settle();
  assert.notEqual(page("live-preview").src, "frozen");
  page("live-preview").src = "refused";
  page("live-preview").fire("error");
  await settle();
  assert.notEqual(page("live-preview").src, "refused");
  assert.deepEqual(calls.filter((call) => /^POST \/(events|sessions)/.test(call)), [
    "POST /events/e1/sessions",
    "POST /sessions/s1/capture/1",
    "POST /sessions/s1/capture/2",
    "POST /sessions/s1/capture/2",
    "POST /sessions/s1/capture/3",
    "POST /sessions/s1/finalize",
  ]);
  assert.doesNotMatch(page("app").innerHTML, /qr-code/);

  engine["GET /sessions/s1"] = () => ({ ...STRIP, r2_strip_url: "https://example.test/s1" });
  tick();
  await settle();
  assert.match(page("app").innerHTML, /qr-code/);
});

test("a failed photo can be abandoned, by hand or by walking away", async () => {
  await bootKiosk({ guestMode: true });
  engine["POST /sessions/s1/capture/2"] = () => { throw new Error("Camera stalled"); };
  for (const abandon of [
    () => page("capture-restart").fire("click"),
    () => tick(60),
  ]) {
    page("party-tap").fire("click");
    await settle();
    assert.match(page("app").innerHTML, /capture-shell/);
    abandon();
    await settle();
    assert.match(page("app").innerHTML, /party-tap/);
  }
});

test("a PIN pad left open is closed when the result screen times out", async () => {
  await bootKiosk({ guestMode: true });
  page("party-tap").fire("click");
  await settle();
  page("result-reconnect").fire("click");
  assert.equal(pinPad().shown, true);
  tick(120);
  await settle();
  assert.equal(pinPad().shown, false);
  assert.match(page("app").innerHTML, /party-tap/);
});

for (const [step, photosTaken, fails] of [
  ["POST /events/e1/sessions", false],
  ["POST /events/e1/sessions", false, "and it fails"],
  ["POST /sessions/s1/capture/1", false],
  ["POST /sessions/s1/capture/3", true],
  ["POST /sessions/s1/finalize", true],
  ["POST /sessions/s1/finalize", true, "and it fails"],
]) {
  test(`leaving guest mode during ${step} ${fails ?? ""} ends on the menu`, async () => {
    await bootKiosk({ guestMode: true });
    let finish;
    engine[step] = () => new Promise((resolve) => { finish = resolve; });
    page("party-tap").fire("click");
    await settle();
    await leaveGuestMode();
    finish(fails ? Promise.reject(new Error("Card full")) : STRIP);
    await settle();
    assert.match(page("app").innerHTML, /id="event-grid"/);
    assert.equal(calls.includes("POST /sessions/s1/finalize"), photosTaken);
    for (const white of ["is-active", "is-flood"]) assert.ok(!page("flash-overlay").classList.contains(white));
  });
}

test("a strip that cannot be built leaves the screen after a minute", async () => {
  await bootKiosk({ guestMode: true });
  engine["POST /sessions/s1/finalize"] = () => { throw new Error("Card full"); };
  page("party-tap").fire("click");
  await settle();
  assert.match(page("app").innerHTML, /Card full/);
  page("finalize-retry").fire("click");
  tick(60);
  assert.match(page("app").innerHTML, /Nearly ready/);
  await settle();
  tick(60);
  assert.match(page("app").innerHTML, /party-tap/);
});

test("a PIN pad left open on the start screen closes by itself", async () => {
  await bootKiosk({ guestMode: true });
  for (let tap = 0; tap < 5; tap += 1) page("corner-tap-zone").fire("pointerdown");
  assert.equal(pinPad().shown, true);
  const timers = minuteTimers.length;
  pinPad().fire("click", { target: null }); // each key starts the minute again
  assert.equal(minuteTimers.length, timers + 1);
  minuteTimers.at(-1)();
  assert.equal(pinPad().shown, false);
});

test("a guest cannot open the Wi-Fi screen without the operator PIN", async () => {
  await bootKiosk({ guestMode: true });
  let uploaded;
  engine["GET /sessions/s1"] = () => new Promise((resolve) => { uploaded = resolve; });
  page("party-tap").fire("click");
  await settle();
  page("result-reconnect").fire("click");
  await enterPin(pinPad(), "9999");
  assert.match(page("app").innerHTML, /result-screen/);
  await enterPin(pinPad(), "1234");
  assert.match(page("app").innerHTML, /wifi-screen/);
  uploaded({ ...STRIP, r2_strip_url: "https://example.test/s1" });
  await settle();
  assert.match(page("app").innerHTML, /wifi-screen/);
});

test("a late status answer does not redraw a screen opened meanwhile", async () => {
  await bootKiosk();
  await enterPin(page("app"), "1234");
  let answer;
  engine["GET /status"] = () => new Promise((resolve) => { answer = resolve; });
  tick();
  await settle();
  page("wifi-btn").fire("click");
  page("app").innerHTML = "half-typed form";
  answer({ wifi_ssid: "Other" });
  await settle();
  assert.equal(page("app").innerHTML, "half-typed form");
});

test("the menu is covered while a launch is checked, and a failure is shown on the page", async () => {
  const { renderAdminScreen } = await import("../js/screens/admin.js");
  const app = page("app");
  app.querySelector(".event-action").dataset = { action: "launch", id: "e1" };
  let fail;
  const messages = [];
  renderAdminScreen({
    app, state: { events: [], templates: [], latestStrips: {} }, render() {}, escapeHtml: String, formatDate: String,
    api: { getEvent: async () => EVENT },
    enterParty: () => new Promise((_, reject) => { fail = reject; }),
    showConfirm: async ({ message }) => messages.push(message),
  });
  app.querySelector(".event-action").fire("click");
  assert.equal(created.at(-1).shown, true);
  await settle();
  fail(new Error("Camera unavailable."));
  await settle();
  assert.equal(created.at(-1).shown, false);
  assert.deepEqual(messages, ["Camera unavailable."]);
});

test("Cancel keeps the strip, Confirm deletes only the selected one", async () => {
  const { renderGalleryScreen } = await import("../js/screens/admin.js");
  const deleted = [];
  let answer = false;
  const sessions = [{ ...STRIP, id: "s1" }, { ...STRIP, id: "s2" }];
  renderGalleryScreen({
    app: page("app"), render() {}, escapeHtml: String, showConfirm: async () => answer,
    state: { events: [], galleryEvent: { ...EVENT }, gallerySessions: sessions, selectedGallerySession: sessions[1] },
    api: { deleteSession: async (id) => { deleted.push(id); return {}; } },
  });
  await page("gallery-delete").fire("click");
  assert.deepEqual(deleted, []);
  answer = true;
  await page("gallery-delete").fire("click");
  assert.deepEqual(deleted, ["s2"]);
});

test("clearing photos keeps unsaved edits on the event form", async () => {
  const { renderEditorScreen } = await import("../js/screens/editor.js");
  let renders = 0;
  const state = { view: "edit-event", events: [], templates: [], editingEvent: { ...EVENT } };
  renderEditorScreen({
    app: page("app"), state, render: () => { renders += 1; }, escapeHtml: String, showConfirm: async () => true,
  });
  await page("clear-photos").fire("click");
  assert.ok(calls.includes("POST /events/e1/clear-photos"));
  assert.equal(renders, 0);
  assert.equal(page("clear-photos").textContent, "Clear photos (0)");
});

test("the menu counts its warnings in one box that opens them, and a storage fault does not ask to delete events", async () => {
  const { renderAdminScreen } = await import("../js/screens/admin.js");
  let popup;
  const menu = (status) => {
    renderAdminScreen({
      app: page("app"), state: { status, events: [], templates: [], latestStrips: {} }, render() {}, escapeHtml: String, formatDate: String,
      showConfirm: (options) => { popup = options; },
    });
    page("warnings-btn").fire("click");
    return page("app").innerHTML;
  };
  const status = { wifi_ssid: "Venue", event_list_repaired: true, disk_low: true };
  assert.match(menu(status), /2 warnings\. Tap to view/);
  assert.match(popup.items.join(), /has been repaired.*Storage low/);
  assert.match(menu({ wifi_ssid: "Venue", data_degraded: true, disk_low: true }), /is-critical.*1 warning\. Tap to view/);
  assert.match(popup.items.join(), /^Storage fault/);
  assert.doesNotMatch(menu({ wifi_ssid: "Venue" }), /warning/);
});

test("the gallery shows no QR code for a link that no longer works", async () => {
  const { renderGalleryScreen } = await import("../js/screens/admin.js");
  const gallery = (guest_qr_url) => {
    const strip = { ...STRIP, r2_strip_url: "https://example.test/old", guest_qr_url };
    renderGalleryScreen({
      app: page("app"), render() {}, escapeHtml: String, api: {},
      state: { events: [], galleryEvent: { ...EVENT }, gallerySessions: [strip], selectedGallerySession: strip },
    });
    return page("app").innerHTML;
  };
  assert.match(gallery("https://example.test/s1"), /qr\?data=https%3A%2F%2Fexample.test%2Fs1/);
  assert.match(gallery(null), /Link expired/);
  assert.doesNotMatch(gallery(null), /qr\?data=/);
});

test("only your own templates can be edited, each with its own phone link and a fresh picture", async () => {
  const { renderTemplatesScreen } = await import("../js/screens/templates.js");
  const { api } = await import("../js/api.js");
  engine["POST /templates/pair"] = () => ({ url: "http://booth/studio.html#token=t" });
  const own = { id: "party-1", name: "Party", custom: true, archived: false, created_at: "2099-01-01T10:00:00+00:00" };
  const state = { view: "templates", events: [], templates: [own, { id: "classic", name: "Classic", custom: false, archived: false }] };
  const cards = [element(), element()];
  cards[0].dataset = { template: "party-1" };
  cards[1].dataset = { template: "classic" };
  const app = page("app");
  app.querySelectorAll = () => cards;
  renderTemplatesScreen({
    app, api, render() {}, escapeHtml: String, showConfirm: async () => true, state,
  });
  assert.match(app.innerHTML, /party-1\/preview[^"]*&v=2099-01-01T10%3A00%3A00%2B00%3A00"/);
  engine["GET /templates"] = () => [{ ...own, created_at: "2099-01-01T11:11:11+00:00" }, state.templates[1]]; // Saved on the phone since.
  await cards[1].onclick();
  assert.doesNotMatch(created.at(-1).innerHTML, /Edit on phone/);
  await cards[0].onclick();
  const detail = created.at(-1);
  assert.match(detail.innerHTML, /Edit on phone/);
  assert.match(detail.innerHTML, /&v=2099-01-01T11%3A11%3A11/);
  await detail.querySelector('[data-action="edit"]').onclick();
  await settle();
  assert.match(created.at(-1).innerHTML, /studio\.html#token=t&template=party-1/);

  // A panel closed before the code is ready must not bring it up later.
  await cards[0].onclick();
  const closed = created.at(-1);
  const pairing = closed.querySelector('[data-action="edit"]').onclick();
  closed.querySelector('[data-action="close"]').onclick();
  await pairing;
  assert.equal(created.at(-1), closed);
});
