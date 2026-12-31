---
name: piccie
description: Make the booth & the memories. Charcoal walls after hours, with light only on the photo strips and on the one thing to tap.
colors:
  lit: "#ffffff"
  on-lit: "#222326"
  wall: "#222326"
  panel: "#2b2c30"
  control: "#393b40"
  pressed: "#484a50"
  line: "#3d3f44"
  label: "#f5f5f2"
  second: "#d0d2d2"
  muted: "#b1b3b5"
  good: "#76c793"
  warn: "#efbd63"
  bad: "#f4948a"
  bad-fill: "#c4453a"
typography:
  display:
    fontFamily: "Schibsted Grotesk, system-ui, sans-serif"
    fontSize: "40px"
    fontWeight: 600
    lineHeight: 1.05
    letterSpacing: "-0.02em"
  headline:
    fontFamily: "Schibsted Grotesk, system-ui, sans-serif"
    fontSize: "28px"
    fontWeight: 600
    lineHeight: 1.12
    letterSpacing: "-0.02em"
  title:
    fontFamily: "Schibsted Grotesk, system-ui, sans-serif"
    fontSize: "22px"
    fontWeight: 600
    lineHeight: 1.12
    letterSpacing: "-0.02em"
  body:
    fontFamily: "Schibsted Grotesk, system-ui, sans-serif"
    fontSize: "17px"
    fontWeight: 400
    lineHeight: 1.4
  label:
    fontFamily: "Schibsted Grotesk, system-ui, sans-serif"
    fontSize: "17px"
    fontWeight: 600
    lineHeight: 1.1
  start:
    fontFamily: "Schibsted Grotesk, system-ui, sans-serif"
    fontSize: "30px"
    fontWeight: 600
    lineHeight: 1
    letterSpacing: "-0.02em"
  countdown:
    fontFamily: "Schibsted Grotesk, system-ui, sans-serif"
    fontSize: "60px"
    fontWeight: 700
    lineHeight: "92px"
  guest-body:
    fontFamily: "system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: "16px"
    fontWeight: 400
    lineHeight: 1.35
  guest-button:
    fontFamily: "system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif"
    fontSize: "18px"
    fontWeight: 500
    lineHeight: 1
rounded:
  control: "6px"
  panel: "8px"
  round: "50%"
spacing:
  gap-tight: "10px"
  gap: "14px"
  pad: "32px"
  rail: "104px"
components:
  button-primary:
    backgroundColor: "{colors.lit}"
    textColor: "{colors.on-lit}"
    typography: "{typography.label}"
    rounded: "{rounded.control}"
    padding: "0 22px"
    height: "56px"
  button-secondary:
    backgroundColor: "{colors.control}"
    textColor: "{colors.label}"
    typography: "{typography.label}"
    rounded: "{rounded.control}"
    padding: "0 22px"
    height: "56px"
  button-secondary-active:
    backgroundColor: "{colors.pressed}"
    textColor: "{colors.label}"
  button-quiet:
    textColor: "{colors.second}"
    typography: "{typography.label}"
    rounded: "{rounded.control}"
    padding: "0 14px"
    height: "56px"
  button-danger:
    backgroundColor: "{colors.bad-fill}"
    textColor: "{colors.lit}"
    typography: "{typography.label}"
    rounded: "{rounded.control}"
    padding: "0 22px"
    height: "56px"
  input:
    backgroundColor: "{colors.control}"
    textColor: "{colors.label}"
    typography: "{typography.body}"
    rounded: "{rounded.control}"
    padding: "0 16px"
    height: "56px"
  rail-item-current:
    backgroundColor: "{colors.control}"
    textColor: "{colors.label}"
    rounded: "{rounded.panel}"
    width: "84px"
    height: "78px"
  event-row-selected:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.label}"
    rounded: "{rounded.panel}"
    padding: "10px 14px"
  warnings-box:
    backgroundColor: "{colors.control}"
    textColor: "{colors.label}"
    rounded: "{rounded.control}"
    padding: "0 18px"
    height: "60px"
  dialog:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.label}"
    rounded: "{rounded.panel}"
    padding: "26px 28px 28px"
    width: "460px"
  start-circle:
    backgroundColor: "{colors.lit}"
    textColor: "{colors.on-lit}"
    typography: "{typography.start}"
    rounded: "{rounded.round}"
    padding: "13px"
    size: "236px"
  guest-save:
    backgroundColor: "{colors.lit}"
    textColor: "{colors.on-lit}"
    typography: "{typography.guest-button}"
    rounded: "{rounded.control}"
    padding: "0 12px"
    width: "min(342px, 100%)"
    height: "60px"
