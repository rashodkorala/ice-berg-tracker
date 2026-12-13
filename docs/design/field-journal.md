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
| Big titles only | Big Shoulders (optical size 72, the Display cut), 800 | Uppercase, line height 0.86 to 0.9. Landing title 80px desktop (it must fit OBSERVATORY in the 380px column), 112px tablet and `min(18.5vw, 84px)` phone; page titles 64px desktop and 48px phone (`.page-title`); the map title is 48px desktop and 40px phone, to leave the map its height; the berg card title is 64px and 48px; status messages are 40px. |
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

## Motion

Pages stand still; the only animations are colour changes on hover, the map flying between the coast and the whole survey, and one transition.
The transition plays when "Explore the map" or the whole-survey line on the front page is clicked: it turns the coast chart into the map, like turning to a larger plate of the same chart.
In the first half the front page's words fade out while the chart moves and resizes into the map's own rectangle; in the second half the chart cross-fades into the drawn map, and the map page's header fades in over the whole turn.
The front page preloads the map page with its scan and the map's code, so the turn can start on the drawn map.
The turn waits for the map's first tiles for at most 600ms (`MAP_DRAWN_LIMIT_MS` in `apps/web/src/components/landing/ToMapLink.tsx`); past that it plays into the map page as it is, and the scan and tiles fill the map area in place.
It lasts 550ms on one ease, `cubic-bezier(0.4, 0, 0.2, 1)`, set as `--turn-duration` and `--turn-easing` in `apps/web/src/styles/globals.css`, with no bounce, blur or overshoot.
It applies to those two links only; the nav, the footer, other pages and the browser's Back button navigate plainly.
Browsers without view transitions, and visitors who ask for reduced motion, get the plain navigation.
A transition the browser skips still navigates once, and a second click while it plays does nothing.

## Voice

Observational, restrained, geographically specific, quietly technical.
Every number and claim on a page is computed from real data at request time; never hardcode counts, dates or observations.
When data is missing or the API is down, say so plainly and offer a retry.

## Names and routes

The brand is **Iceberg Observatory**: nav, footer, `<title>` and metadata.
The landing headline is the brand, **ICEBERG OBSERVATORY**, on two lines.
"ICEBERG ALLEY" is a place label on the landing chart, the name of the water being surveyed, and the one place name shown at every width.

| Label | Route | Page title |
|---|---|---|
| Map | `/map` | MAP |
| Weekly report | `/dashboard` | WEEKLY REPORT |
| About | `/about` | ABOUT |
| Iceberg or ship | `/classify` | ICEBERG OR SHIP? |

The nav and the footer's Explore column list Map, Weekly report and About, in that order.
"Iceberg or ship" is not in the nav: it is linked from the About page and from the footer's Project column.

## Off this coast

The focus in `apps/web/src/lib/alley.ts` is the single definition of "off this coast": `inFocus`, `countOffCoast` and `coastSubjectBounds` all derive from it, so the pages cannot disagree.
The map opens on the coast's subject, the bounds of the six towns and this week's bergs inside the focus, with every detection still drawn.
The fit pads by 7.5% of the map's smaller side, between 24 and 48px, plus the zoom control's 44px on the left, and never zooms in past 6.
A header button flies the map to the whole survey and back to that same view.
Every page that shows the whole-survey count shows the coast count with it: the map header sentence and the first two stats of the Weekly report.
The Weekly report's charts and table cover the whole survey, and a line under "Size and position" says so.

## The landing page

- Each side carries one idea.
  The right column is what the site is: the headline, the tagline at 22px, one muted 16px line of background ("Every year, icebergs drift south from Greenland on the Labrador Current."), and the key and scale bar at its foot.
  The left column is this week: the survey date tag, the count, the whole-survey line, the observation, and the two buttons.
- The count is a figure: the number alone in 60px mono `ink`, with "ICEBERGS OFF THIS COAST" beside it ("ICEBERG" when it is 1).
- Under it, "2,112 across the whole survey" gives the whole-survey count from the same API answer and links to the map, so the front page shows both numbers together like the other pages.
- Below 1200px both columns dissolve into one sequence: headline, tagline (19px on phones), the chart, its key, the date tag and count, the observation, the buttons, and the background line last.
  The chart starts within the first 300px on a 375px phone.

## The landing chart

- Static geometry (coastline, distance rings, towns, place names, the current) comes from `apps/api/scripts/build_alley_chart.py`, which writes `apps/web/src/lib/alley-chart.json`.
  Rerun it with the OSM land-mask parquet when the frame or the places change.
