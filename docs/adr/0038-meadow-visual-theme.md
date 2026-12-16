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
  - Eight original illustrations in `ui/img/`, drawn in code by
    `scripts/gen_ui_images.py` with layered gradients, haze and soft shadows.
  - They need no licence and weigh 3 to 15 KB each.
  - Any one can be replaced by a photo under the same name; pages crop with
    `object-fit: cover`.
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
- The pictures are illustrations, not photographs. A firm that wants photographs can
  drop licensed images in place.