---

# Design System: piccie

## Overview

**Creative North Star: "After Hours"**

A gallery after closing time. The walls are charcoal. Light falls on the photo strips and on the one thing you should tap. Everything else stays quiet: flat dark controls, plain words, no decoration. The booth itself is black, so the screens belong to it.

The booth screen is a fixed 1024x600 frame, touch only, on a Raspberry Pi 4. The menu is dense enough to run an event and has controls at least 56px high. The guest screens are read from a metre away, so they show one thing at a time. The phone setup page and the template designer use the same colours and typeface. The guest page and the event gallery use the same colours with system type, because their security policy allows no font file.

The start and result screens show a real-looking lit wall. It is made of flat pictures, not live 3D.

**Key Characteristics:**
- Charcoal ground, with panels and controls one and two steps lighter.
- One white action per screen, with dark lettering.
- Strips are bare prints in a soft pool of light, with a drop shadow.
- Green, amber and red only tell state.
- Schibsted Grotesk in sentence case, with small 6px and 8px corners.

## Colors

Neutral charcoals in small steps, one white, and three state colours.

### Primary
- **Lit White** (#ffffff): the action to take now (Launch, Save, the start circle). It is also the paper of a strip and of a QR code, and small marks that must be seen: focus ring, slider knob, a switch that is on, the countdown line, a filled dot.
- **Dark Lettering** (#222326): text on white. It is the wall colour.

### Tertiary
- **Good** (#76c793): online, connected, saved.
- **Warning** (#efbd63): the warning icon and the dot on Wi-Fi when offline.
- **Bad** (#f4948a): error text and quiet delete buttons.
- **Bad Fill** (#c4453a): the storage fault box and the button that confirms a delete, both with white text.

### Neutral
- **Wall** (#222326): the ground of every screen and the browser bar colour.
- **Panel** (#2b2c30): the rail, dialogs, sheets, the keyboard and the selected row.
- **Control** (#393b40): secondary buttons, fields, keys and empty photo boxes.
- **Pressed** (#484a50): a control under the finger, and slider tracks.
- **Line** (#3d3f44): 1px lines between rows and sections.
- **Label** (#f5f5f2): main text and the wordmark.
- **Second** (#d0d2d2): supporting text, and the chosen item in a row of choices.
- **Muted** (#b1b3b5): counts, dates, placeholders and inactive tabs.

The same values are written out separately in the booth, setup, designer, guest page and event gallery styles. Change a colour in all five places.

### Named Rules
**The Charcoal Rule.** The ground is #222326. It is never near-black, and it never takes the colour of the event's strip.

**The One White Action Rule.** A screen has at most one white button. All other buttons are charcoal or plain text. On the result screen the white QR code is the action, so "Take another" is dark.

**The State Colour Rule.** Green, amber and red say how something is. Never use them for decoration, branding or a normal button.

## Typography

**Display Font:** Schibsted Grotesk (self-hosted, 400 to 900, with system-ui, sans-serif)
**Body Font:** Schibsted Grotesk (with system-ui, sans-serif)
**Guest page and event gallery:** system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif

**Character:** A plain, sturdy newspaper sans. It stays readable from a distance and does not compete with the photos. The font file is `web/fonts/schibsted-grotesk.ttf`, under the SIL Open Font License (`web/fonts/OFL.txt`).

### Hierarchy
- **Display** (600, 40px, 1.05): the chosen event's name and first setup. Names over 24 characters drop to 28px. The result heading "Scan to keep it" is 46px.
- **Headline** (600, 28px, 1.12): screen titles.
- **Title** (600, 22px, 1.12): section titles.
- **Body** (400, 17px, 1.4): running text and fields. Notes go down to 15px on the booth.
- **Label** (600, 17px, 1.1): buttons. Launch is 25px.
- **Start** (600, 30px, 1): "Tap to snap", always on one line.
- **Countdown** (700, 60px): the number on the live picture.
- **Guest body** (400, 16px, 1.35) and **Guest button** (500, 18px, 1): phone pages for guests.

The setup page scales its main heading from 1.75rem to 2.375rem and keeps text within 65 characters a line. Its fields are 16px, so phones do not zoom in.

### Named Rules
**The Sentence Case Rule.** Interface text is in sentence case. No capitals for effect, and no small label above a heading.

**The Own Font Rule.** Serve the font from the booth, never from a font CDN. A slow venue connection once held up the first paint. Guest pages load no font at all.

## Layout

The booth is one 1024x600 frame that scales to fit its panel. Side padding is 32px. The menu has a 104px rail on the left and a 104px title row on every screen except Events. Common gaps are 10px and 14px.

**Events** has three columns: the strip (172px), the event's name and actions, and the list (356px). Only the picked event shows a strip. The list has names, dates and counts.

**Start** puts the circle's centre at exactly 512,300. The wall and six strips fill the screen behind it. The wordmark is at the bottom left.

**Capture** puts the live picture on the left, up to 810x540, and three boxes with three dots on the right.

**Result** hangs the strip (184x552) on the left, with the heading, a 300px code and "Take another" on the right.

The setup page is one column up to 680px wide. Forms get two columns from 620px, and the instructions stand beside the fields from 940px. The designer has a side panel up to 360px wide. On phones (500px, or 760px in portrait) the panel moves between the strip and the tool bar, at most 43% of the height, so the item being edited stays in view.

The guest page gives the strip all the height above the Save button. On a phone held sideways the button stands beside the strip. The event gallery is a grid of strips up to 1120px wide.

## Elevation & Depth

Controls are flat. Depth in the interface comes from lighter charcoals. Shadows belong to paper on the wall and to things that float above a screen.

### Shadow Vocabulary
- **Hung strip** (`box-shadow: 0 2px 4px rgba(0,0,0,.45), 0 20px 34px rgba(0,0,0,.5)`): strips and the QR code on the booth. The designer and event gallery use the same recipe slightly larger (`0 22px 40px`).
- **Guest strip** (`filter: drop-shadow(0 2px 2px rgba(0,0,0,.45)) drop-shadow(0 22px 20px rgba(0,0,0,.5))`): the strip on a guest's phone.
- **Dialog** (`box-shadow: 0 24px 60px rgba(0,0,0,.5)`): booth dialogs, over a dark cover.
- **Pool of light** (`radial-gradient(closest-side, rgba(255,247,235,.2), rgba(255,247,235,.07) 55%, transparent)`): behind a strip. It is the only warm tint in the system.

### Named Rules
**The Lit Paper Rule.** A featured strip gets light behind it, from the wall picture or the pool of light, and a drop shadow under it. Buttons and panels get neither.

**The Flat Room Rule.** The room is three 1024x600 pictures: `room-wall.jpg` (wall and shadows), `room-front.png` (clips and the shade on each strip) and `room-strip.jpg` (wall for the result screen and, fainter, for Events). They were rendered once in Blender from a 3D scene. The strip positions, sizes and angles in `web/css/app.css` match that render. Do not move a strip or change a picture without rendering the room again. Nothing is 3D at run time.

**Picture provenance:** all `web/assets/room-*` files are our own renders, made for this project in Blender 5.2. They contain no stock and no AI imagery.

## Shapes

Corners are small: 6px on buttons, fields and keys, 8px on panels, dialogs and selected rows. Strips, QR codes, the live picture and the photo boxes have square corners, because they are paper and pictures. Circles are for the start button, dots, slider knobs and colour swatches.

Icons are plain line drawings with a 2px stroke and round ends. The wordmark is lowercase "piccie", drawn as outlines from Instrument Serif. Use the file, never retype it. The dark screens use the near-white version (`web/assets/piccie-wordmark.svg`); light pages such as the README use the deep red one in `docs/images/`.

## Components

### Buttons
- **Shape:** 6px corners, at least 56px high on the booth, 50px on the setup page and 44px in the designer.
- **Primary:** white with dark lettering. Launch is 84px high.
- **Secondary:** Control charcoal with light lettering.
- **Quiet:** text only, for low-stakes and delete actions.
- **Danger:** Bad Fill with white text, only to confirm a delete.
- **Pressed:** one step darker for white, one step lighter for charcoal, in 180ms. Buttons do not shrink or move. The guest Save button is the exception and moves down 1px.
- **Focus:** a 2px white ring, 2px away. Touch never shows it.
- **Disabled:** faded to 45% on the booth.

### Fields
Control charcoal, no visible border, 6px corners. On the booth the border turns white while typing. The on-screen keyboard is 288px high and covers the bottom; the page is not resized. Its Done key is Pressed charcoal, so it does not compete with the white action.

### Rows of choices
Joined buttons on Control. The chosen one is Second grey with dark lettering, not white, so it does not compete with the main action. In the designer the chosen one is Pressed charcoal.

### Navigation
The rail has the wordmark, Events, Templates, Settings, Wi-Fi, and Power at the bottom. The current item sits on Control. An amber dot marks Wi-Fi when the booth is offline.

### Events and warnings
The picked event is a Panel row. Its strip hangs from a clip on the same lit wall as the result screen, at 40% strength and fading into the ground before the list. Ended events are grey. Under the list is one status place:
- With warnings: one box, "2 warnings. Tap to view", which opens a popup with the full list, worst first. The box turns red only for a storage fault.
- Without warnings: one line, such as "Online on Hartley House. 45 GB free."

Never stack several warning banners, and never put a strip preview on each event.

### Start screen
A white disc in a white ring, 236px across, with "Tap to snap" on one line inside. A thin ring leaves it every 3 seconds. Behind it the event's six newest strips hang on the lit wall, the newest in the largest place. Blank paper hangs in empty places. The wordmark is 68px wide at 35% opacity. There is no event name.

The light breathes every 6 seconds. A tap makes it swell until the screen is white, and the live picture appears out of it.

### Capture
- Three plain boxes with square corners fill with the photos. Each photo goes into its box under the white flash; nothing flies across the screen. The coming one has a 3px white outline.
- Three dots fill. There is no visible "Photo x of 3"; that text is only for screen readers.
- The seconds left are in a 92px dark box in the picture's bottom right corner: 8 seconds for the first photo, 5 for the others.
- A 6px line runs clockwise round the picture and closes when the photo is taken. It is four bars that only scale.
- At 3, 2 and 1 the screen's edges glow, a little more each time. Then the screen flashes white.
- The boxes must not look like a paper strip. Paper first appears on the result screen.

### Result
One layout from the last photo to the end, on the lit wall in full light. The strip hangs from a black clip on the left. Its place, the heading and the card beside it do not move.
- **Waiting:** straight after the last flash the three photos hang on blank paper. Beside them, where the code will be, is a blank pale card (300px) with a band of light passing over it, headed "Nearly ready".
- **Ready:** the finished strip fades in over the photos, and the code fades in on the card's place, headed "Scan to keep it". "Take another" is wall charcoal, with "Starts over in 2:00" under it.
- **Offline:** "Your strip is saved" and a button to connect to Wi-Fi take the code's place.

Do not dim the room or show a circle while the guest waits.

### Guest page
A strip in a pool of light with a clear drop shadow, and one white button, 60px high. On the first visit a matte black printer prints the strip:
- The wordmark is raised on the printer, never pressed in. The strip comes out of a dark slot at 58% size, in three feeds with short stops.
- A grey haze clears from the bottom up as the photos develop.
- The strip drops 8px, the printer lifts away, the strip grows to full size, and the button rises last. It takes 2.05 seconds from when the photo has loaded.

This animation is approved. Keep it as it is. Repeat visits and reduced motion open on the finished strip, and a failed animation must still show the strip and the button.

### Motion on the booth
**The Pi Motion Rule.** The booth runs on a Pi 4. Anything that moves or loops may animate only `transform` and `opacity`. Never use blur filters. Small controls may fade their colour for 180ms when tapped.

**The Rest Rule.** The start screen stops all motion after 60 seconds without a tap, with the light at full (`.motion-idle`). Any new looping animation there must stop too. A spinner or the waiting card's band of light may run only while something loads.

**The Reduced Motion Rule.** Reduced motion ends animations at once. The countdown number still counts; the running line, the filling dot and the edge glow do not animate.

## Do's and Don'ts

### Do:
- **Do** use charcoal #222326 as the ground on every screen and page.
- **Do** give each screen one white action, and make the other buttons charcoal or text.
- **Do** light the strip: light on the wall behind it and a drop shadow under it.
- **Do** keep the start circle's centre at 512,300, with "Tap to snap" on one line inside.
- **Do** keep main booth controls at least 56px high.
- **Do** animate movement with `transform` and `opacity` only, and let the start screen rest after 60 seconds.
- **Do** put all warnings behind one box, worst first.
- **Do** render the room again if a strip on the wall has to move.

### Don't:
- **Don't** use near-black as the ground, or tint the ground with the event's strip colour.
- **Don't** use green, amber or red for anything but state.
- **Don't** put an event name on the start screen.
- **Don't** show "Photo x of 3" or a paper strip on the capture screen.
- **Don't** add live 3D, blur filters or endless motion to the booth.
- **Don't** show a strip preview for every event in the list.
- **Don't** change the guest page's print animation or remove the strip's drop shadow.
- **Don't** load a font, script or stylesheet from another server. The guest page's policy also blocks it.
