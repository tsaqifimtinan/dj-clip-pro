// E2E: DJ upload through the real UI (picker -> browser extraction -> analysis -> render -> download).
// usage: node scripts/e2e/dj_upload_render.mjs <set file> <webcodecs|wasm> <out dir> [cover image]
// Needs the app running (npm run dev). APP_URL defaults to http://localhost:27888.
// WebCodecs runs in installed Google Chrome (H.264/AAC encoders); WASM in Playwright's Chromium.
import { chromium } from 'playwright';
import { execFileSync, spawnSync } from 'node:child_process';
import { mkdirSync } from 'node:fs';
import { basename } from 'node:path';

const [file, engine, out, cover] = process.argv.slice(2);
if (!file || !['webcodecs', 'wasm'].includes(engine) || !out) {
  console.error('usage: dj_upload_render.mjs <set file> <webcodecs|wasm> <out dir> [cover image]');
  process.exit(2);
}
const APP = process.env.APP_URL || 'http://localhost:27888/';
const tag = `${basename(file).replace(/\W+/g, '_')}_${engine}`;
mkdirSync(out, { recursive: true });

const browser = await chromium.launch({ headless: true, ...(engine === 'webcodecs' ? { channel: 'chrome' } : {}) });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, acceptDownloads: true });
page.on('dialog', d => { console.log('dialog:', d.message()); d.dismiss(); });
await page.addInitScript(hw => {
  const key = 'cheat_clip_studio_preferences';
  const prefs = JSON.parse(localStorage.getItem(key) || '{}');
  localStorage.setItem(key, JSON.stringify({ ...prefs, hardwareAccel: hw }));
  localStorage.setItem('cheat_clip_hw_manually_set', 'true');
}, engine === 'webcodecs' ? 'client_gpu' : 'browser_wasm');

await page.goto(APP);
await page.locator('button', { hasText: 'DJ Set' }).first().click();
await page.locator('button', { hasText: 'Upload Video File' }).first().click();
await page.setInputFiles('input[type=file][accept*="audio/*"]', file);           // the picker itself
if (cover) await page.setInputFiles('input[type=file][accept="image/*"]', cover);
await page.screenshot({ path: `${out}/${tag}_1_picked.png` });

await page.click('#analyze-uploaded-btn');
await page.waitForFunction(() => document.body.innerText.includes('Drop @'), null, { timeout: 180000 });
await page.screenshot({ path: `${out}/${tag}_2_results.png` });

await page.locator('button', { hasText: 'Mark All' }).last().click();
await page.locator('button', { hasText: 'AUTO CLIPPER' }).first().click();   // studio tab with the render CTA
const download = page.waitForEvent('download', { timeout: 600000 });
await page.locator('.big-render-cta').click();
const mp4 = `${out}/${tag}.mp4`;
await (await download).saveAs(mp4);
await page.waitForTimeout(500);
const badge = await page.locator('.quick-dl-btn', { hasText: /^(WebCodecs|WASM)$/ }).first().textContent().catch(() => '?');
const noLoud = await page.locator('.quick-dl-btn', { hasText: 'no loudness polish' }).count();
await page.locator('.quick-dl-btn', { hasText: /^(WebCodecs|WASM)$/ }).first().scrollIntoViewIfNeeded().catch(() => {});
await page.screenshot({ path: `${out}/${tag}_3_rendered.png` });
await browser.close();

const probe = execFileSync('ffprobe', ['-v', 'error', '-show_entries', 'stream=codec_type,codec_name,width,height,r_frame_rate,sample_rate,channels,bit_rate,duration',
  '-of', 'compact=p=0', mp4]).toString().trim();
const r128 = spawnSync('ffmpeg', ['-nostats', '-hide_banner', '-i', mp4, '-vn', '-af', 'ebur128=peak=true', '-f', 'null', '-'], { encoding: 'utf8' }).stderr;
const summary = r128.slice(r128.lastIndexOf('Summary:'));
const lufs = summary.match(/I:\s+(-?[\d.]+) LUFS/)?.[1];
const dbtp = summary.match(/Peak:\s+(-?[\d.]+) dBFS/)?.[1];
execFileSync('ffmpeg', ['-y', '-v', 'error', '-ss', '3', '-i', mp4, '-frames:v', '1', `${out}/${tag}_frame.png`]);
console.log(JSON.stringify({ file: basename(file), engine, badge, noLoudnessPolish: noLoud > 0, lufs, dbtp, mp4, probe }, null, 1));
