---
version: alpha
name: Eidolum site
description: Visual system for eidolum.com, the public pages (home, forecasters, one forecaster, one stock).
brand: ./design/BRAND.md
colors:
  primary: "#212121"
  secondary: "#595959"
  outline: "#DEDEDE"
  surface: "#FFFFFF"
  surface-muted: "#F4F4F4"
  right: "#107932"
  wrong: "#C72B2A"
  dark-primary: "#EBEAEB"
  dark-secondary: "#A2A1A2"
  dark-outline: "#3B3B3B"
  dark-surface: "#171717"
  dark-surface-muted: "#212121"
  dark-right: "#5B9D66"
  dark-wrong: "#DD6D63"
typography:
  display:
    fontFamily: Overpass
    fontSize: 2.375rem
    fontWeight: 800
    lineHeight: 1.05
    letterSpacing: -0.02em
  display-wide:
    fontFamily: Overpass
    fontSize: 3.25rem
    fontWeight: 800
    lineHeight: 1.02
    letterSpacing: -0.025em
  title:
    fontFamily: Overpass
    fontSize: 1.5rem
    fontWeight: 800
    lineHeight: 1.2
    letterSpacing: -0.01em
  lead:
    fontFamily: Overpass
    fontSize: 1.25rem
    fontWeight: 400
    lineHeight: 1.45
  body:
    fontFamily: Overpass
    fontSize: 1.0625rem
    fontWeight: 400
    lineHeight: 1.55
  small:
    fontFamily: Overpass
    fontSize: 0.9375rem
    fontWeight: 400
    lineHeight: 1.45
  number:
    fontFamily: Overpass
    fontSize: 1.5rem
    fontWeight: 800
    lineHeight: 1.15
  result:
    fontFamily: Overpass
    fontSize: 1.0625rem
    fontWeight: 800
    lineHeight: 1.3
  title-wide:
    fontFamily: Overpass
    fontSize: 2rem
    fontWeight: 800
    lineHeight: 1.15
    letterSpacing: -0.015em
  quote:
    fontFamily: Overpass
    fontSize: 1.25rem
    fontWeight: 400
    lineHeight: 1.4
  quote-wide:
    fontFamily: Overpass
    fontSize: 1.625rem
    fontWeight: 400
    lineHeight: 1.35
    letterSpacing: -0.01em
  verdict:
    fontFamily: Overpass
    fontSize: 1.625rem
    fontWeight: 800
    lineHeight: 1
    letterSpacing: -0.02em
  verdict-wide:
    fontFamily: Overpass
    fontSize: 2.25rem
    fontWeight: 800
    lineHeight: 1
    letterSpacing: -0.025em
  figure:
    fontFamily: Overpass
    fontSize: 2.75rem
    fontWeight: 800
    lineHeight: 1
    letterSpacing: -0.03em
  figure-wide:
    fontFamily: Overpass
    fontSize: 4.5rem
    fontWeight: 800
    lineHeight: 0.95
    letterSpacing: -0.035em
spacing:
  grid: 4px
  xs: 4px
  sm: 8px
  md: 16px
  lg: 24px
  xl: 48px
  tap: 44px
  date-margin: 96px
  date-margin-wide: 128px
  verdict-column: 176px
  measure: 40rem
  list: 56rem
  page: 72rem
rounded:
  none: 0px
  control: 4px
components:
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "{colors.surface}"
    typography: "{typography.body}"
    rounded: "{rounded.control}"
    height: 44px
    padding: 16px
  input:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.primary}"
    typography: "{typography.body}"
    rounded: "{rounded.control}"
    height: 44px
    padding: 12px
  entry:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.primary}"
    typography: "{typography.body}"
    padding: 16px
  entry-meta:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.secondary}"
    typography: "{typography.small}"
  result-right:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.right}"
    typography: "{typography.result}"
  result-wrong:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.wrong}"
    typography: "{typography.result}"
  result-close:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.primary}"
    typography: "{typography.result}"
  footer:
    backgroundColor: "{colors.surface-muted}"
    textColor: "{colors.secondary}"
    typography: "{typography.small}"
  dark-button-primary:
    backgroundColor: "{colors.dark-primary}"
    textColor: "{colors.dark-surface}"
  dark-entry:
    backgroundColor: "{colors.dark-surface}"
    textColor: "{colors.dark-primary}"
  dark-entry-meta:
    backgroundColor: "{colors.dark-surface}"
    textColor: "{colors.dark-secondary}"
  dark-result-right:
    backgroundColor: "{colors.dark-surface}"
    textColor: "{colors.dark-right}"
  dark-result-wrong:
    backgroundColor: "{colors.dark-surface}"
    textColor: "{colors.dark-wrong}"
  dark-footer:
    backgroundColor: "{colors.dark-surface-muted}"
    textColor: "{colors.dark-secondary}"
  entry-rule:
    backgroundColor: "{colors.outline}"
    height: 1px
  dark-entry-rule:
    backgroundColor: "{colors.dark-outline}"
    height: 1px
