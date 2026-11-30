// Run: npm test
// Relies on Node's built-in TypeScript type stripping (Node >= 22.18 / 23.6), so the imported modules must use
// erasable syntax only: no enums, namespaces or constructor parameter properties (tsconfig enforces erasableSyntaxOnly).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { resolveUploadRenderer, resultSourceType, sourceRoute } from '../src/utils/renderRouting.ts';

const expected = {
  client_gpu: 'webcodecs',
  auto: 'webcodecs',
  nvenc: 'webcodecs',
  amf: 'webcodecs',
  qsv: 'webcodecs',
  cpu: 'wasm',
  browser_wasm: 'wasm',
  undefined: 'webcodecs',
} as const;

test('with VideoEncoder: server encoders and auto become WebCodecs, explicit WASM choices stay WASM', () => {
  for (const [accel, want] of Object.entries(expected)) {
    const value = accel === 'undefined' ? undefined : (accel as Exclude<keyof typeof expected, 'undefined'>);
    assert.equal(resolveUploadRenderer(value, true), want, `hardwareAccel=${accel}`);
  }
});

test('without VideoEncoder every value renders with WASM', () => {
  for (const accel of Object.keys(expected)) {
    const value = accel === 'undefined' ? undefined : (accel as Exclude<keyof typeof expected, 'undefined'>);
    assert.equal(resolveUploadRenderer(value, false), 'wasm', `hardwareAccel=${accel}`);
  }
});

// Regression: a local_ result used to fall through to https://www.youtube.com/watch?v=local_... (yt-dlp).
const djClips = [{ kind: 'drop' }];
const local = { video_id: 'local_0123456789abcdef', video_url: '/api/local-media/local_0123456789abcdef', source_type: 'local' as const, clips: djClips };

test('local source: id-only request, local playback, server render, no re-select', () => {
  const r = sourceRoute(local, { url: 'https://www.youtube.com/watch?v=stale_input' });
  assert.equal(r.type, 'local');
  assert.deepEqual(r.request, { video_id: local.video_id, video_url: '', source_type: 'local' });
  assert.equal(r.playbackUrl, '/api/local-media/local_0123456789abcdef');
  assert.equal(r.fullVideoUrl, '/api/local-media/local_0123456789abcdef?download=1');   // the original file, no job
  assert.equal(r.serverRenderOnly, true);    // no browser render, so no /api/dj/measure-gain upload either
  assert.equal(r.needsLocalFile, false);     // the reload guard never fires: the server owns the file
  assert.ok(!JSON.stringify(r).includes('youtube'));
});

test('source type comes from the field, not the id', () => {
  assert.equal(resultSourceType({ video_id: 'upload_x', source_type: 'local' }), 'local');
  assert.equal(resultSourceType({ video_id: 'local_0123456789abcdef', source_type: 'youtube' }), 'youtube');
  // an id alone never makes a local source (legacy fallback covers only the older prefixes)
  assert.equal(resultSourceType({ video_id: 'local_0123456789abcdef' }), 'youtube');
  assert.equal(resultSourceType({ video_id: 'upload_ab12_set' }), 'upload');
});

test('other sources keep their routes', () => {
  const yt = sourceRoute({ video_id: 'dQw4w9WgXcQ', source_type: 'youtube' }, { url: ' https://youtu.be/dQw4w9WgXcQ ' });
  assert.deepEqual(yt.request, { video_id: 'dQw4w9WgXcQ', video_url: 'https://youtu.be/dQw4w9WgXcQ' });
  assert.equal(yt.playbackUrl, null);
  assert.equal(yt.fullVideoUrl, null);   // YouTube/uploads keep the server download job
  assert.equal(sourceRoute({ video_id: 'dQw4w9WgXcQ', source_type: 'youtube' }).request.video_url, 'https://www.youtube.com/watch?v=dQw4w9WgXcQ');

  const up = { video_id: 'upload_ab12_set', source_type: 'upload' as const, clips: djClips };
  assert.equal(sourceRoute(up).request.video_url, '/api/video/upload_ab12_set');
  assert.equal(sourceRoute(up).playbackUrl, '/api/video/upload_ab12_set');
  assert.equal(sourceRoute(up).needsLocalFile, true);                         // DJ upload after reload
  assert.equal(sourceRoute(up, { hasLocalFile: true }).needsLocalFile, false);
  assert.equal(sourceRoute({ ...up, clips: [{}] }).needsLocalFile, false);    // transcript upload: server copy is fine

  const blob = sourceRoute({ video_id: 'upload_q', source_type: 'upload', video_url: 'blob:http://x/1' });
  assert.equal(blob.request.video_url, '/api/video/upload_q');                // blob: URLs never go to the server
  assert.equal(sourceRoute({ video_id: 'gdrive_abc', source_type: 'gdrive' }).request.video_url, '/api/video/gdrive_abc');
});
