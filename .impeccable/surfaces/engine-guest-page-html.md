---
version: 1
slug: "engine-guest-page-html"
primary_target: "engine/guest_page.html"
related_targets: ["engine/r2.py"]
---

# Guest strip page

Scope: the page a guest opens from the booth's QR code (`engine/guest_page.html`, rendered by `R2Uploader._session_html`), and the event download page the operator shares (`R2Uploader._gallery_html`). Visitor mode: Experience.

Audience and job: a party guest on their own phone, often on weak mobile data in a dim venue, saves their 2x6 strip. Repeat visits (next morning) are for re-saving.

Constraints: one self-contained document under the existing CSP (inline style and script only, `img-src https:`, no fonts, no external files); keep the iOS share-sheet save flow and the `<a id="download-strip" ... href="...">` markup that `verify_guest_download` parses. First visit only plays the print; repeat visits and reduced motion open on the finished state. Whole sequence must land the photo within about 2.5 s of the image arriving. The wordmark on the printer is raised, never pressed in. Not cartoony.

User decisions (2026-12-31): the strip has a clear drop shadow on the phone; near-black was too dark, so the ground is a softer charcoal.

## Direction contract

THESIS: The strip is printed for you by the black booth you just stood in, then hangs in the light. It refuses the category default of a photo on a plain page with a download bar underneath.

OWN-WORLD: The booth's charcoal wall with one soft pool of light behind the strip, a matte black printer body with the piccie wordmark raised on it, a dark slot, a white print that casts a real shadow on the wall, and one white Save button with dark lettering. System UI type, no ornaments, no colour besides the photo.

STORY: The guest sees their strip arrive physically, footer first, each photo developing out of a haze. The paper drops free, the printer lifts away, the strip settles at full height in the light, and Save to Photos appears. They save it.

FIRST VIEWPORT: The printer end spans the top 140px, wordmark centred above the slot. The strip comes out of the slot opening itself at about 58% scale. End state: strip centred at full available height with its shadow on the wall, white Save button 60px high pinned at the bottom.

FORM: After hours carried onto the developing print the user already approved, position 1 on the ordered list. seed:42ea2b9ffa54e26d

Signature interaction and motion: three stepped feeds with mass, a develop gradient clearing bottom-up, an 8px release drop, then the printer lifts on ease-in while the strip zooms on ease-out; the button rises last.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
