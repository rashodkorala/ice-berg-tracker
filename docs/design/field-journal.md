# Field journal: the website's design rules

The website reads like a field survey printed on paper: cream paper, cobalt ink lines, mono labels, and big condensed titles.
These rules hold for every page.
The code is the source of truth for how a page looks; this file says what the code must obey.
Tokens live in `apps/web/tailwind.config.ts` and `apps/web/src/styles/globals.css`, and nowhere else.

## Colour

| Token | Value | Use |
|---|---|---|
| `paper` | `#F1ECE1` | Page background. |
| `paper-2` | `#E8E1D2` | Quiet fills: table stripes, the map before tiles load, placeholders. |
| `sheet` | `#F6F3EC` | The berg card, popups, and any raised sheet of paper. |
| `ink` | `#1F3A9E` | Cobalt ink: chart lines, berg dots and markers, figures, links. |
| `ink-soft` | `rgba(31,58,158,.45)` | Faint ink: secondary chart lines, link underlines. |
| `char` | `#1C1F24` | Text and dark pills. |
| `muted` | `#62666D` | Secondary text and mono labels. |
| `rule` | `#CBC2B0` | Hairlines, table rules, chart grids. |
| `accent` | `#E0532C` | Orange, only for "you are here", the current, and pins. Use it sparingly. |

The footer has its own blue-on-cream set from the mockup: panel `#F6F1E5`, heading text `#22336F`, link text `#3A4B85`.

No colour may sit below 4.5:1 contrast for body text on its background.
The mockup's card greys (`#8C93A0`) failed that on `sheet`, so the card uses `muted` instead, and its slate text (`#3B4658`) became `char` to stay inside the palette.

## Type

| Role | Face | Setting |
|---|---|---|
| Big titles only | Big Shoulders (optical size 72, the Display cut), 800 | Uppercase, line height 0.86 to 0.9. Landing title 80px desktop (it must fit OBSERVATORY in the 380px column), 112px tablet and `min(18.5vw, 84px)` phone; page titles 64px desktop and 48px phone (`.page-title`); the atlas title is 48px desktop and 40px phone, to leave the map its height; the berg card title is 64px and 48px; status messages are 40px. |
| Text | Google Sans, 400 to 600 | 15 to 22px, line height 1.4 to 1.6. |
| Labels | Google Sans Code, 400 to 600 | Uppercase, letter-spacing 0.14em, 10 to 11px. Figures are 15 to 18px with letter-spacing 0.1em. |

Google Sans and Google Sans Code are self-hosted from `apps/web/src/fonts` under the SIL Open Font License.
Big Shoulders comes through `next/font/google`, which downloads it at build time and serves it from the site.
Google Fonts now serves Big Shoulders Display as Big Shoulders with an optical-size axis; the `.display` class pins it at 72.
The mockup's surfaces (landing poster, berg card, footer) keep the browser's `normal` line height, as the mockup did.

## Shapes

- Buttons are pills with an arrow: dark (`.pill-dark`, `char` fill, white text) or outline (`.pill-line`, 1.5px `char` border), 13px by 22px padding, 15px text, then the drawn `<Arrow />`.
  Google Sans has no arrow glyph, so a typed `→` would fall back to a different face on every platform.
- Tags (`.tag`) are pills with a 1.5px `char` border and a mono label inside.
- Lines are thin: 1px rules, 1.5px for the heavier rule above a block.
- Leader lines from a label to its point are dotted (`2 4` dash).
- No drop shadows, no gradients, no rounded "card" blobs.
  The two exceptions are the gradient mask that fades the footer image in, and the 2px fold creases on the landing poster.
- A faint paper grain covers every page.
- The current page is marked in the nav with a small orange dot. On phones the nav links sit behind a Menu button.

## Voice

Observational, restrained, geographically specific, quietly technical.
Every number and claim on a page is computed from real data at request time; never hardcode counts, dates or observations.
When data is missing or the API is down, say so plainly and offer a retry.

## Names and routes

The brand is **Iceberg Observatory**: nav, footer, `<title>` and metadata.
The landing headline is the brand, **ICEBERG OBSERVATORY**, on two lines.
"ICEBERG ALLEY" is a place label on the landing chart, the name of the water being surveyed, and the one place name shown at every width.

