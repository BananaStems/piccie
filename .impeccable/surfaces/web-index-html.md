---
version: 1
slug: "web-index-html"
primary_target: "web/index.html"
related_targets: ["web/css/app.css","web/js/app.js","web/js/screens/admin.js","web/js/screens/editor.js","web/js/screens/settings.js","web/js/screens/templates.js","web/js/screens/wifi.js","web/js/screens/onboarding.js","web/setup.html","web/css/setup.css","web/studio.html","web/css/studio.css"]
---

# Booth screens

Scope: everything on the booth's own 1024x600 touchscreen: the operator's menu (events, editor, gallery, templates, settings, Wi-Fi, first setup, PIN) and the guest flow (start, countdown, result). The phone setup page and Template Studio share its palette and type. Visitor mode: Operate; the guest flow is read from a metre away by people who are not looking for controls.

Audience and job: an operator at a venue starts an event in a few seconds, in the dark, on a small panel. Guests tap once, look at the camera and leave with a link.

Constraints: 1024x600 fixed frame, touch only, Raspberry Pi 4 (no blur filters, no live 3D, no animation that never rests), self-hosted font, controls at least 56px high in the menu, the background never takes the event's strip colour, the camera sits above the screen.

User decisions (2026-12-31):

- Ground: a softer charcoal, not near-black.
- Start: a white circle in a ring, in the exact middle, with "Tap to snap" on one line inside it. Behind it a softly lit charcoal wall where the event's six newest strips hang from clips; blank paper hangs there until six exist. The light breathes slowly and rests after a minute. Small faint piccie wordmark bottom left. No event name.
- Tap: the light swells until the screen is white, then the live picture appears out of it.
- Capture: the big live picture, with three plain boxes beside it that fill with the photos and three dots that fill. No paper-strip look and no "Photo x of 3" text here. A small number sits in the bottom corner of the picture, and a line runs round the picture's edge and closes when the photo is taken. The last three seconds (3, 2, 1) add a subtle glow at the screen's edges. The screen flashes white when a photo is taken. 8 seconds for the first photo, 5 for the others.
- Photos do not move: each one appears in its box under the white flash.
- Result: one still layout. Under the third flash the strip already hangs in its place on the lit wall, with a blank card ("Nearly ready") where the QR code appears. Then "Scan to keep it" with the QR code, a "Take another" button and "Starts over in 2:00".
- Events: one box "2 warnings. Tap to view" at the bottom opens a popup that lists them, worst first, red for a storage fault. Without warnings there is one line, such as "Online on <Wi-Fi>. 45 GB free." The event list has names, dates and strip counts only; the large strip on the left shows the event that is picked.
- Room pictures: `web/assets/room-wall.jpg`, `room-front.png` and `room-strip.jpg` are flat pictures rendered once from a 3D scene. Nothing is 3D on the booth.
- Phone: the strip printing animation on the guest page stays as it is.

## Direction contract

THESIS: A gallery after hours. The walls are charcoal, and light falls only on the photo strips and on the one thing you should tap. It refuses the category default of equal cards with three equal buttons each.

OWN-WORLD: Charcoal wall, one step lighter for the rail and panels, one more for controls. One white action per screen with dark lettering. Strips are bare prints that hang from clips on the wall in soft light with a real drop shadow; the capture screen has plain boxes instead. Schibsted Grotesk, sentence case, 6 to 8px corners. Green, amber and red appear only as state.

STORY: The operator sees the chosen event as a lit print, presses Launch, and hands the booth over. Guests see one white circle among the party's newest strips, then themselves with a small number in the corner of the picture, then their strip on the wall and a code.

FIRST VIEWPORT: Menu: a 104px rail on the left; the chosen event's strip lit at left with its name at 40px beside it and a white Launch button 84px high below; the list of events with New event on the right, and the warnings box or the online line under the list. Guest start: a white circle in a ring in the exact middle of the screen with "Tap to snap" on one line inside it, the lit wall with six hanging strips behind it, and the piccie wordmark small and faint (68px, 35%) in the bottom left corner.

FORM: After hours, the assigned direction, position 1 on the ordered list. seed:42ea2b9ffa54e26d

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
