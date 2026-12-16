export interface HistoryEntry {
  video_id: string;
  title: string;
  duration_pref: string;
  clip_count: number;
  analyzed_at: string;
  thumbnail: string;
  url: string;
  source_type?: 'youtube' | 'upload' | 'gdrive' | 'twitch';
  video_url?: string;
  range_suffix?: string;
  summary?: string;
  clip_titles?: string[];
  key_quotes?: string[];
  manual_count?: number;     // saved manual clips included in clip_count
}

export interface HeatmapPoint {
  start_time: number;
  end_time: number;
  value: number;
}

export interface TranscriptLine {
  start: number;
  end: number;
  text: string;
  engagement?: number;
}

export interface ViralClip {
  title: string;
  start_time: number;
  end_time: number;
  hook_time?: number;
  virality_score: number;
  key_quotes: string[];
  transcript: string;
  title_suggestion?: string;
  caption_suggestion?: string;
  hashtag_suggestion?: string;
  bpm?: number | null;
  kind?: 'drop' | 'build' | 'peak' | null;
  gain_db?: number | null;   // DJ: analysis-time loudness gain (YouTube/Drive); null = measure at render time
  cand_id?: number | null;   // DJ: candidate id in the run log (telemetry)
  rank?: number | null;      // DJ: 1-based position in the detector's list (telemetry)
  source?: 'manual';         // added by the user, persisted in cheat_clip_user_clips_<video_id>
}

export type AnalysisMode = 'transcript' | 'dj';

// Subset of the backend DjOptions the UI exposes; min_gap / pre/post roll keep their server defaults.
export interface DjOptions {
  min_len: number;
  max_len: number;
  max_clips: number;
  snap_to_bar: boolean;
}

export const DEFAULT_DJ_OPTIONS: DjOptions = { min_len: 20, max_len: 45, max_clips: 10, snap_to_bar: true };

export interface AnalyzeResponse {
  video_id: string;
  title: string;
  duration: number;
  heatmap: HeatmapPoint[];
  summary: string;
  clips: ViralClip[];
  transcript?: TranscriptLine[];
  model?: string;
  video_url?: string;
  source_type?: 'youtube' | 'upload' | 'gdrive' | 'twitch' | 'local';
  source_width?: number;     // 'local': video size; absent = audio-only
  source_height?: number;
  run_id?: string | null;    // DJ: run log id; absent = this analysis wasn't logged (telemetry off)
  set_id?: string | null;    // DJ: telemetry set id (uploads: hash of the audio, stable across re-uploads)
}

export type AspectRatioOption = '9:16' | '1:1' | '4:3' | '16:9' | '16:9_landscape';
export type BackgroundStyle = 'black' | 'blurred' | 'crop';   // 'crop': 9:16 centre crop on every renderer (DJ, vertical sources)
export type CaptionStyle = 
  | 'viral_pop' 
  | 'beast_punch' 
  | 'cyber_violet' 
  | 'fire_red' 
  | 'electric_cyan' 
  | 'golden_aura' 
  | 'clean_minimal' 
  | 'none';
export type CaptionFont = 
  | 'Outfit' 
  | 'Montserrat' 
  | 'Inter' 
  | 'Impact' 
  | 'Bebas Neue' 
  | 'Anton' 
  | 'Poppins' 
  | 'Arial Black'
  | (string & {});
export type TitlePosition = 'auto' | 'safe_zone' | 'middle' | 'none';
export type TitleDurationOption = 'entire' | '5s' | '10s';
export type SubtitlePositionMode = 'bottom' | 'center';
export type StreamerPreset = 'none' | 'split_top_cam' | 'pip_corner';
export type FacecamPosition = 'auto' | 'bottom_right' | 'top_right' | 'bottom_left' | 'top_left' | 'center' | 'left' | 'right';
export type FontSizeOption = 'small' | 'medium' | 'big' | 'custom';
export type TextCaseOption = 'uppercase' | 'capitalize' | 'lowercase';
export type HardwareAccelOption = 'auto' | 'nvenc' | 'amf' | 'qsv' | 'cpu' | 'browser_wasm' | 'client_gpu';

export interface FontItem {
  name: string;
  is_custom: boolean;
  filename?: string | null;
  url?: string | null;
}

export interface HardwareAccelInfo {
  status: string;
  active_default: string;
  recommended: string;
  gpu_name?: string | null;
  support: {
    nvenc: boolean;
    amf: boolean;
    qsv: boolean;
    cpu: boolean;
    recommended: string;
    gpu_name?: string | null;
  };
  options: Array<{
    id: HardwareAccelOption;
    label: string;
    sub: string;
    available: boolean;
  }>;
}