---

# Eidolum site

## Overview

This design system expresses the [Eidolum brand](./design/BRAND.md) on the
public website: the home page, the list of forecasters, one forecaster's page
and one stock's page. The code reads its values from `design/tokens.css`, which
mirrors this file; `design/words.json` holds the shared wording.

The premise is **a public register you can search.** Not a market dashboard
that has been calmed down: an actual register. Every list is a column of dated
entries. Each entry has the date in the margin, who said it, what they said,
and the result word. The page opens with the reader's own question and a search
box, because the reader arrives with one stock or one name in mind.

The audience is a 18 to 40 year-old self-directed investor on a phone, who has
just seen a call and wants to know whether the person is usually right, and an
older reader who checks one analyst on one stock. Both decide alone and distrust
scores they cannot open. So every number on a page sits next to the count it
rests on and a word that says what it is.

The site is quiet. One ink on white paper. No brand hue, no gradient, no
shadow except under a pop-up list, no cards, no icons beside headings, no
charts as decoration. The one memorable thing is the entry: the date in the
margin and the result word, set heavy, in its result colour.

## Colors

One ink on paper; colour appears only where a call is scored.

| Role | Brand color | Value | Origin |
|---|---|---|---|
| `primary` | Ink (mandatory) | `#212121` | Mirrored |
| `surface` | Paper (mandatory) | `#FFFFFF` | Mirrored |
| `right` | Right | `#107932` | Mirrored |
| `wrong` | Wrong | `#C72B2A` | Mirrored |
| `secondary` | none | `#595959` | Derived from Ink (7:1 on paper, Leonardo) |
| `outline` | none | `#DEDEDE` | Derived from Ink (rules only, never text) |
| `surface-muted` | none | `#F4F4F4` | Derived from Paper (footer and hover only) |
| `dark-*` | dark-mode values | see frontmatter | Derived with Leonardo (brand_restart, 2026-12-15) |

- **Primary, Ink:** every word, the logo, the primary button, the lines of a chart.
- **Secondary:** dates, counts, sources, notes. Never the result word.
- **Outline:** the 1 px rule between entries. A 2 px ink rule opens a list (the
  head of the register).
- **Right / Wrong:** only the result word "Right" or "Wrong", and the dot of a
  scored call in a chart if one is ever added. Never a direction (Up, Down),
  never a return, never "beat the S&P 500", never a button or a link. "Close" is
  ink.
- **Company logos and source marks** (Nimrod, 2026-12-17: bring back what the
  old site had): a company's own logo sits on a small white tile next to its
  ticker, in light and dark mode (token `logo-tile`); the YouTube and X marks are
  drawn in ink next to the source words. Switch `logos` in `lib/switches.ts`.
- **Dark mode** follows the phone (Nimrod's pick, 2026-12-14): ground #171717,
  ink #EBEAEB, second #A2A1A2, rule #3B3B3B, Right #5B9D66, Wrong #DD6D63.

## Typography

Overpass only (OFL 1.1, served from our own address). Weights 400, 600, 800.
Tabular figures everywhere a number can line up.

- **Display / display-wide:** the page's one heading (the question on the home
  page, the name of a forecaster or a company). 800 weight, tight leading.
- **Title:** section headings. 800 weight; a section is told apart by its
  heading and the 2 px rule under the heading, not by a box.
- **Lead:** the answer line under a heading and the tally sentence of a record.
- **Body:** everything else a person reads.
- **Small:** dates in the margin, counts, sources, notes.
- **Number:** a figure that heads a row (beat the S&P 500 by, right %), always
  with a label in small under or beside it.
- **Result:** "Right", "Close", "Wrong", "Waiting". 800 weight. Capitalised as
  a result, never all caps.

- **Quote / quote-wide:** the person's own words in an entry (2026-12-15,
  "Same brand, bolder"). Their words are the picture of the register, so they
  are set larger than the text around them.
- **Verdict / verdict-wide:** the result word of an entry. Big enough to read
  across the room; still the word, in its result colour.
- **Figure / figure-wide:** the counts at the head of a record (Right, Close,
  Wrong, Checked on a forecaster; Calls, Said up, Said down, Hold on a stock)
  and the verdict of the home page's opening entry. Figures in ink; only the
  words Right and Wrong above them carry colour.
- **Title-wide:** section headings on desktop.

The scale is deliberately steep: a page has one or two very large things (the
record, the verdict, their words) and everything else is quiet. A page where
everything is body size reads as generated.

