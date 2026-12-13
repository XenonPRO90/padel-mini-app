// FCE's own visual system, from the sponsor's brand book in Figma
// ("Branding-FCE": Color Palette, Typography & Layout, Presentation System).
// Used only on surfaces that belong to the sponsor — the cup page, the strip
// above the tab bar, the badge, the admin tools — so the club's paper stays
// the club's everywhere else.
//
// Book rules carried over: Inter (bold for heads, regular for text), a
// minimal blue palette where navy dominates and FCE Blue marks actions and
// key figures, light neutrals for space, soft wave backgrounds, rounded
// cards, an 8pt rhythm, and a short blue rule under a heading.

export const FCE = {
  navy: '#071B53',     // Deep Navy — headlines, primary text
  blue: '#2468FF',     // FCE Blue — actions, key numbers, accents
  sky: '#67C6FF',      // Sky Blue — secondary accent, gradients
  ice: '#EAF3FF',      // Ice Blue — tinted grounds, chips
  gray: '#6C768A',     // Cool Gray — supporting text
  white: '#FFFFFF',
  // derived, for the page itself
  ground: '#F4F7FD',   // the book's slide ground: near-white with a cool cast
  line: 'rgba(7, 27, 83, 0.08)',
  loss: '#D64545',
  font: '"Inter", system-ui, -apple-system, sans-serif',
  card: {
    background: '#FFFFFF',
    borderRadius: 16,
    border: '1px solid rgba(7, 27, 83, 0.06)',
    boxShadow: '0 6px 24px rgba(36, 104, 255, 0.08)',
  },
} as const;

/** Brand artwork exported from the Figma file (public/fce/*). */
export const FCE_ART = {
  logoGlass: '/fce/logo-glass.webp',
  wave: '/fce/wave.webp',
  coins: '/fce/coins.webp',
  shieldWallet: '/fce/shield-wallet.webp',
  thumbs: '/fce/thumbs.webp',
  kyc: '/fce/kyc.webp',
  // prize renders made for the cup in FCE's glass style (Figma AI, 2026-12-13);
  // sources in assets/fce-renders
  iphone: '/fce/iphone.webp',
  kit: '/fce/kit.webp',
  iphoneTight: '/fce/iphone-tight.webp',
} as const;
