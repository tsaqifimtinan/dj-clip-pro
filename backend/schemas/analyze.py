from typing import List, Literal, Optional, Union
from pydantic import BaseModel, Field, model_validator

class ViralClip(BaseModel):
    title: str = Field(description="Catchy clip title, max 8 words. MUST NEVER use first-person pronouns ('I', 'me', 'my', 'saya', 'aku'). Attribute to the speaker/host by name, role, or use objective framing.")
    start_time: float = Field(description="Clip start in seconds, aligned to a sentence boundary")
    end_time: float = Field(description="Clip end in seconds, aligned to a sentence boundary")
    hook_time: float = Field(description="Absolute timestamp in seconds from video start where the potential hook occurs inside this clip range (must be >= start_time and <= end_time)")
    virality_score: int = Field(description="Virality score 1-100")
    key_quotes: List[str] = Field(description="1-2 key quotes from the clip")
    transcript: str = Field(description="Spoken text of the clip")
    title_suggestion: str = Field(default="", description="Catchy alternative title suggestion. MUST NEVER use first-person pronouns ('I', 'me', 'my'). Attribute to speaker or objective topic.")
    caption_suggestion: str = Field(default="", description="Engaging social media caption suggestion attributing quotes or insights to the speaker.")
    hashtag_suggestion: str = Field(default="", description="Relevant hashtags suggestion (e.g. #hashtag1 #hashtag2)")
    bpm: Optional[float] = Field(default=None, description="DJ mode only: set tempo")
    kind: Optional[Literal["drop", "build", "peak"]] = Field(default=None, description="DJ mode only: moment type")
    gain_db: Optional[float] = Field(default=None, description="DJ mode only: loudness gain measured on the native-rate audio (YouTube/Drive); None = measure at render time")
    cand_id: Optional[int] = Field(default=None, description="DJ mode only: candidate id in the run log (bar index)")
    rank: Optional[int] = Field(default=None, description="DJ mode only: 1-based position in the detector's list (= shown.json rank)")

class ViralClipGemini(BaseModel):
    title: str = Field(description="Catchy clip title, max 8 words, in the EXACT SAME LANGUAGE as the video transcript (STRICT ZERO-TRANSLATION RULE: English is English, Indonesian is Indonesian, Spanish is Spanish). NEVER use first-person pronouns ('I', 'me', 'my', 'myself', 'aku', 'saya'). Attribute to the person speaking by name, host/guest title, or use third-person objective framing so it does not look like the user's opinion.")
    start_time: float = Field(description="Clip start in seconds, aligned to a sentence boundary")
    end_time: float = Field(description="Clip end in seconds, aligned to a sentence boundary")
    hook_time: float = Field(description="Absolute timestamp in seconds from video start where the potential hook occurs inside this clip range (must be >= start_time and <= end_time)")
    virality_score: int = Field(description="Virality score 1-100")
    key_quotes: List[str] = Field(description="1-2 verbatim quotes directly spoken in the clip, in the original language of the video without translation")
    title_suggestion: str = Field(default="", description="Catchy alternative title suggestion in the EXACT SAME LANGUAGE as the video transcript (DO NOT translate). STRICT RULE: NEVER use first-person ('I', 'me', 'my', 'saya', 'aku'). Attribute to the speaker/host/guest by name or topic.")
    caption_suggestion: str = Field(default="", description="Engaging social media caption suggestion written in the EXACT SAME LANGUAGE as the video transcript (DO NOT translate to any other language), attributing insights or story to the speaker.")
    hashtag_suggestion: str = Field(default="", description="Relevant hashtags suggestion in the SAME LANGUAGE as the video transcript (e.g. #hashtag1 #hashtag2)")

class VideoAnalysis(BaseModel):
    summary: str = Field(description="1-2 sentence video summary in the EXACT SAME LANGUAGE as the video transcript (STRICT ZERO-TRANSLATION RULE: English stays English, Indonesian stays Indonesian, Spanish stays Spanish), followed by 2-4 relevant hashtags")
    clips: List[ViralClipGemini] = Field(description="List of viral clip candidates, sorted by virality_score desc")

