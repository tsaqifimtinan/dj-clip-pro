// Record one real DJ analysis for the static demo: every SSE event with its timing, plus the final result.
// usage: npx tsx scripts/record-analysis.ts <set-id> <local media path | YouTube or Google Drive URL>
// Needs the backend running (npm run dev-backend). BACKEND_PORT defaults to 27889.
import { request } from 'node:http';
import type { IncomingMessage } from 'node:http';
import { existsSync, mkdirSync, writeFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { DEFAULT_DJ_OPTIONS } from '../src/types.ts';
import type { AnalyzeResponse } from '../src/types.ts';
import { normalizeDjOptions } from '../src/utils/djOptions.ts';

const PORT = process.env.BACKEND_PORT || '27889';

function fail(msg: string): never {
  console.error(`\nError: ${msg}`);
  process.exit(1);
}

const [setId, source, ...extra] = process.argv.slice(2);
if (!setId || !source || extra.length) {
  fail('usage: npx tsx scripts/record-analysis.ts <set-id> <local media path | URL>   (quote paths with spaces)');
}
if (!/^[A-Za-z0-9][A-Za-z0-9_-]*$/.test(setId)) fail(`set id "${setId}" may only contain letters, digits, - and _.`);

const isUrl = /^https?:\/\//i.test(source);
const sourcePath = isUrl ? '' : resolve(source);
if (sourcePath && !existsSync(sourcePath)) fail(`file not found: ${sourcePath}`);

// Same body as the DJ branch of handleAnalyze in src/hooks/useVideoAnalysis.ts, with the UI's default options.
const body = JSON.stringify({
  url: isUrl ? source.trim() : '',
  source_path: sourcePath || undefined,
  mode: 'dj',
  dj: normalizeDjOptions(DEFAULT_DJ_OPTIONS),
});

// node:http, not fetch: Node's fetch aborts after 5 silent minutes, and a long set can take that between two events.
const post = () => new Promise<IncomingMessage>((ok, reject) => {
  const req = request({
    host: '127.0.0.1', port: PORT, path: '/api/analyze', method: 'POST',
    headers: { 'Content-Type': 'application/json', 'Content-Length': Buffer.byteLength(body) },
  }, ok);
  req.on('error', reject);
  req.end(body);
});

async function record() {
  let last = performance.now();
  const res = await post();
  res.setEncoding('utf8');

  if (res.statusCode !== 200) {   // validation errors (403/422) arrive as JSON before any SSE
    let text = '';
    for await (const chunk of res) text += chunk;
    throw new Error(`backend answered HTTP ${res.statusCode}: ${text.slice(0, 500)}`);
  }

  const events: { delayMs: number; data: Record<string, unknown> }[] = [];
  let result: AnalyzeResponse | null = null;
  let buffer = '';
  for await (const chunk of res) {
    buffer += chunk;
    const parts = buffer.split('\n\n');
    buffer = parts.pop() ?? '';
    for (const line of parts.flatMap((p) => p.split('\n'))) {
      if (!line.startsWith('data: ')) continue;
      const data = JSON.parse(line.slice(6));
      if (data.error) throw new Error(`analysis failed: ${data.error}`);
      const now = performance.now();
      events.push({ delayMs: Math.round(now - last), data });
      last = now;
      if (data.done) result = data.result;
      else console.log(`${String(data.overall_progress ?? '').padStart(3)}%  ${data.stage ?? ''}: ${data.detail ?? ''}`);
    }
  }
  if (!result) throw new Error('the backend closed the stream before sending a result.');
  return { events, result };
}

try {
  const recording = await record();
  const out = resolve(dirname(fileURLToPath(import.meta.url)), '../public/demo', setId, 'analysis.json');
  mkdirSync(dirname(out), { recursive: true });
  writeFileSync(out, JSON.stringify(recording, null, 2) + '\n');
  console.log(`\nSaved ${recording.events.length} events and ${recording.result.clips.length} clips to ${out}`);
} catch (e) {   // nothing is written on failure, so an earlier good recording survives
  const err = e as NodeJS.ErrnoException;
  if (err.code === 'ECONNREFUSED') {
    fail(`the backend is not running on port ${PORT}. Start it with "npm run dev-backend", wait until it is ready, then run this again.`);
  }
  fail(err.message || String(err));
}
