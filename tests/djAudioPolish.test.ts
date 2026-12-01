// Run: npm test (Node type stripping; see renderRouting.test.ts)
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { applyPolish, polishFilter, resolveGain } from '../src/utils/djAudioPolish.ts';

test('WASM -af chain is byte-identical to the server build_audio_polish_chain', () => {
  // Expected strings printed by backend.video_engine.build_audio_polish_chain for the same inputs.
  assert.equal(polishFilter(30, -4, 0.3),
    'volume=-4.00dB,atrim=end=29.950,afade=t=in:st=0:d=0.300,afade=t=out:st=29.650:d=0.300');
  assert.equal(polishFilter(0.8, 6, 0.3),
    'volume=6.00dB,atrim=end=0.750,afade=t=in:st=0:d=0.200,afade=t=out:st=0.550:d=0.200');
  assert.equal(polishFilter(30, null, 0.3)?.startsWith('atrim='), true);   // failed measurement: fades only
  assert.equal(polishFilter(30, null, 0), null);
});

test('PCM polish: constant gain, 300 ms linear ramps at both ends', () => {
  const sr = 1000;
  const ch = new Float32Array(10 * sr).fill(0.5);
  applyPolish([ch], sr, 20 * Math.log10(0.5), 0.3);   // -6.02 dB -> x0.5
  assert.equal(ch[0], 0);
  assert.ok(Math.abs(ch[150] - 0.125) < 1e-6);         // halfway up the fade-in: 0.5 * 0.5 * 0.5
  assert.ok(Math.abs(ch[5000] - 0.25) < 1e-6);         // body: gain only
  assert.equal(ch[ch.length - 1], 0);
  assert.ok(ch[ch.length - 301] > 0.249 && ch[ch.length - 299] < 0.25);
});

test('gain rule: analysis value wins, measurement failure flags the clip and returns null', async () => {
  let flagged = false;
  const fail = () => { throw new Error('offline'); };
  assert.equal(await resolveGain({ fadeSec: 0.3, loudness: true, gainDb: -3.5 }, fail), -3.5);
  assert.equal(await resolveGain({ fadeSec: 0.3, loudness: false, gainDb: null }, fail), null);
  assert.equal(await resolveGain({ fadeSec: 0.3, loudness: true, gainDb: null, onNoLoudness: () => { flagged = true; } }, fail), null);
  assert.equal(flagged, true);
});