MAX_CLIP_LEN_SEC = 120   # DJ clip length limit: DjOptions, the UI clamp (src/utils/djOptions.ts) and /api/dj/measure-gain


class DjOptions(BaseModel):
    min_len: float = Field(20.0, ge=5, le=MAX_CLIP_LEN_SEC)
    max_len: float = Field(45.0, ge=5, le=MAX_CLIP_LEN_SEC)
    max_clips: int = Field(10, ge=1, le=50)
    min_gap: float = Field(30.0, ge=0, le=600)
    snap_to_bar: bool = True
    pre_roll_bars: int = Field(4, ge=0, le=32)
    post_roll_bars: int = Field(4, ge=0, le=32)

    @model_validator(mode="after")
    def _len_order(self) -> "DjOptions":
        if self.max_len < self.min_len:
            raise ValueError("max_len must be >= min_len")
        return self

class AnalyzeRequest(BaseModel):
    url: str = Field(..., description="YouTube video URL")
    duration: str = Field("30s", description="Target clip duration: '15s', '30s', '60s', or 'auto'")
    api_key: Optional[str] = Field(None, description="Optional custom Gemini or fallback API key provided by the user")
    api_provider: Optional[str] = Field("gemini", description="AI provider: 'gemini' or 'openrouter'")
    openrouter_key: Optional[str] = Field(None, description="Optional OpenRouter API key provided by the user")
    openrouter_model: Optional[str] = Field(None, description="Preferred OpenRouter model name (e.g. 'google/gemini-2.5-flash')")
    model: Optional[str] = Field("gemini-2.0-flash", description="Preferred model name")
    custom_prompt: Optional[str] = Field(None, description="Optional custom focus prompt for clips search")
    range_start: Optional[float] = Field(None, description="Search range start in seconds")
    range_end: Optional[float] = Field(None, description="Search range end in seconds")
    subtitles: Optional[str] = Field(None, description="Optional manual subtitles text (SRT or TXT)")
    subtitles_filename: Optional[str] = Field(None, description="Optional manual subtitles filename")
    target_clip_count: Optional[Union[int, str]] = Field(None, description="Optional target number of clips or 'auto'")
    proxy: Optional[str] = Field(None, description="Optional custom proxy URL")
    cookies: Optional[str] = Field(None, description="Optional user YouTube cookies from browser LocalStorage")
    transcript_language: Optional[str] = Field("id", description="Target transcript language for YouTube auto transcripts: 'id' or 'en'")
    mode: Literal["transcript", "dj"] = Field("transcript", description="'dj' = audio-only drop/peak detection, no API key needed")
    dj: Optional[DjOptions] = Field(None, description="DJ mode options")
    source_path: Optional[str] = Field(None, description="DJ mode, localhost + local install only: absolute path of a media file read in place")

class HeatmapPoint(BaseModel):
    start_time: float
    end_time: float
    value: float

class TranscriptLine(BaseModel):
    start: float
    end: float
    text: str
    engagement: Optional[float] = None

class AnalyzeResponse(BaseModel):
    video_id: str
    title: str
    channel: Optional[str] = None
    duration: float
    heatmap: List[HeatmapPoint]
    summary: str
    clips: List[ViralClip]
    transcript: Optional[List[TranscriptLine]] = None
    model: Optional[str] = None
    video_url: Optional[str] = None
    source_type: Optional[str] = "youtube"
    source_width: Optional[int] = None    # "local" sources: video size; None = audio-only
    source_height: Optional[int] = None
    run_id: Optional[str] = None          # DJ mode: run log folder (data/logs/runs/<run_id>); None = not logged
    set_id: Optional[str] = None          # DJ mode: telemetry set id (uploads: upload_<audio sha256[:12]>); None = use video_id
