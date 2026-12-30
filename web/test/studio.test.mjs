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

test("icons are drawn SVG, not text glyphs", () => {
  assert.doesNotMatch(html, /[↶↷＋○◐▱×]/);
});

test("Saved reflects the name and design the booth actually received", () => {
  // Captured before the upload, so edits made while it runs stay unsaved.
  assert.match(js, /const sent = saveKey\(\);[\s\S]*?await fetch\("\/api\/studio\/templates"/);
  assert.match(js, /savedKey = sent;/);
  assert.match(js, /function saveKey\(\) \{ return `\$\{templateName\.trim\(\)\}/);
  // Kept with the draft, so a reload compares against what was really saved.
  assert.match(js, /saved: savedKey/);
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
