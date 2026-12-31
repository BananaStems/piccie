import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const js = await readFile(new URL("../js/studio.js", import.meta.url), "utf8");
const css = await readFile(new URL("../css/studio.css", import.meta.url), "utf8");
const html = await readFile(new URL("../studio.html", import.meta.url), "utf8");

test("one tap on an item opens its controls (no hidden double-tap)", () => {
  assert.match(js, /\} else \{\s*selectLayer\(tapped\.id\);/);
  assert.doesNotMatch(js, /lastTapAt|doubleTapped/);
});

test("phone panel sits in the layout so the edited item stays visible", () => {
  const phone = css.slice(css.indexOf("@media (max-width: 500px)"));
  assert.match(phone, /\.studio-sheet:not\(\.is-open\) \{ display: none; \}/);
  assert.doesNotMatch(phone.slice(0, phone.indexOf("@keyframes")), /\.studio-sheet \{[^}]*position: fixed/);
  assert.match(js, /function revealSelected\(\)/);
});

test("handles and outlines are counter-scaled to stay finger-sized", () => {
  assert.match(js, /setProperty\("--ui", \(1 \/ scale\)/);
  assert.match(css, /\.layer-resize-handle \{[^}]*width: calc\(34px \* var\(--ui\)\)/s);
});

test("phone photos are shrunk before upload and only used images are sent", () => {
  assert.match(html, /accept="image\/\*"/);
  assert.match(js, /async function prepareImage\(file\)/);
  assert.match(js, /assets: usedAssets\(\)/);
  // Undo history must not copy image data into every step.
  assert.match(js, /JSON\.stringify\(\{ background: state\.background, layers: state\.layers \}\)/);
});

test("expired links and lost Wi-Fi get a clear blocking message", () => {
  assert.match(js, /response\.status === 401\) \{\s*linkExpired\(\);/);
  assert.match(js, /Can't reach the booth/);
});

test("a new code scanned into an open page loads the new link", async () => {
  const setup = await readFile(new URL("../js/setup.js", import.meta.url), "utf8");
  for (const page of [js, setup]) assert.match(page, /addEventListener\("hashchange", \(\) => location\.reload\(\)\)/);
});

test("icons are drawn SVG, not text glyphs", () => {
  assert.doesNotMatch(html, /[↶↷＋○◐▱×]/);
});

// The saving half of the page, with a booth that answers from `reply`.
function studio({ templateId = "", name = "Party", stored = new Map() } = {}) {
  const names = ["snapshot", "saveKey", "usedAssets", "draftKey", "clearDraft", "saveDraft", "readDraft", "openDesign", "setTemplate", "save", "start", "startNewTemplate"];
  const source = names.map((item) => js.match(new RegExp(`^(?:async )?function ${item}\\([\\s\\S]*?^\\}|^function ${item}\\(.*\\}$`, "m"))[0]).join("\n");
  const page = {
    calls: [], messages: [], stored, reply: () => ({}), blocker: { hidden: true },
    localStorage: { getItem: (key) => stored.get(key) ?? null, setItem: (key, value) => stored.set(key, value), removeItem: (key) => stored.delete(key) },
  };
  return new Function("page", `
    const DRAFT_KEY = "draft", token = "t", OFFLINE = "offline", DELETED = "deleted from the booth", phoneLayout = { matches: true }, { localStorage } = page;
    const document = { activeElement: null, getElementById: () => page.blocker };
    const resetHistory = () => {}, render = () => {}, setView = () => {}, fitStrip = () => {};
    const defaultLayers = () => [{ id: "blank", type: "shape" }];
    const showBlocker = (title) => { page.blocker.hidden = false; page.messages.push(title); };
    const sessionStorage = { setItem() {} }, renderChrome = () => {}, renderSheet = () => {}, setSheet = () => {};
    const linkExpired = () => page.messages.push("expired"), showStatus = (message) => page.messages.push(message);
    const state = { background: "#ffffff", assets: [], layers: [{ id: "a", type: "shape" }] };
    let templateName = ${JSON.stringify(name)}, templateId = ${JSON.stringify(templateId)}, savedAt = "v1", savedKey, saving = false, draftWarned, nameInvalid;
    let sheetMode = null, selectedId = null, confirmingReset = false, deletedOnBooth = false, unanswered = false;
    const fetch = async (url, { method, body }) => {
      if (!method) return url.endsWith("/bootstrap") ? Response.json({ fonts: [] }) : page.open();
      page.calls.push([method, url, JSON.parse(body).name]);
      return page.reply(JSON.parse(body));
    };
    ${source}
    savedKey = templateId ? saveKey() : null;
    return Object.assign(page, { state, save, start, startNewTemplate, saveDraft, readDraft, rename: (next) => { templateName = next; },
      now: () => ({ templateName, templateId, savedAt, unsaved: savedKey !== saveKey() }) });`)(page);
}
const stores = (id, created_at) => ({ name }) => Response.json({ id, name, created_at });

test("the first save adds a template, the next one updates it", async () => {
  const page = studio();
  page.reply = stores("party-1", "v2");
  await page.save();
  assert.deepEqual(page.now(), { templateName: "Party", templateId: "party-1", savedAt: "v2", unsaved: false });
  page.state.background = "#000000";
  await page.save();
  assert.deepEqual(page.calls, [["POST", "/api/studio/templates", "Party"], ["PUT", "/api/studio/templates/party-1", "Party"]]);
  assert.equal(page.stored.size, 0); // Nothing left on the phone that the booth doesn't have.
});

test("a copy gets its own name and leaves the original alone", async () => {
  const page = studio({ templateId: "party-1" });
  page.reply = () => Response.json({ detail: "Card full" }, { status: 400 });
  await page.save(true);
  assert.equal(page.now().templateName, "Party"); // A failed copy must not rename the original.
  page.reply = stores("party-copy-2", "v2");
  await page.save(true);
  assert.deepEqual(page.calls.at(-1), ["POST", "/api/studio/templates", "Party copy"]);
  assert.deepEqual(page.now(), { templateName: "Party copy", templateId: "party-copy-2", savedAt: "v2", unsaved: false });
  page.rename("Beach");
  await page.save(true);
  assert.equal(page.calls.at(-1)[2], "Beach");
});

test("edits made while a save is sent stay unsaved and are kept on the phone", async () => {
  const page = studio({ templateId: "party-1" });
  page.reply = (body) => { page.state.background = "#123456"; return stores("party-1", "v2")(body); };
  await page.save();
  assert.equal(page.now().unsaved, true);
  const draft = page.readDraft();
  assert.equal(draft.design.background, "#123456");
  assert.equal(draft.savedAt, "v2"); // Matches the booth, so opening it again brings them back.
  assert.deepEqual([...page.stored.keys()], ["draft:party-1"]);
});

test("a template deleted meanwhile can be saved again as a new one", async () => {
  const page = studio({ templateId: "party-1" });
  page.reply = () => Response.json({ detail: "Template not found" }, { status: 404 });
  await page.save();
  assert.match(page.messages.at(-1), /deleted from the booth/);
  assert.equal(page.now().unsaved, true);
  assert.deepEqual([...page.stored.keys()], ["draft:party-1"]); // Not over a new design of its own.
  // The page reloads before the second try.
  const again = studio({ templateId: "party-1", stored: page.stored });
  again.open = () => Response.json({}, { status: 404 });
  await again.start();
  assert.equal(again.blocker.hidden, true);
  again.reply = stores("party-2", "v3");
  await again.save();
  assert.deepEqual(again.calls, [["POST", "/api/studio/templates", "Party"]]);
  assert.equal(page.stored.size, 0);
});

const onBooth = (background, created_at) => () => Response.json({ name: "Party", background, layers: [{ id: "a", type: "shape" }], assets: [], created_at });

test("a template opens as the booth has it, and only its own unsaved changes come back", async () => {
  const page = studio({ templateId: "party-1" });
  page.open = onBooth("#111111", "v1");
  await page.start();
  assert.deepEqual([page.state.background, page.now().unsaved, page.blocker.hidden], ["#111111", false, true]);
  page.state.background = "#222222";
  page.saveDraft();
  await page.start();
  assert.deepEqual([page.state.background, page.now().unsaved], ["#222222", true]);
  page.open = onBooth("#333333", "v2"); // Another phone saved it since.
  await page.start();
  assert.deepEqual([page.state.background, page.now().unsaved], ["#333333", false]);
  assert.match(page.messages.at(-1), /left out/);
  page.stored.clear();
  page.open = () => Response.json({}, { status: 404 });
  await page.start();
  assert.equal(page.blocker.hidden, false);
});

test("changes made after a save whose answer was lost survive a reload", async () => {
  const page = studio({ templateId: "party-1" });
  page.state.background = "#111111";
  page.reply = () => { throw new TypeError("network"); };
  await page.save();
  assert.equal(page.messages.at(-1), "offline");
  page.state.background = "#222222";
  page.saveDraft();
  page.open = onBooth("#111111", "v2"); // It had arrived after all.
  await page.start();
  assert.equal(page.state.background, "#222222");
  page.reply = () => new Response("{", { status: 200 }); // Cut off in the middle.
  await page.save();
  assert.deepEqual([page.messages.at(-1), page.now().templateId], ["offline", "party-1"]);
});

test("a new template lets go of the open one and never drops a design that isn't on screen", async () => {
  const page = studio({ templateId: "party-1" });
  page.startNewTemplate();
  page.rename("Beach");
  page.reply = stores("beach-2", "v3");
  await page.save();
  assert.deepEqual(page.calls, [["POST", "/api/studio/templates", "Beach"]]);

  const stored = new Map([["draft", JSON.stringify({ version: 1, name: "Wedding", design: { background: "#123456", layers: [{ id: "w" }] } })]]);
  const other = studio({ templateId: "party-1", stored });
  other.startNewTemplate();
  assert.deepEqual([other.now().templateName, other.state.background], ["Wedding", "#123456"]);
  other.startNewTemplate(); // Now it is on screen, so this really starts over.
  assert.deepEqual([other.now().templateName, stored.size], ["", 0]);
});

test("a design engine 1.2.0 had already saved doesn't come back as unsaved", () => {
  const design = { background: "#ffffff", layers: [{ id: "a" }] };
  const page = studio();
  page.stored.set("draft", JSON.stringify({ version: 1, name: "Party", saved: `Party\n${JSON.stringify(design)}`, design: { ...design, assets: [] } }));
  assert.equal(page.readDraft(), null);
});

test("a new design cannot start while a save is running", () => {
  const messages = [];
  const { startNewTemplate } = pick(["startNewTemplate"], { saving: true, showStatus: (message) => messages.push(message) });
  startNewTemplate(); // Would throw on the first thing it touches after the check.
  assert.equal(messages.length, 1);
});

test("an expired link keeps the changes for the next one", async () => {
  const page = studio({ templateId: "party-1" });
  page.state.background = "#123456";
  page.saveDraft();
  page.reply = () => Response.json({}, { status: 401 });
  await page.save();
  assert.deepEqual(page.messages, ["expired"]);
  assert.equal(page.readDraft().savedAt, "v1");
});

test("only JPEG sources lose transparency", () => {
  assert.match(js, /file\.type === "image\/jpeg" \? "image\/jpeg" : "image\/png"/);
});

test("live slider moves repaint one item instead of the whole canvas", () => {
  assert.match(js, /input\.oninput = \(\) => \{[\s\S]*?paintLayer\(layer\);\s*\};/);
  assert.doesNotMatch(js.slice(js.indexOf("input.oninput"), js.indexOf("input.onchange")), /renderCanvas\(\)/);
});

// studio.js needs a page to load, so run single functions out of it instead.
function pick(names, globals = {}) {
  const constants = js.match(/^const (?:STRIP|FOOTER|OVERLAY|MIN|MAX)_[A-Z_]+ = .*;$/gm).join("\n");
  const functions = names.map((name) => js.match(new RegExp(`^function ${name}\\([\\s\\S]*?^\\}|^function ${name}\\(.*\\}$`, "m"))[0]).join("\n");
  return new Function(...Object.keys(globals), `${constants}\n${functions}\nreturn { ${names.join(", ")} };`)(...Object.values(globals));
}

test("images and shapes can hang off the strip but never get lost; text stays whole", () => {
  const { clamp } = pick(["maxSize", "clamp"]);
  const at = (type, x, y, w = 200, h = 200) => { const layer = { type, x, y, w, h }; clamp(layer); return [layer.x, layer.y]; };
  assert.deepEqual(at("image", -150, 1400), [-150, 1400]);
  assert.deepEqual(at("shape", 500, 1700), [500, 1700]);
  assert.deepEqual(at("image", -900, 9000), [-176, 1776]);
  assert.deepEqual(at("shape", 900, 0), [576, 1320]);
  assert.deepEqual(at("text", -50, 1750), [0, 1600]);
});

test("shrinking text never lands below the size the booth accepts", () => {
  const { clamp } = pick(["maxSize", "clamp"]);
  const layer = { type: "text", x: 0, y: 1400, w: 200, h: 100, font_size: 47 * (12 / 47) };
  assert.ok(layer.font_size < 12);
  clamp(layer);
  assert.equal(layer.font_size, 12);
});

test("a copy lands right in front of its original", () => {
  const state = { layers: [{ id: "back", type: "shape" }, { id: "words", type: "text" }, { id: "front", type: "shape" }] };
  const nothing = () => {};
  const { duplicateLayer } = pick(["addLayer", "duplicateLayer"], {
    state, canAddLayer: () => true, clamp: nothing, id: () => "copy", commit: nothing, render: nothing, revealSelected: nothing, selectedId: null, sheetMode: null,
  });
  duplicateLayer(state.layers[0]);
  assert.deepEqual(state.layers.map((layer) => layer.id), ["back", "copy", "words", "front"]);
});

test("one visit to the colour picker is one undo step and never eats an older one", () => {
  const run = new Function(`let state = "a", historyStates = ["old", "a"], historyIndex = 1;
    const snapshot = () => state, saveDraft = () => {};
    ${js.match(/^function commit\([\s\S]*?^\}/m)[0]}
    let sameVisit = false;
    return (hex) => { state = hex; sameVisit = commit(sameVisit); return historyStates; };`)();
  run("a"); // Phones can report the current colour first.
  run("b");
  assert.deepEqual(run("c"), ["old", "a", "c"]);
  // Back to the first colour leaves nothing to undo; the next one is a step of its own.
  assert.deepEqual(run("a"), ["old", "a"]);
  assert.deepEqual(run("d"), ["old", "a", "d"]);
});

test("picking a colour never rebuilds the panel that holds the picker", () => {
  const field = js.slice(js.indexOf("function swatchField("), js.indexOf("function luminance("));
  assert.match(field, /input\.onchange/);
  assert.doesNotMatch(field.slice(0, field.indexOf("/* Text that would vanish")), /\brender(?:Sheet)?\(\)/);
});

test("text that would vanish on the strip is noticed, unless something sits behind it", () => {
  const text = { type: "text", fill: "#29231e", x: 100, y: 1400, w: 200, h: 50 };
  const shape = { type: "shape", fill: "#ffffff", x: 50, y: 1350, w: 400, h: 200 };
  const faint = (background, layers) => pick(["luminance", "contrast", "faintText"], { state: { background, layers } }).faintText().length;
  assert.equal(faint("#29231e", [text]), 1);
  assert.equal(faint("#ffffff", [text]), 0);
  assert.equal(faint("#29231e", [shape, text]), 0);
  assert.equal(faint("#29231e", [text, shape]), 1);
});

test("a cut-out that the phone filled with black is noticed", () => {
  const { hasBlackCorners } = pick(["hasBlackCorners"]);
  const image = (corner) => ({ getImageData: () => ({ data: [...corner, 255] }) });
  assert.equal(hasBlackCorners(image([0, 0, 0]), 10, 10), true);
  assert.equal(hasBlackCorners(image([30, 28, 25]), 10, 10), false);
});
