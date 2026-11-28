import type { HardwareAccelOption } from '../types';

export type BrowserRenderer = 'webcodecs' | 'wasm';

/**
 * Which browser engine renders an uploaded file. The browser must render uploads, so a server encoder
 * choice (nvenc/amf/qsv/auto) can't apply; WebCodecs is used instead of falling to WASM by accident.
 * Explicit WASM choices (cpu, browser_wasm) are respected. Only the per-render value changes, never the saved setting.
 */
export function resolveUploadRenderer(
  hardwareAccel: HardwareAccelOption | undefined,
  hasVideoEncoder: boolean,
): BrowserRenderer {
  if (!hasVideoEncoder || hardwareAccel === 'cpu' || hardwareAccel === 'browser_wasm') return 'wasm';
  return 'webcodecs';
}
