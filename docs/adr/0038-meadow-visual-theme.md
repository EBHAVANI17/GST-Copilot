# 38. Meadow visual theme for the landing page, sign-in and app

Date: 2026-12-16
Status: Accepted

## Context

The product owner asked for a warmer look: a framed page over a sky background,
big pixel-style headings, rounded picture cards and a green, brown and cream palette.
The same look should carry into the sign-in screen and the pages inside the app.

## Decision

- **Palette:**
  - Green #6BAF5D is used for accents only.
  - Buttons and links use #3F7A36, which is AA on white and on cream (#FBF5EC).
  - Brown #B57A4E / #9A5F2E, cream #F5E6D3 and sky #A7D8FF fill out the palette.
- **Type:**
  - Pixelify Sans for display headings and the brand; Inter for everything else.
  - Both fonts are OFL-licensed. They are served from `ui/fonts/`, with their licence
    files, so no request goes to a third-party font host.
  - Ligatures are off in the pixel face, because "fi" fuses.
  - Figures always use Inter, because the pixel face draws 5 much like S.
- **Pictures:**
  - Photographs of people at work come from Pexels and are free to use under the
    Pexels licence. They are used in the hero, the about section, the quote band,
    the sign-in panel and the app banners for people pages. Sources are listed in
    `ui/img/CREDITS.txt`.
  - GST illustrations are drawn in code by `scripts/gen_ui_images.py`. They show a
    tax invoice with the CGST and SGST split, a GSTR-3B marked filed, the due-date
    calendar, an ASMT-10 notice, a GSTR-2B match and the CGST Act. The featured-tool
    cards and the tool tabs use them.
  - Any picture can be replaced by another licensed one under the same name.
- **Landing page:** hero with a wave-edged picture, about section, featured tools,
  feature grid, Notice Desk spotlight, quote band, steps, security, FAQ and CTA.
- **App:**
  - `theme.css` loads last and overrides tokens and shapes only. The app's markup
    and behaviour are unchanged.
  - `banner.js` shows a title, a line of help and a picture for the open tab. On the
    dashboard it shows the date and a greeting with the user's first name.
  - The dark theme keeps the same structure, in forest tones.
- `pyproject.toml` ships `ui/fonts/*` and `ui/img/*`. The Docker build fails if
  they are missing.

## Consequences

- Restyling is one file (`theme.css`); removing its `<link>` restores the previous look.
- The photographs are stock images. A firm can drop in photos of its own team under
  the same file names.

## Update: full-screen landing page with motion

The landing page no longer sits in a framed card on a sky background. It runs edge to edge on
the paper colour, and content stays in a centred 1224px column (`--gutter`). The hero fills
the first screen and has moving graphics behind it: slowly drifting soft colour blobs, a faint
ledger grid, a canvas network of connected points that reaches toward the pointer, and GST
form tags that float up in the margins. The hero text rises in line by line, the photo slowly
zooms and tilts toward the pointer, the figures on the demo cards count up, and a dark band
of the forms the product covers scrolls sideways. Lower sections reveal as they scroll into
view. Everything is pure CSS and a small script with no library. The canvas pauses when the
hero is off screen, and all motion is switched off for visitors who ask for reduced motion.
The signed-in app keeps its framed layout.