| Label (nav and footer) | Route | Page title |
|---|---|---|
| Atlas | `/map` | ATLAS |
| Weekly report | `/dashboard` | WEEKLY REPORT |
| Iceberg or ship | `/classify` | ICEBERG OR SHIP? |
| About | `/about` | ABOUT |

## The landing chart

- Static geometry (coastline, distance rings, towns, place names, the current) comes from `apps/api/scripts/build_alley_chart.py`, which writes `apps/web/src/lib/alley-chart.json`.
  Rerun it with the OSM land-mask parquet when the frame or the places change.
- The projection is Lambert azimuthal equal-area centred on 55.0° W 51.2° N; its constants live in the asset, and `apps/web/src/lib/alley.ts` reads them.
- The surveyed stretch (the focus) is 1600 by 1100 km; the coast is drawn over a 3000 by 1900 km frame around it.
- The chart fills the screen with the focus up to 0.9 CSS px per km (a 1440 px wide screen), then stops growing, so wider screens show more coast instead of a bigger one.
- Berg dots come from the live API and are projected in the browser.
- Berg dots are solid `ink` circles of 6px radius with a 2px `paper` outline, and they are the chart's last layer, so nothing is drawn over them.
- Town labels move to keep the dots clear: each tries its usual spot, one step (32px, 18px on phones) above, one below and mirrored to the left, then two steps above and below, and takes the first spot whose words and leader cover no dot, town or other label.
  If every leader crosses a dot, the first spot whose words are clear wins; if none is clear, the label keeps its usual spot.
  On screens of 1200px and wider the words also stay inside the free middle column, clear of the page text.
  ICEBERG ALLEY, the Labrador Current label and the other place names never move.
- Chart labels are sized in CSS pixels and redrawn when the chart's on-screen scale changes.
- Rings alternate solid and dotted from the coast out: 10 km solid, 30 km dotted, 60 km solid, 100 km dotted.
- Place names and town coordinates are hidden on phones (chart narrower than 760px).
- ICEBERG ALLEY is set like the other place names (13px mono, 0.5em letter-spacing, `ink`) but at 0.85 opacity instead of 0.4, in the open sea east of the current between St. Anthony and Twillingate.
  It is never hidden: on charts narrower than 760px it moves north of the Labrador Current label and breaks onto two lines.
- The rings are explained in a line under the scale bar, not labelled on the chart, so their labels never crowd the towns.
- A one-line key names the marks: a dot sample with "Iceberg this week" and a dashed orange sample with "Labrador Current", both drawn with the chart's own classes.
  On screens of 1200px and wider it is the first line of the scale bar block; below that it sits under the chart and above the intro, at the page padding.
- The count is the detections inside the focus, zero-padded. Only those bergs are drawn, so the dots always match the count.
  The observation names the southernmost detection, the nearest to one of the six towns, and adds "north of the island of Newfoundland" only when every detection is north of 51.65° N (Cape Norman).

## The berg card

A specimen sheet: class title, berg id in mono, a plain-words description from the detection, the facts table, the 3D plate, three icon rows, a mono note and the visitor photos.
It is a dialog on desktop and a bottom sheet on phones, and it has no map.
The description names the nearest place within 300 km from `apps/web/src/lib/places.ts`; out at sea it names none.
The 3D plate (`apps/web/src/lib/berg-plate.ts`, plain three.js) is an illustration: berg mesh with ink outlines beside a paper-coloured 300 m container ship, a faint grid of 50 m squares, a dimension line with the berg's real length, drag to turn, no shadow.
It renders only on a drag or a resize.
The icon rows are one component (`apps/web/src/components/berg-card/BergCardIcons.tsx`) so hand-drawn SVGs on the same 54 by 40 box can replace them in one place.

## Not yet confirmed by the owner

- The footer photo: `public/img/footer-harbour.png` is a placeholder, marked as one on the page.
  The source is one constant, `FOOTER_IMAGE` in `apps/web/src/components/SiteFooter.tsx`; set `FOOTER_IMAGE_IS_PLACEHOLDER` to false with the real photo, dithered with `apps/api/scripts/dither_print.py` at 1100 px wide.
- The three line icons on the berg card, which the owner will hand-draw.
- The Atlas basemap: Esri's light grey canvas, tinted toward paper with a CSS filter.
- The places the berg card measures distance from, listed in `apps/web/src/lib/places.ts`.
- The phone Menu button, which the mockup did not have (it hid the nav links on phones).
