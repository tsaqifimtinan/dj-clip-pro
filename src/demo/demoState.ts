import { DEMO_SETS } from './sets.ts';

let selected = DEMO_SETS[0].id;

/** The video is the one large file, so VITE_DEMO_MEDIA_BASE can point it at other storage: <base>/<set-id>/set.mp4. */
const MEDIA_BASE = (import.meta.env?.VITE_DEMO_MEDIA_BASE?.trim() || '/demo').replace(/\/+$/, '');   // no env under node --test
// ?v=2: the first deploy had no videos, and browsers may keep its 404 for a year (see Cache-Control in vercel.json).
export const videoUrl = (id: string) => `${MEDIA_BASE}/${id}/set.mp4?v=2`;

export const getSelectedSet = () => selected;

export function setSelectedSet(id: string) {
  if (!DEMO_SETS.some((s) => s.id === id)) throw new Error(`Unknown demo set: ${id}`);
  selected = id;
}
