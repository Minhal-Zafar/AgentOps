# Replay site design (docs/)

Reference: workinggroup.studio (Framer gallery "workinggroup.studio"). Follow its layout and
hover behaviour; use our own content, free fonts, no copied images or copy.

## Tokens (read from the live site)

| Token | Value | Use |
|---|---|---|
| paper | `#F7F2E6` | page background |
| olive | `#71742E` | headings, buttons, overlays, rules |
| forest | `#243308` | body text, dark section, hovered arrow pill |
| sage | `#DEE2C4` | card footer panels, light icon tiles |
| moss | `#BDC178` / `#C4CB95` | secondary fills |
| lime | `#EEFF41` / `#F8FFB2` | accent dots, soft glow behind images |
| cream | `#FFFCF5` | floating cards |
| ember | `#EE7B4C` | rare accent (orange glow in dark section) |

Fonts (theirs are commercial, so free substitutes):
- display wordmark (Sharp Earth, wide geometric): **Unbounded** or **Syne**
- large serif statements (Feature Deck): **Instrument Serif** / **Newsreader**
- UI sans (Mallory): **Figtree**
- labels, tags, eyebrow text (Geist Mono, uppercase, tracked): **Geist Mono**

## Layout

- Sticky header: olive hamburger pill left, wordmark center (shrinks from the giant hero wordmark
  on scroll), row of white circular icon pills right.
- Hero: giant olive wordmark, two-tone sans tagline bottom-left (2nd line lighter olive),
  floating cream "FEATURED" card bottom-right with thumbnail.
- Big rounded (≈48px radius) sage frame with an image cut into a double-circle shape, mono words
  around the edges.
- Section eyebrow: small icon + uppercase mono label, centered, then a centered serif paragraph and
  a pill button.
- Work: one full-width card, then 2-up cards (image top, sage footer with sans title, mono tags,
  arrow circle), then a list of rows (rounded thumbnail, title, mono tags, arrow) split by olive
  hairlines.
- Dark forest rounded panel for the "process" diagram (glow + dots legend).
- Capabilities: huge sans rows with a line icon left and a small square arrow tile right.

## Hover behaviour (must match)

1. **Header icon pills**: white circle → fills olive, icon turns paper, uppercase mono label fades
   in under it.
2. **Big work cards**: image gets an olive overlay (~90% opacity) that fades in; a white serif
   one-line tagline appears top-left over the dimmed image. Footer panel stays.
3. **List rows**: round olive arrow → stretches into a wider dark forest pill.
4. **Pill buttons** ("Work with us"): the arrow circle at the right end stretches/slides.
5. **Capability rows**: arrow tile goes light sage → solid olive with paper icon.
6. **Hamburger pill**: the bar inside slides.
All transitions are soft (~250–350ms ease-out), no bounce.

## Mapping to AgentOps content

- Hero wordmark "AgentOps"; tagline "Incident response agents / tested on a real cluster".
  Featured card = best replay.
- Image frame → cluster diagram (3 nodes) instead of a photo.
- Work cards → scenario replays (title = scenario, tags = fault type, hover tagline = root cause
  the agent found). List rows = remaining scenarios with PASS/FAIL.
- Dark panel → eval chart (plan-act vs reflect: success, steps, tokens).
- Capabilities rows → plan / act / reflect / approve.
