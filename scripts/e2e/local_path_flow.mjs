// E2E: DJ "Local path" source through the real UI, with a real file.
// usage: node scripts/e2e/local_path_flow.mjs "<absolute path to a video>" [out dir]
// Needs the app running (npm run dev) on localhost. APP_URL defaults to http://localhost:27888/.
// Runs in installed Google Chrome (H.264/HEVC decoding); Playwright's bundled Chromium has no HEVC.
import { chromium } from 'playwright';
import { execFileSync, spawnSync } from 'node:child_process';
import { mkdirSync, statSync, openSync, readSync, closeSync, rmSync } from 'node:fs';
import assert from 'node:assert/strict';

const [file, out = '/tmp/dj_local_path_e2e'] = process.argv.slice(2);
if (!file) { console.error('usage: local_path_flow.mjs "<absolute path to a video>" [out dir]'); process.exit(2); }
const APP = process.env.APP_URL || 'http://localhost:27888/';
mkdirSync(out, { recursive: true });

const browser = await chromium.launch({ headless: true, channel: 'chrome' });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 }, acceptDownloads: true });
const bad = [];
page.on('response', r => { if (r.url().includes('/api/') && r.status() >= 400) bad.push(`${r.status()} ${r.url()}`); });
page.on('request', r => { if (/\/api\/video\/local_|youtube\.com\/watch\?v=local_/.test(r.url())) bad.push(`guessed source: ${r.url()}`); });
page.on('dialog', d => { bad.push(`dialog: ${d.message()}`); d.dismiss(); });
page.on('console', m => { if (/Invalid video id/.test(m.text())) bad.push(`YouTube player built for a local source: ${m.text().split('\n')[0]}`); });

const player = page.locator('.video-wrapper video').first();
const state = () => player.evaluate(v => ({ t: v.currentTime, paused: v.paused, err: v.error?.code ?? null, w: v.videoWidth, src: v.currentSrc }));
async function assertPlays(label, from, to = Infinity) {
  await player.evaluate(v => { v.muted = true; return v.play(); });
  const a = await state();
  await page.waitForTimeout(3000);
  const b = await state();
  console.log(label, JSON.stringify({ before: +a.t.toFixed(2), after: +b.t.toFixed(2), width: b.w, src: b.src.replace(/^https?:\/\/[^/]+/, '') }));
  assert.equal(b.err, null, `${label}: media error`);
  assert.ok(b.src.includes('/api/local-media/local_'), `${label}: src ${b.src}`);
  assert.ok(b.t > a.t + 1, `${label}: currentTime did not advance (${a.t} -> ${b.t})`);
  assert.ok(b.t >= from - 0.5 && b.t <= to + 0.5, `${label}: ${b.t} outside ${from}-${to}`);
}
const probe = f => JSON.parse(execFileSync('ffprobe', ['-v', 'error', '-show_entries', 'stream=codec_type,codec_name:format=duration,format_name', '-of', 'json', f]).toString());

// 1. add the file through the Local path field and analyze
await page.goto(APP);
await page.locator('button', { hasText: 'DJ Set' }).first().click();
await page.locator('button', { hasText: 'Upload Video File' }).first().click();
await page.fill('#dj-local-path', file);
await page.locator('#dj-local-path').press('Enter');
await page.waitForFunction(() => /(Drop|Build-up|Peak) @/.test(document.body.innerText), null, { timeout: 600000 });
await page.screenshot({ path: `${out}/1_analyzed.png` });

// 2. main player plays
await assertPlays('main player', 0);

// 3. Preview Clip plays inside the clip range
// the first clip card's "m:ss - m:ss" range (cards are listed in the same order as the PREVIEW CLIP buttons)
const range = await page.evaluate(() => [...document.querySelectorAll('span,div')]
  .map(e => e.textContent.trim()).find(x => /^\d+:\d{2}\s*-\s*\d+:\d{2}$/.test(x)));
