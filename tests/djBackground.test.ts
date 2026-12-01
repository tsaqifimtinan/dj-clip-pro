// Run: npm test (Node type stripping; see renderRouting.test.ts)
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { gradientFor, hashString, wrapLines } from '../src/utils/djBackground.ts';

const mono = (s: string) => s.length * 10;   // 10 px per character

test('gradient is deterministic in the set title and differs between titles', () => {
  assert.deepEqual(gradientFor('Boiler Room Berlin'), gradientFor('Boiler Room Berlin'));
  assert.deepEqual(gradientFor('  boiler room berlin '), gradientFor('Boiler Room Berlin'));
  assert.notDeepEqual(gradientFor('Boiler Room Berlin'), gradientFor('Cercle Live'));
  assert.equal(hashString(''), 0x811c9dc5);
});

test('wraps on word boundaries', () => {
  assert.deepEqual(wrapLines('Drop @ 01:00', 100, mono), ['Drop @', '01:00']);
  assert.deepEqual(wrapLines('one two three', 200, mono), ['one two three']);
});

test('max 3 lines with an ellipsis on overflow', () => {
  const lines = wrapLines('aaaa bbbb cccc dddd eeee ffff', 80, mono);   // 6 lines' worth
  assert.equal(lines.length, 3);
  assert.ok(lines[2].endsWith('…'));
  assert.ok(lines.every(l => mono(l) <= 80));
});

test('a word wider than a line is cut by character', () => {
  const lines = wrapLines('Supercalifragilistic', 50, mono);
  assert.ok(lines.every(l => mono(l) <= 50), JSON.stringify(lines));
  assert.ok(lines[2].endsWith('…'));
});
