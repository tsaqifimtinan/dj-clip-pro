// A/V sync of the WebCodecs renderer: fixtures with one white frame and one click at the same instant, rendered in
// headless Google Chrome, then the flash (signalstats YAVG peak) and the click (decoded PCM peak) located in the output.
// usage: node scripts/e2e/av_sync.mjs <out dir>     (needs `npm run dev`; APP_URL defaults to the dev port)
import { chromium } from 'playwright';
import { execFileSync } from 'node:child_process';
import { mkdirSync, writeFileSync } from 'node:fs';

const OUT = process.argv[2] || 'av_sync_out';
const APP = process.env.APP_URL || 'http://localhost:27888/';
mkdirSync(OUT, { recursive: true });
const ff = (...a) => execFileSync('ffmpeg', ['-v', 'error', '-y', ...a], { maxBuffer: 1 << 30 });

// name, source length, event time, clip start/end. B: a different source and an offset clip window. C: B's source
// with a start off the 30 fps grid, so no output frame lands on the event and the flash shows up to half a frame late.
const CASES = [
  { name: 'A', dur: 6, at: 2.0, start: 0, end: 4 },
  { name: 'B', dur: 8, at: 3.5, start: 1.2, end: 6.2 },
  { name: 'C', dur: 8, at: 3.5, start: 1.25, end: 6.25 },
];

function fixture({ name, dur, at }) {
  const p = `${OUT}/fixture_${name}.mp4`;
  const n = Math.round(at * 44100);
  ff('-f', 'lavfi', '-i', `color=black:s=1280x720:r=30:d=${dur}`,
    '-f', 'lavfi', '-i', `aevalsrc='if(eq(n,${n}),0.9,0)|if(eq(n,${n}),0.9,0)':s=44100:d=${dur}`,
    '-vf', `drawbox=c=white:t=fill:enable='eq(n,${Math.round(at * 30)})'`,
    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-g', '30', '-c:a', 'aac', '-b:a', '320k', '-shortest', p);
  return p;
}

export function measure(file) {
  const meta = execFileSync('ffmpeg', ['-v', 'error', '-i', file, '-an', '-vf',
    'signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-', '-f', 'null', '-']).toString();
  const pts = [...meta.matchAll(/pts_time:([\d.]+)/g)].map(m => +m[1]);
  const y = [...meta.matchAll(/YAVG=([\d.]+)/g)].map(m => +m[1]);
  const flash = pts[y.indexOf(Math.max(...y))];
  const sr = +execFileSync('ffprobe', ['-v', 'error', '-select_streams', 'a:0', '-show_entries', 'stream=sample_rate',
    '-of', 'csv=p=0', file]).toString();
  const click = (extra) => {
    const b = ff(...extra, '-i', file, '-vn', '-ac', '1', '-f', 'f32le', '-');
    const a = new Float32Array(b.buffer, b.byteOffset, b.byteLength / 4);
    let k = 0;
    for (let i = 1; i < a.length; i++) if (Math.abs(a[i]) > Math.abs(a[k])) k = i;
    return k / sr;
  };
  const c = click([]), raw = click(['-ignore_editlist', '1']);
  return { flash, click: c, offsetMs: (c - flash) * 1000, offsetNoElstMs: (raw - flash) * 1000 };
}

const browser = await chromium.launch({ channel: 'chrome', headless: true });
const page = await browser.newPage();
page.on('console', m => { if (/WebCodecs|AAC|error/i.test(m.text())) console.log('  [chrome]', m.text().slice(0, 200)); });
await page.goto(APP);
for (const c of CASES) {
  const src = fixture(c);
  await page.route('**/__fixture/src.mp4', r => r.fulfill({ path: src, contentType: 'video/mp4' }));
  const b64 = await page.evaluate(async ({ start, end }) => {
    const { renderClipWebCodecs } = await import('/src/services/webcodecsRenderer.ts');
    const file = await (await fetch('/__fixture/src.mp4')).blob();
    const blob = await renderClipWebCodecs({
      videoSourceUrl: URL.createObjectURL(file), startTime: start, endTime: end, aspectRatio: '9:16',
      backgroundStyle: 'blurred', titleText: '', subtitlesEnabled: false, captionStyle: 'none', streamerPreset: 'none',
      facecamPosition: 'auto', fileName: 'clip.mp4',
    });
    return new Promise(r => { const f = new FileReader(); f.onload = () => r(f.result.split(',')[1]); f.readAsDataURL(blob); });
  }, c);
  await page.unroute('**/__fixture/src.mp4');
  const out = `${OUT}/render_${c.name}.mp4`;
  writeFileSync(out, Buffer.from(b64, 'base64'));
  const m = measure(out);
  const want = (c.at - c.start) * 1000, sg = v => `${v >= 0 ? '+' : ''}${v.toFixed(1)}`;
  console.log(`${c.name}: expected ${want.toFixed(1)} ms | flash ${(m.flash * 1000).toFixed(1)} (video ${sg(m.flash * 1000 - want)})`
    + ` | click ${(m.click * 1000).toFixed(1)} (audio ${sg(m.click * 1000 - want)}) | click - flash ${sg(m.offsetMs)} ms`
    + ` (ignoring edit list ${sg(m.offsetNoElstMs)})`);
}
await browser.close();
