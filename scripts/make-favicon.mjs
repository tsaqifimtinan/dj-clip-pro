// Generates the favicon set from one SVG source. Run: npm run favicon
// Studio Utility look: flat, square (radius-0), accent blue field, one fill colour.
import sharp from "sharp";
import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";

/** @type {{ accent: string; onAccent: string; clip: string }} */
const TOKENS = {
  accent: "#0000ff", // accent: the system's one action colour
  onAccent: "#ffffff", // on-accent: text/icons on accent
  clip: "#fed134", // fill-goldfish: the highlighted "clip" bar
};

const OUT = "public";

/** Three waveform bars; the middle one is the clipped moment. 64x64 grid so it stays crisp at 16px. */
const bars = [
  { x: 8, h: 28, fill: TOKENS.onAccent },
  { x: 26, h: 48, fill: TOKENS.clip },
  { x: 44, h: 36, fill: TOKENS.onAccent },
];
const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" shape-rendering="crispEdges">
  <rect width="64" height="64" fill="${TOKENS.accent}"/>
${bars.map((b) => `  <rect x="${b.x}" y="${32 - b.h / 2}" width="12" height="${b.h}" fill="${b.fill}"/>`).join("\n")}
</svg>
`;

/** Rasterise the SVG to a square PNG buffer. */
const png = (size) =>
  sharp(Buffer.from(svg), { density: 600 }).resize(size, size).png().toBuffer();

/** Build an .ico that embeds PNG images (supported by all current browsers). */
function ico(images /* { size: number; data: Buffer }[] */) {
  const head = Buffer.alloc(6);
  head.writeUInt16LE(1, 2); // type: icon
  head.writeUInt16LE(images.length, 4);
  let offset = 6 + images.length * 16;
  const dir = images.map(({ size, data }) => {
    const e = Buffer.alloc(16);
    e.writeUInt8(size >= 256 ? 0 : size, 0);
    e.writeUInt8(size >= 256 ? 0 : size, 1);
    e.writeUInt16LE(1, 4); // colour planes
    e.writeUInt16LE(32, 6); // bits per pixel
    e.writeUInt32LE(data.length, 8);
    e.writeUInt32LE(offset, 12);
    offset += data.length;
    return e;
  });
  return Buffer.concat([head, ...dir, ...images.map((i) => i.data)]);
}

await mkdir(OUT, { recursive: true });
await writeFile(join(OUT, "favicon.svg"), svg);
await writeFile(join(OUT, "apple-touch-icon.png"), await png(180));
const sizes = [16, 32, 48];
const imgs = await Promise.all(sizes.map(async (size) => ({ size, data: await png(size) })));
await writeFile(join(OUT, "favicon.ico"), ico(imgs));
console.log("Wrote favicon.svg, favicon.ico (16/32/48), apple-touch-icon.png to", OUT);
