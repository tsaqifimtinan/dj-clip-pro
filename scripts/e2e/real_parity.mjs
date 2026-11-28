// Real-browser audio parity: upload + DJ analysis + render one clip with WebCodecs (installed Chrome) and WASM
// (Playwright Chromium), plus the server /api/render-batch path on the same clip (source served from /api/video/).
// usage: node scripts/e2e/real_parity.mjs <out dir> <set.mp4> [all|webcodecs|wasm]
// Needs the app running (npm run dev). APP_URL / API_URL default to the dev ports; UPLOADS_DIR to the backend's.
import { chromium } from 'playwright';
import { writeFileSync, copyFileSync } from 'node:fs';
const [OUT, SET_MP4, which = 'all'] = process.argv.slice(2);
const APP = process.env.APP_URL || 'http://localhost:27888/';
const API = process.env.API_URL || 'http://127.0.0.1:27889';
const UPLOADS = process.env.UPLOADS_DIR || 'backend/temp_clips/uploads';

async function open(opts) {
  const browser = await chromium.launch(opts);
  const page = await browser.newPage();
  page.on('console', m => { const t = m.text(); if (/DJ|WASM|WebCodecs|error/i.test(t)) console.log(`  [${opts.channel || 'chromium'}] ${t.slice(0, 200)}`); });
  await page.route('**/__fixture/set.mp4', r => r.fulfill({ path: SET_MP4, contentType: 'video/mp4' }));
  await page.goto(APP);
  await page.evaluate(async () => {
    const b = await (await fetch('/__fixture/set.mp4')).blob();
    window.__file = new File([b], 'synthetic_set.mp4', { type: 'video/mp4' });
  });
  return { browser, page };
}

async function save(page, expr, name) {
  const b64 = await page.evaluate(expr);
  writeFileSync(`${OUT}/${name}`, Buffer.from(b64, 'base64'));
  console.log(`saved ${name}`);
}
const toB64 = `(blob) => new Promise(r => { const f = new FileReader(); f.onload = () => r(f.result.split(',')[1]); f.readAsDataURL(blob); })`;

const renderArgs = (clip) => ({
  startTime: clip.start_time, endTime: clip.end_time, aspectRatio: '9:16', backgroundStyle: 'blurred',
  titleText: clip.title, subtitlesEnabled: false, captionStyle: 'none', streamerPreset: 'none',
  facecamPosition: 'auto', fileName: 'clip.mp4',
});

// (a) Chrome: real upload + analysis, then WebCodecs render
const chrome = await open({ channel: 'chrome', headless: true });
const clip = await chrome.page.evaluate(async () => {
  const { extractAudioFromVideoClient } = await import('/src/utils/audioExtractor.ts');
  const { audioFile, metadata } = await extractAudioFromVideoClient(window.__file, undefined, 22050);
  const fd = new FormData();
  fd.append('file', audioFile); fd.append('client_duration', String(metadata.duration));
  fd.append('client_width', String(metadata.width)); fd.append('client_height', String(metadata.height));
  fd.append('original_filename', window.__file.name);
  const up = await (await fetch('/api/upload-video', { method: 'POST', body: fd })).json();
  const res = await fetch('/api/analyze', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url: up.saved_name, mode: 'dj', dj: { min_len: 20, max_len: 45, max_clips: 10, snap_to_bar: true } }) });
  const text = await res.text();
  const done = text.split('\n').filter(l => l.startsWith('data: ')).map(l => JSON.parse(l.slice(6))).find(e => e.done);
  return { ...done.result.clips[0], upload: up, sr: audioFile.size };
});
console.log('upload:', clip.upload.saved_name, `${(clip.sr / 1e6).toFixed(2)} MB`, '| clip:', clip.title, clip.start_time, clip.end_time, 'gain_db', clip.gain_db);
writeFileSync(`${OUT}/clip.json`, JSON.stringify(clip));

if (which !== 'wasm') {
  const t0 = Date.now();
  await save(chrome.page, `(async () => {
    const { renderClipWebCodecs, isWebCodecsGpuSupported } = await import('/src/services/webcodecsRenderer.ts');
    if (!isWebCodecsGpuSupported()) throw new Error('no WebCodecs');
    let noLoud = false;
    const blob = await renderClipWebCodecs({ ...${JSON.stringify(renderArgs(clip))}, videoSourceUrl: URL.createObjectURL(window.__file),
      audioPolish: { fadeSec: 0.3, loudness: true, gainDb: ${JSON.stringify(clip.gain_db ?? null)}, onNoLoudness: () => { noLoud = true; } } });
    if (noLoud) throw new Error('loudness measurement failed');
    return (${toB64})(blob);
  })()`, 'webcodecs.mp4');
  console.log(`webcodecs ${(Date.now() - t0) / 1000}s`);
}
await chrome.browser.close();

// (b) Playwright Chromium, WASM renderer
if (which !== 'webcodecs') {
  const cr = await open({ headless: true });
  const t0 = Date.now();
  await save(cr.page, `(async () => {
    const { renderClipClientSide } = await import('/src/services/clientRenderer.ts');
    let noLoud = false;
    const blob = await renderClipClientSide({ ...${JSON.stringify(renderArgs(clip))}, videoSourceUrl: URL.createObjectURL(window.__file),
      audioPolish: { fadeSec: 0.3, loudness: true, gainDb: ${JSON.stringify(clip.gain_db ?? null)}, onNoLoudness: () => { noLoud = true; } } });
    if (noLoud) throw new Error('loudness measurement failed');
    return (${toB64})(blob);
  })()`, 'wasm.mp4');
  console.log(`wasm ${(Date.now() - t0) / 1000}s`);
  await cr.browser.close();
}

// (c) server render-batch, source served by the server (/api/video/<file>, the Drive/server-upload shape)
if (which === 'all') {
  const name = 'upload_parity0001_synthetic_set.mp4';
  copyFileSync(SET_MP4, `${UPLOADS}/${name}`);
  const api = API;
  const { batch_id } = await (await fetch(`${api}/api/render-batch`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ video_url: `/api/video/${name}`, video_id: name.replace('.mp4', ''), clips: [clip],
      settings: { aspect_ratio: '9:16', background_style: 'blurred', enable_face_tracking: false, subtitles_enabled: false,
        caption_style: 'none', title_position: 'none', audio_fade_sec: 0.3, loudnorm: true, hardware_accel: 'cpu' } }) })).json();
  let url = null;
  for (let i = 0; i < 300 && !url; i++) {
    await new Promise(r => setTimeout(r, 1000));
    const body = await (await fetch(`${api}/api/render-progress/${batch_id}`)).text().catch(() => '');
    const last = body.split('\n').filter(l => l.startsWith('data: ')).pop();
    const st = last && JSON.parse(last.slice(6)).clips[0];
    if (st?.status === 'error') throw new Error(st.error_message || st.error);
    if (st?.status === 'completed') url = st.download_url;
  }
  writeFileSync(`${OUT}/server.mp4`, Buffer.from(await (await fetch(api + url)).arrayBuffer()));
  console.log('saved server.mp4');
}
