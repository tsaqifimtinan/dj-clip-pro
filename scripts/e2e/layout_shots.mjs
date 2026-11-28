// Render the same 4 s clip with WebCodecs (installed Chrome) and WASM (Playwright Chromium) using djRenderLayout.
// usage: node scripts/e2e/layout_shots.mjs <out dir> <source.mp4> <tag> <width> <height>
// Needs the app running (npm run dev); APP_URL defaults to the dev port.
import { chromium } from 'playwright';
import { writeFileSync } from 'node:fs';
const [OUT, SRC, TAG, W, H] = process.argv.slice(2);
for (const [engine, opts] of [['webcodecs', { channel: 'chrome' }], ['wasm', {}]]) {
  const browser = await chromium.launch({ headless: true, ...opts });
  const page = await browser.newPage();
  await page.route('**/__fixture/src.mp4', r => r.fulfill({ path: SRC, contentType: 'video/mp4' }));
  await page.goto(process.env.APP_URL || 'http://localhost:27888/');
  const b64 = await page.evaluate(async ({ engine, W, H }) => {
    const { djRenderLayout } = await import('/src/utils/djOptions.ts');
    const file = new File([await (await fetch('/__fixture/src.mp4')).blob()], 'src.mp4', { type: 'video/mp4' });
    const args = { ...djRenderLayout(+W, +H), videoSourceUrl: URL.createObjectURL(file), startTime: 4, endTime: 8,
      titleText: 'Drop @ 00:44', subtitlesEnabled: false, captionStyle: 'none', streamerPreset: 'none', fileName: 'c.mp4' };
    const mod = engine === 'webcodecs' ? await import('/src/services/webcodecsRenderer.ts') : await import('/src/services/clientRenderer.ts');
    const blob = engine === 'webcodecs' ? await mod.renderClipWebCodecs(args) : await mod.renderClipClientSide(args);
    return await new Promise(r => { const f = new FileReader(); f.onload = () => r(f.result.split(',')[1]); f.readAsDataURL(blob); });
  }, { engine, W, H });
  writeFileSync(`${OUT}/${TAG}_${engine}.mp4`, Buffer.from(b64, 'base64'));
  console.log(`saved ${TAG}_${engine}.mp4`);
  await browser.close();
}
