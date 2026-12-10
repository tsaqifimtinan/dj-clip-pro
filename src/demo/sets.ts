export interface DemoSet {
  /** Folder name in public/demo/, which holds analysis.json, set.mp4 and poster.jpg. */
  id: string;
  title: string;
  artist: string;
  bpm: number;
  /** Seconds. */
  duration: number;
}

export const DEMO_SETS: readonly DemoSet[] = [
  { id: 'set-01', title: 'Sample set 1', artist: 'Unknown artist', bpm: 129, duration: 600 },
];