- The projection is Lambert azimuthal equal-area centred on 55.0° W 51.2° N; its constants live in the asset, and `apps/web/src/lib/alley.ts` reads them.
- The surveyed stretch (the focus) is 1600 by 1100 km; the coast is drawn over a 3000 by 1900 km frame around it.
- The chart fills the screen with the focus up to 0.9 CSS px per km (a 1440 px wide screen), then stops growing, so wider screens show more coast instead of a bigger one.
- On screens of 1200px and wider the subject (the six towns and the current) is fitted into the free middle column between the page's text columns, then shifted 64px right of centre (`SUBJECT_SHIFT_RIGHT_PX`).
  The right column is empty below its tagline, so the chart leans that way and the left column's text gets open water beside it.
- Berg dots come from the live API and are projected in the browser.
- Berg dots are solid `ink` circles of 6px radius with a 2px `paper` outline, and they are the chart's last layer, so nothing is drawn over them.
- Town labels move to keep the dots clear: each tries its usual spot, one step (18px, or 32px for Torbay's two-line label) above, one below and mirrored to the left, then two steps above and below, and takes the first spot whose words and leader cover no dot, town or other label.
  If every leader crosses a dot, the first spot whose words are clear wins; if none is clear, the label keeps its usual spot.
  On screens of 1200px and wider the words also stay inside the free middle column, clear of the page text.
  ICEBERG ALLEY, the Labrador Current label and the other place names never move.
- Chart labels are sized in CSS pixels and redrawn when the chart's on-screen scale changes.
- Rings alternate solid and dotted from the coast out: 10 km solid, 30 km dotted, 60 km solid, 100 km dotted.
- Town labels are names only, with no coordinates; Torbay alone has a second line, "NEAR ST. JOHN'S".
- Place names and Torbay's second line are hidden on phones (chart narrower than 760px).
- ICEBERG ALLEY is set like the other place names (13px mono, 0.5em letter-spacing, `ink`) but at 0.85 opacity instead of 0.4, in the open sea east of the current between St. Anthony and Twillingate.
  It is never hidden: on charts narrower than 760px it moves north of the Labrador Current label and breaks onto two lines.
- The rings are texture: neither labelled on the chart nor explained in the key.
- A one-line key names the marks: a dot sample with "Iceberg this week" and a dashed orange sample with "Labrador Current", both drawn with the chart's own classes.
  On screens of 1200px and wider it is the first line of the scale bar block; below that it sits right under the chart, at the page padding.
- The count is the detections inside the focus.
  Only those bergs are drawn, so the dots always match the count.
  The observation names the southernmost detection, the nearest to one of the six towns, and adds "north of the island of Newfoundland" only when every detection is north of 51.65° N (Cape Norman).

## The berg card

A specimen sheet: class title, berg id in mono, a plain-words description from the detection, the facts table, the 3D plate, three icon rows, a mono note and the visitor photos.
It is a dialog on desktop and a bottom sheet on phones, and it has no map.
The description names the nearest place within 300 km from `apps/web/src/lib/places.ts`; out at sea it names none.
The 3D plate (`apps/web/src/lib/berg-plate.ts`, plain three.js) is an illustration: berg mesh with ink outlines beside a paper-coloured 300 m container ship, a faint grid of 50 m squares, a dimension line with the berg's real length, drag to turn, no shadow.
It renders only on a drag or a resize.
The icon rows are one component (`apps/web/src/components/berg-card/BergCardIcons.tsx`) so hand-drawn SVGs on the same 54 by 40 box can replace them in one place.

## The footer print

The footer ends in the owner's photograph of Torbay, printed as a two-colour dither in `ink` on paper.
The file is `apps/web/public/img/footer-torbay.png`, 1100 by 440 px, and its path is the one constant `FOOTER_IMAGE` in `apps/web/src/components/SiteFooter.tsx`.
The source photograph is the owner's own and is kept outside the repo.
The print was made from `apps/api` with:

```
uv run python scripts/dither_print.py <the owner's photograph> ../web/public/img/footer-torbay.png 1100 --crop 5:2 --at 0.5:1 --local 80 --gamma 0.55
```

The crop is the full width of the photograph from the treeline down to the sea, and it prints about 36% ink.
The caption reads "Torbay · 47.66° N 52.73° W", the town's coordinates from the landing chart, not the spot where the camera stood.
The print is never shown smaller than its own pixels, because shrinking a dither drops its dots.
In a footer narrower than 1100px it shows at its own pixels, centred and cut at the sides, and on phones it is cut to its lower 340px.
In a wider footer it is scaled up to fill the width.

## Not yet confirmed by the owner

- The three line icons on the berg card, which the owner will hand-draw.
- The map basemap: Esri's light grey canvas, tinted toward paper with a CSS filter.
- The places the berg card measures distance from, listed in `apps/web/src/lib/places.ts`.
- The phone Menu button, which the mockup did not have (it hid the nav links on phones).