No all-caps labels, no letter-spaced eyebrows, no monospace, no italic accent
word in a heading, no highlighted word.

## Layout

- Single column on phones, left aligned. Reading text stays within 40rem; the
  page within 72rem. On desktop (64rem and up) sections and lists run the page
  width: the page is a register, not a phone column in the middle of a screen.
- **Home first screen:** the question, the search box and the counts on the
  left; on the right (below on phones) one real entry set large: "On the
  record, <date>", the verdict in `figure`, their own words in `quote-wide`
  (desktop: `display`), who on which stock, then one small line of what they
  said and how the stock moved. It is the newest checked call with a quote of
  24 to 160 characters, and it is left out of "Just checked" below.
- **The entry** (a call): a two-column grid. The left column (96 px) holds the
  date; the right column holds who or which stock, what they said, what
  happened, and the source link; the result word sits at the right edge of the
  first line. On phones under 360 px the date moves above the entry. On
  desktop it is three columns: date (128 px) | the call | the verdict column
  (176 px: the result word in `verdict-wide`, the checked line under it).
- **The row** (a forecaster in a list): rank in the margin, name and source,
  tally in small, and one number at the right with its label. On desktop the
  list is a table with a head: rank | forecaster | Right | Close | Wrong |
  Checked | the number the list sorts by.
- Section rhythm: 48 px above a section heading, 12 px between heading and the
  list, 16 px inside an entry.
- The search box appears on the first phone screen of the home page and the
  search page; on phones the forecasters list leaves it to the Search tab, so
  its list starts higher. Every page has a search link in the header or tabs.
- Phones get a bottom tab bar (Home, Forecasters, Search, More).

## Elevation & Depth

Flat. The only shadow is under the search suggestions pop-up and the "More" tab
sheet, so they read as on top of the page.

## Shapes

Square by default. Inputs and buttons use a 4 px corner (`rounded.control`).
No pills, no circles, no round avatars.

## Components

- **Search box:** ink 2 px outline, 44 px tall, button "Check the record" in
  ink with paper text. Suggestions list stocks and forecasters.
- **Entry (call row), a line of the register:** date in the margin | name
  and/or stock on the first line (in `lead`, no underline until hover) with
  the result word at the right, in `verdict` and the result colour. Then four fixed fields with small
  second-ink labels and ink values: Said, From, Target, Moved (a waiting call
  drops Moved). Prices from $10 up have no cents;
  values are never cut off. The person's own words
  come right under the first line, before the fields, in `quote` (desktop
  `quote-wide`) with a 2 px ink rule on the left, cut at 180 characters, when
  the API sends them. Last, one small line: "Checked Dec 2, 2026, at about $305" (a
  waiting call: "We check it on Jun 22, 2027"), the
  source link, and "Sealed" only when the API says the call is sealed. No
  explaining sentences inside an entry. Switch `docketEntries` (off = the
  older sentence entry).
- **Forecaster row:** whole row is one link, at least 44 px. Name and the
  number the list sorts by on line one, who they are on line two, then the
  record as four aligned columns: "46 right", "7 close", "41 wrong", "of 94"
  (number in ink, word in second ink; the list head says what the list
  counts, e.g. the last 30 days).
- **Record line:** "31 right, 6 close, 15 wrong on 52 checked calls" then the
  percentage with "(close counts half)".
- **Names in lists:** a forecaster's name or a ticker that heads a row is
  bold and not underlined; it underlines on hover and focus. Links inside a
  sentence stay underlined.
- **Section heads:** heading and 2 px ink rule only (`title`, desktop
  `title-wide`). No sentence under a
  heading that repeats it; say what a number means once, in the list head.
- **Buttons:** primary = ink fill; secondary = ink outline. Text says what
  happens ("Check the record", "Follow by email", "Older calls").
- **Charts:** plain SVG, ink line for the forecaster, dashed second-ink line for
  the S&P 500, two labelled ends. No fill, no gradient.
- **Notes:** "This is their record, not advice." in small second ink.

## Do's and Don'ts

- MUST use `Overpass` as primary font
- MUST use border-radius 0px or 4px only
- MUST use 4px grid for spacing
- MUST put the number of checked calls next to every percentage
- MUST say "close counts half" next to an accuracy percentage
- MUST give every input and button a visible or accessible name
- NEVER colour a direction, a return or a link green or red
- NEVER use the word "experts", "top picks", "locked" or "Most accurate" in the UI
- NEVER rank a "best" list on fewer than 30 checked calls (the API steps down with a note when a list is too short)
- NEVER use a gradient, glow, drop shadow on content, cream ground or a highlighted headline word
- NEVER append an arrow to link text or join metadata with middle dots
