---
name: Cinematic Noir
colors:
  surface: '#13131a'
  surface-dim: '#13131a'
  surface-bright: '#393841'
  surface-container-lowest: '#0e0e15'
  surface-container-low: '#1b1b22'
  surface-container: '#1f1f26'
  surface-container-high: '#2a2931'
  surface-container-highest: '#34343c'
  on-surface: '#e4e1ec'
  on-surface-variant: '#e2bebf'
  inverse-surface: '#e4e1ec'
  inverse-on-surface: '#303038'
  outline: '#a9898a'
  outline-variant: '#5a4042'
  surface-tint: '#ffb2b7'
  primary: '#ffb2b7'
  on-primary: '#67001c'
  primary-container: '#fc536d'
  on-primary-container: '#5b0017'
  inverse-primary: '#b71d3f'
  secondary: '#cdbdff'
  on-secondary: '#370096'
  secondary-container: '#5203d5'
  on-secondary-container: '#c0acff'
  tertiary: '#c6c4df'
  on-tertiary: '#2f2e43'
  tertiary-container: '#908ea8'
  on-tertiary-container: '#28283c'
  error: '#ffb4ab'
  on-error: '#690005'
  error-container: '#93000a'
  on-error-container: '#ffdad6'
  primary-fixed: '#ffdadb'
  primary-fixed-dim: '#ffb2b7'
  on-primary-fixed: '#40000e'
  on-primary-fixed-variant: '#91002b'
  secondary-fixed: '#e8deff'
  secondary-fixed-dim: '#cdbdff'
  on-secondary-fixed: '#20005f'
  on-secondary-fixed-variant: '#4f00d0'
  tertiary-fixed: '#e2e0fc'
  tertiary-fixed-dim: '#c6c4df'
  on-tertiary-fixed: '#1a1a2e'
  on-tertiary-fixed-variant: '#45455b'
  background: '#13131a'
  on-background: '#e4e1ec'
  surface-variant: '#34343c'
typography:
  display-lg:
    fontFamily: Space Grotesk
    fontSize: 64px
    fontWeight: '700'
    lineHeight: '1.1'
    letterSpacing: -0.02em
  headline-lg:
    fontFamily: Space Grotesk
    fontSize: 40px
    fontWeight: '600'
    lineHeight: '1.2'
    letterSpacing: -0.01em
  headline-lg-mobile:
    fontFamily: Space Grotesk
    fontSize: 32px
    fontWeight: '600'
    lineHeight: '1.2'
  headline-md:
    fontFamily: Space Grotesk
    fontSize: 24px
    fontWeight: '500'
    lineHeight: '1.3'
  body-lg:
    fontFamily: Inter
    fontSize: 18px
    fontWeight: '400'
    lineHeight: '1.6'
  body-md:
    fontFamily: Inter
    fontSize: 16px
    fontWeight: '400'
    lineHeight: '1.5'
  label-sm:
    fontFamily: Inter
    fontSize: 12px
    fontWeight: '600'
    lineHeight: '1'
    letterSpacing: 0.05em
rounded:
  sm: 0.25rem
  DEFAULT: 0.5rem
  md: 0.75rem
  lg: 1rem
  xl: 1.5rem
  full: 9999px
spacing:
  container-max: 1440px
  gutter: 24px
  margin-desktop: 64px
  margin-mobile: 20px
  stack-sm: 8px
  stack-md: 16px
  stack-lg: 32px
  section-gap: 80px
---

## Brand & Style
The design system is engineered for a high-end, immersive streaming experience. It targets a tech-savvy audience that values cinematic aesthetics and fluid motion. The brand personality is bold, futuristic, and high-energy, evoking the excitement of a darkened theater.

The visual style is **Glassmorphism**, characterized by translucent layers that sit atop a deep, atmospheric background. We utilize subtle radial glows to create a sense of depth and focus, ensuring the UI feels alive rather than static. Every interaction should feel like a light-based transition, maintaining a sleek, premium, and futuristic tone.

## Colors
The palette is centered on a deep, near-black foundation (`#0B0B12`) to allow content posters and vibrant accents to pop. 

- **Primary Accent (Hot Coral):** Used for all primary calls to action, active navigation states, and interactive hover glows. This color represents the "heat" of the entertainment.
- **Secondary Accent (Electric Violet):** Exclusively reserved for "LIVE" indicators and real-time event markers to distinguish them from static content.
- **Surface Strategy:** Backgrounds utilize radial gradients starting from the center-top or behind active cards to prevent the dark mode from feeling "flat."

## Typography
The system employs a dual-font strategy. **Space Grotesk** is used for headings to provide a technical, futuristic edge with its unique geometric apertures. **Inter** is used for all body text and metadata to ensure maximum legibility at small sizes against dark backgrounds.

Maintain high contrast for headlines (White) and slightly reduced opacity for secondary body text (80% White) to establish a clear information hierarchy.

## Layout & Spacing
This design system uses a **fluid grid** with generous internal spacing to mimic a cinematic widescreen experience. 

- **Desktop:** 12-column grid with 24px gutters and 64px side margins. 
- **Mobile:** 4-column grid with 16px gutters and 20px side margins.
- **Rhythm:** Use a baseline of 8px for all spatial increments. Section gaps should be wide (80px+) to allow the "glow" aesthetics to breathe without clutter. Content reflows from horizontal carousels on desktop to vertical stacks or smaller side-scrolling rows on mobile.

## Elevation & Depth
Depth is created through transparency and light rather than traditional shadows.
- **Glass Layers:** Surfaces use a background blur (12px to 20px) and a semi-transparent fill.
- **Borders:** Every glass element features a 1px solid border at 12% white to define its edges against the dark background.
- **Glows:** High-elevation elements (like hovered cards) cast a soft, 32px-radius radial glow using the Primary Hot Coral color at 20% opacity.
- **Z-Index:** The sticky search pill always occupies the highest elevation layer with a stronger blur effect (30px) to maintain legibility over moving video content.

## Shapes
The shape language is consistently "Rounded" to soften the futuristic aesthetic and make it feel approachable. 

- **Standard Radius:** 16px (1rem) for all content cards, modals, and container surfaces.
- **Pill Radius:** Used for the Search bar and secondary buttons to create a distinct interactive silhouette.
- **Interactive States:** When a card is hovered, it should subtly scale (e.g., 1.05x) while maintaining its 16px corner radius.

## Components

### Buttons
- **Primary:** Solid Hot Coral (`#E94560`) with white text. On hover, add a 15px outer glow in the same color.
- **Secondary:** Glassmorphic background with a 1px white border. 
- **Pill Search:** A sticky, center-aligned pill at the top of the viewport. Use a high backdrop blur and a search icon on the left.

### Cards
- **Media Cards:** 16px rounded corners. On hover, the 1px border brightens to 40% white and a subtle coral glow appears behind the card.
- **Metadata:** Title in Space Grotesk, secondary info (year, duration) in Inter at 60% opacity.

### Badges & Status
- **LIVE Badge:** Electric Violet (`#7C4DFF`) background. Features a small "pulse" animation—a scaling circle behind the badge that echoes the violet color at 0% to 40% opacity.
- **Category Chips:** Small glassmorphic pills with 8px horizontal padding.

### Input Fields
- Dark, translucent backgrounds with 1px borders. Upon focus, the border transitions to Hot Coral and the glow effect is activated.