export interface RenderSettings {
  renderEngine?: 'server' | 'client';
  aspectRatio: AspectRatioOption;
  backgroundStyle: BackgroundStyle;
  enableFaceTracking: boolean;
  streamerPreset: StreamerPreset;
  facecamPosition?: FacecamPosition;
  faceBox?: { found?: boolean; cx: number; cy: number; w?: number; h?: number; type?: string };
  titleText?: string;
  titlePrefix?: string;
  titleSuffix?: string;
  fileNamePrefix?: string;
  fileNameSuffix?: string;
  titlePosition: TitlePosition;
  titleDuration?: TitleDurationOption;
  titleFont?: CaptionFont;
  titleFontSize?: FontSizeOption;
  titleFontSizePx?: number;
  titleTextCase?: TextCaseOption;
  subtitlesEnabled?: boolean;
  captionStyle: CaptionStyle;
  captionFont: CaptionFont;
  fontSize: FontSizeOption;
  fontSizePx?: number;
  textCase: TextCaseOption;
  titleYPercent?: number;
  titleXPercent?: number;
  cropXPercent?: number;
  subtitleYPercent?: number;
  subtitleOffsetSeconds?: number;
  subtitlePositionMode?: SubtitlePositionMode;
  subtitleCenterYPercent?: number;
  selectedClips: ViralClip[];
  // Background Music
  bgmEnabled?: boolean;
  bgmFilePath?: string;
  bgmFileName?: string;
  bgmVolume?: number; // 0 to 100%
  bgmStartOffset?: number; // seconds from start of audio track
  // Hook SFX
  hookSfxEnabled?: boolean;
  hookSfxFilePath?: string;
  hookSfxFileName?: string;
  hookSfxVolume?: number; // 0 to 150%
  // Raw Audio / Voice Boost
  originalAudioVolume?: number; // 0 to 200%
  // Watermark
  watermarkEnabled?: boolean;
  watermarkType?: 'image' | 'text';
  watermarkFilePath?: string;
  watermarkUrl?: string;
  watermarkText?: string;
  watermarkSize?: number; // 5 to 50%
  watermarkOpacity?: number; // 10 to 100%
  watermarkX?: number; // 0 to 100%
  watermarkY?: number; // 0 to 100%
  // Hardware Acceleration / Video Encoder
  hardwareAccel?: HardwareAccelOption;
  // Multi-Segment Merged Highlight Video
  renderMode?: 'separate' | 'merged';
  compilationTitle?: string;
  // Audio polish (server render path; DJ mode sets 0.3 s / true)
  audioFadeSec?: number;
  loudnorm?: boolean;
}

export type RenderStepKey = 'fetch_source' | 'slice_clip' | 'prep_assets' | 'rendering_gpu' | 'finalizing';

export interface SourcePrepProgress {
  status: 'idle' | 'checking' | 'downloading' | 'ready' | 'error';
  video_id?: string;
  progress_percent: number;
  downloaded?: string;
  total?: string;
  speed?: string;
  eta?: string;
  detail?: string;
  error_message?: string;
}

export interface RenderClipStatus {
  clip_index: number;
  title: string;
  base_title?: string;
  status: 'pending' | 'downloading' | 'transcribing' | 'tracking' | 'rendering' | 'completed' | 'error' | 'cancelled';
  progress_percent: number;
  // Step-by-step pipeline tracking
  current_step?: number;         // 1, 2, 3, or 4
  total_steps?: number;          // Default: 4
  step_key?: RenderStepKey;
  step_name?: string;
  step_progress?: number;        // Sub-progress 0 - 100%
  step_detail?: string;          // Informative live ticker message
  elapsed_sec?: number;
  eta_sec?: number;
  download_url?: string;
  renderer?: 'webcodecs' | 'wasm';   // browser engine that produced the file (client renders only)
  no_loudness?: boolean;   // DJ client render: gain measurement failed, fades only
  error_message?: string;
  error?: string;
}

export interface BatchRenderProgress {
  batch_id: string;
  total_clips: number;
  current_clip_index: number;
  overall_status: 'running' | 'completed' | 'error' | 'cancelled' | 'cancelling';
  zip_url?: string;
  error_message?: string;
  warning_message?: string;
  source_prep?: SourcePrepProgress;
  clips: RenderClipStatus[];
}