const [, s1, s2, e1, e2] = range.match(/(\d+):(\d{2})\s*-\s*(\d+):(\d{2})/);
const clipStart = +s1 * 60 + +s2, clipEnd = +e1 * 60 + +e2;
await page.locator('button', { hasText: 'PREVIEW CLIP' }).first().click();
await page.waitForTimeout(1500);
await assertPlays('preview clip', clipStart, clipEnd + 1);
await page.screenshot({ path: `${out}/2_preview.png` });

// 4. Download Clip: a playable mp4 of the clip's length with audio
const dlClip = page.waitForEvent('download', { timeout: 300000 });
await page.locator('button', { hasText: 'DOWNLOAD CLIP' }).first().click();
const clipPath = `${out}/clip.mp4`;
await (await dlClip).saveAs(clipPath);
const cp = probe(clipPath);
const types = cp.streams.map(s => s.codec_type);
console.log('download clip', JSON.stringify({ format: cp.format.format_name, duration: +cp.format.duration, streams: cp.streams.map(s => `${s.codec_type}:${s.codec_name}`) }));
assert.ok(cp.format.format_name.includes('mp4'));
assert.ok(types.includes('audio') && types.includes('video'));
assert.ok(Math.abs(+cp.format.duration - (clipEnd - clipStart)) <= 1.5, `clip duration ${cp.format.duration} vs ${clipEnd - clipStart}`);
const decode = spawnSync('ffmpeg', ['-v', 'error', '-i', clipPath, '-f', 'null', '-'], { encoding: 'utf8' });
assert.equal(decode.status, 0, `clip does not decode: ${decode.stderr}`);

// 5. Download Full Video: the original file, byte for byte
const dlFull = page.waitForEvent('download', { timeout: 600000 });
await page.locator('button', { hasText: 'DOWNLOAD FULL VIDEO' }).first().click();
const full = await dlFull;
const fullPath = `${out}/full_video`;
await full.saveAs(fullPath);
const head = p => { const b = Buffer.alloc(65536); const fd = openSync(p, 'r'); readSync(fd, b, 0, b.length, 0); closeSync(fd); return b; };
console.log('download full video', JSON.stringify({ name: full.suggestedFilename(), bytes: statSync(fullPath).size, source: statSync(file).size }));
assert.equal(statSync(fullPath).size, statSync(file).size);
assert.ok(head(fullPath).equals(head(file)));
rmSync(fullPath);
await page.screenshot({ path: `${out}/3_downloads.png` });

// 6. studio (Auto Clipper) preview: a <video> on the local file, not a YouTube embed
await page.locator('button', { hasText: 'AUTO CLIPPER' }).first().click();
await page.waitForTimeout(2500);
const studioSrcs = await page.evaluate(() => [...document.querySelectorAll('video')].map(v => v.currentSrc).filter(Boolean));
console.log('studio players', JSON.stringify(studioSrcs.map(u => u.replace(/^https?:\/\/[^/]+/, ''))));
assert.ok(studioSrcs.some(u => u.includes('/api/local-media/local_')), 'studio preview is not playing the local file');
await page.screenshot({ path: `${out}/3b_studio.png` });

// 7. come back later: reload, open from History, still plays (no re-select, nothing to re-analyze)
await page.reload();
await page.locator('button', { hasText: 'HISTORY CLIPS' }).first().click();
await page.locator('.history-item, [class*=history] >> text=' + file.split('/').pop().replace(/\.[^.]+$/, '')).first().click()
  .catch(() => page.getByText(file.split('/').pop().replace(/\.[^.]+$/, ''), { exact: false }).first().click());
await page.waitForFunction(() => /(Drop|Build-up|Peak) @/.test(document.body.innerText), null, { timeout: 30000 });
await assertPlays('after reload (History)', 0);
await page.screenshot({ path: `${out}/4_after_reload.png` });

assert.deepEqual(bad, [], `failed or guessed requests:\n${bad.join('\n')}`);
console.log('OK: local path flow passed');
await browser.close();
