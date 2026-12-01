// Static 1080x1920 background for audio-only DJ sets: a cover image (object-fit cover + dark overlay) or a gradient
// seeded from the set title, with the clip title inside the 9:16 safe zone. Rendered once per clip; WebCodecs draws
// this canvas every frame and WASM encodes it to bg.png, so both renderers show identical pixels.

export const BG_W = 1080;
export const BG_H = 1920;
// Reels/TikTok/Shorts overlays: keep clear of the top 10% and the bottom 20%.
export const SAFE_TOP = Math.round(BG_H * 0.10);
export const SAFE_BOTTOM = Math.round(BG_H * 0.80);
const TITLE_FONT = '800 92px "Outfit"';
const TITLE_LINE_H = 108;
const TITLE_MAX_W = BG_W - 2 * 90;

/** FNV-1a 32-bit: same title -> same colours, everywhere. */
export function hashString(s: string): number {
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 0x01000193);
  }
  return h >>> 0;
}

/** Two HSL stops and an angle, deterministic in the set title. */
export function gradientFor(setTitle: string): { from: string; to: string; angleDeg: number } {
  const h = hashString(setTitle.trim().toLowerCase());
  const hue = h % 360;
  const hue2 = (hue + 40 + ((h >>> 9) % 100)) % 360;
  return { from: `hsl(${hue}, 72%, 38%)`, to: `hsl(${hue2}, 70%, 14%)`, angleDeg: (h >>> 17) % 180 };
}

/** Word wrap to maxLines; the last line ends in "…" when text is cut. Words wider than a line are cut by character. */
export function wrapLines(text: string, maxWidth: number, measure: (s: string) => number, maxLines = 3): string[] {
  const tokens: string[] = [];
  for (const word of text.trim().split(/\s+/).filter(Boolean)) {
    let rest = word;
    while (rest.length > 1 && measure(rest) > maxWidth) {
      let n = rest.length - 1;
      while (n > 1 && measure(rest.slice(0, n)) > maxWidth) n--;
      tokens.push(rest.slice(0, n));
      rest = rest.slice(n);
    }
    tokens.push(rest);
  }
  const lines: string[] = [];
  let i = 0;
  while (i < tokens.length && lines.length < maxLines) {
    let line = tokens[i++];
    while (i < tokens.length && measure(`${line} ${tokens[i]}`) <= maxWidth) line += ` ${tokens[i++]}`;
    lines.push(line);
  }
  if (i < tokens.length) {
    let last = lines[lines.length - 1];
    while (last && measure(`${last}…`) > maxWidth) last = last.slice(0, -1).trimEnd();
    lines[lines.length - 1] = `${last}…`;
  }
  return lines;
}

type Canvas2D = OffscreenCanvasRenderingContext2D | CanvasRenderingContext2D;

function makeCanvas(): OffscreenCanvas | HTMLCanvasElement {
  if (typeof OffscreenCanvas !== 'undefined') return new OffscreenCanvas(BG_W, BG_H);
  const c = document.createElement('canvas');
  c.width = BG_W;
  c.height = BG_H;
  return c;
}

/** Renders the background. Awaits the title font so neither renderer ever draws a fallback face. */
export async function renderDjBackground(clipTitle: string, setTitle: string, cover?: Blob | null): Promise<OffscreenCanvas | HTMLCanvasElement> {
  const canvas = makeCanvas();
  const ctx = canvas.getContext('2d') as Canvas2D;

  let drewCover = false;
  if (cover) {
    try {
      const img = await createImageBitmap(cover);
      const s = Math.max(BG_W / img.width, BG_H / img.height);   // object-fit: cover
      ctx.drawImage(img, (BG_W - img.width * s) / 2, (BG_H - img.height * s) / 2, img.width * s, img.height * s);
      img.close();
      ctx.fillStyle = 'rgba(0, 0, 0, 0.5)';                       // keeps the title readable on any artwork
      ctx.fillRect(0, 0, BG_W, BG_H);
      drewCover = true;
    } catch (err) {
      console.warn('[DJ] Cover image could not be decoded; using the gradient:', err);
    }
  }
  if (!drewCover) {
    const g = gradientFor(setTitle || clipTitle);
    const a = (g.angleDeg * Math.PI) / 180;
    const dx = Math.cos(a) * BG_H / 2;
    const dy = Math.sin(a) * BG_H / 2;
    const grad = ctx.createLinearGradient(BG_W / 2 - dx, BG_H / 2 - dy, BG_W / 2 + dx, BG_H / 2 + dy);
    grad.addColorStop(0, g.from);
    grad.addColorStop(1, g.to);
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, BG_W, BG_H);
  }

  const faces = await document.fonts.load(TITLE_FONT, clipTitle);
  if (!faces.length) console.warn('[DJ] Title font "Outfit" is unavailable (offline?); the title uses a fallback face.');
  ctx.font = TITLE_FONT;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  const lines = wrapLines(clipTitle, TITLE_MAX_W, s => ctx.measureText(s).width);
  // Title block centred in the safe zone (SAFE_TOP..SAFE_BOTTOM), never in the overlay bands.
  const top = (SAFE_TOP + SAFE_BOTTOM) / 2 - (lines.length * TITLE_LINE_H) / 2;
  ctx.shadowColor = 'rgba(0, 0, 0, 0.55)';
  ctx.shadowBlur = 18;
  ctx.fillStyle = '#ffffff';
  lines.forEach((line, i) => ctx.fillText(line, BG_W / 2, top + TITLE_LINE_H * (i + 0.5)));
  return canvas;
}

/** PNG bytes of the background, for ffmpeg.wasm (-loop 1 -i bg.png). */
export async function backgroundPng(canvas: OffscreenCanvas | HTMLCanvasElement): Promise<Uint8Array> {
  const blob = 'convertToBlob' in canvas
    ? await canvas.convertToBlob({ type: 'image/png' })
    : await new Promise<Blob>((resolve, reject) => canvas.toBlob(b => (b ? resolve(b) : reject(new Error('toBlob failed'))), 'image/png'));
  return new Uint8Array(await blob.arrayBuffer());
}
