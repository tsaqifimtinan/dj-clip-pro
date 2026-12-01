// E2E: WASM audio-only render (-loop 1 -framerate 30 -i bg.png, bounded by -t) must last exactly the clip length,
// for a clip shorter and one longer than 30 s. Exit 1 on failure.
// usage: node scripts/e2e/wasm_static_duration.mjs <audio file (>= 60 s)>
import { chromium } from 'playwright';
import { execFileSync } from 'node:child_process';
import { writeFileSync, mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

const [file] = process.argv.slice(2);
const APP = process.env.APP_URL || 'http://localhost:27888/';
const dir = mkdtempSync(join(tmpdir(), 'wasm-dur-'));
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage();
await page.route('**/__fixture/set', r => r.fulfill({ path: file }));
await page.goto(APP);
let failed = false;
for (const [start, end] of [[30, 42.5], [10, 55.3]]) {
  const b64 = await page.evaluate(async ({ start, end }) => {
    const { renderClipClientSide } = await import('/src/services/clientRenderer.ts');
    const { renderDjBackground } = await import('/src/utils/djBackground.ts');
    const src = URL.createObjectURL(await (await fetch('/__fixture/set')).blob());
    const blob = await renderClipClientSide({ videoSourceUrl: src, startTime: start, endTime: end, aspectRatio: '16:9',
      backgroundStyle: 'blurred', staticBackground: await renderDjBackground('Duration test', 'Duration test') });
    return await new Promise(r => { const f = new FileReader(); f.onload = () => r(f.result.split(',')[1]); f.readAsDataURL(blob); });
  }, { start, end });
  const out = join(dir, `clip_${start}_${end}.mp4`);
  writeFileSync(out, Buffer.from(b64, 'base64'));
  const v = Object.fromEntries(execFileSync('ffprobe', ['-v', 'error', '-select_streams', 'v', '-count_frames', '-show_entries',
    'stream=width,height,nb_read_frames,duration', '-of', 'default=nw=1', out]).toString().trim().split('\n').map(l => l.split('=')));
  const { width: w, height: h, nb_read_frames: frames, duration: dur } = v;
  const want = end - start;
  const ok = Math.abs(+dur - want) <= 1 / 30 + 1e-6 && +w % 2 === 0 && +h % 2 === 0;
  failed ||= !ok;
  console.log(`${ok ? 'PASS' : 'FAIL'} clip ${want.toFixed(2)} s -> video ${(+dur).toFixed(3)} s, ${frames} frames, ${w}x${h}`);
}
await browser.close();
process.exit(failed ? 1 : 0);
