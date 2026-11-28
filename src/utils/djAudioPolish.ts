// DJ clip audio polish for the browser renderers, matching the server render (build_audio_polish_chain):
// one constant gain from the server's EBU R128 measurement, then linear fade in/out (afade's default curve).

export interface AudioPolish {
  fadeSec: number;
  loudness: boolean;
  gainDb?: number | null;       // clip.gain_db from analysis (YouTube/Drive); null/undefined = measure the clip
  onNoLoudness?: () => void;    // measurement failed: render continues with fades only
}

/** POSTs clip audio (16-bit WAV) to the server. gain_db is null for silence. Throws on network/HTTP failure. */
export async function measureGain(wav: Blob): Promise<number | null> {
  const form = new FormData();
  form.append('file', wav, 'clip.wav');
  const res = await fetch('/api/dj/measure-gain', { method: 'POST', body: form });
  if (!res.ok) throw new Error(`measure-gain HTTP ${res.status}: ${(await res.text()).slice(0, 200)}`);
  const body = await res.json();
  return typeof body.gain_db === 'number' ? body.gain_db : null;
}

/** gain = clip.gain_db ?? measureGain(clip audio). Returns null (no gain) when loudness is off, silent, or failed. */
export async function resolveGain(p: AudioPolish, getWav: () => Blob | Promise<Blob>): Promise<number | null> {
  if (!p.loudness) return null;
  if (typeof p.gainDb === 'number') return p.gainDb;
  try {
    return await measureGain(await getWav());
  } catch (err) {
    console.warn('[DJ] Loudness measurement failed; rendering with fades only:', err);
    p.onNoLoudness?.();
    return null;
  }
}

const fadeLen = (fadeSec: number, durSec: number) => (fadeSec > 0 && durSec > 0.2 ? Math.min(fadeSec, durSec / 4) : 0);

/** In place on planar PCM (WebCodecs): gain, then fade in over [0, f] and out over [end - f, end]. */
export function applyPolish(channels: Float32Array[], sampleRate: number, gainDb: number | null, fadeSec: number): void {
  const n = channels[0]?.length ?? 0;
  const g = gainDb == null ? 1 : 10 ** (gainDb / 20);
  const f = Math.round(fadeLen(fadeSec, n / sampleRate) * sampleRate);
  for (const ch of channels) {
    for (let i = 0; i < n; i++) {
      let k = g;
      if (i < f) k *= i / f;
      if (n - 1 - i < f) k *= (n - 1 - i) / f;
      ch[i] *= k;
    }
  }
}

/** -af chain for ffmpeg.wasm; same steps as the server's build_audio_polish_chain (incl. the 50 ms -shortest margin). */
export function polishFilter(durSec: number, gainDb: number | null, fadeSec: number): string | null {
  const steps: string[] = [];
  if (gainDb != null) steps.push(`volume=${gainDb.toFixed(2)}dB`);
  const f = fadeLen(fadeSec, durSec);
  if (f > 0) {
    const end = durSec - 0.05;
    steps.push(`atrim=end=${end.toFixed(3)}`, `afade=t=in:st=0:d=${f.toFixed(3)}`,
      `afade=t=out:st=${Math.max(0, end - f).toFixed(3)}:d=${f.toFixed(3)}`);
  }
  return steps.length ? steps.join(',') : null;
}
