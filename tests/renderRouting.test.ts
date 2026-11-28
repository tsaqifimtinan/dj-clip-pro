// Run: npm test
// Relies on Node's built-in TypeScript type stripping (Node >= 22.18 / 23.6), so the imported modules must use
// erasable syntax only: no enums, namespaces or constructor parameter properties (tsconfig enforces erasableSyntaxOnly).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { resolveUploadRenderer } from '../src/utils/renderRouting.ts';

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
