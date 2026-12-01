from typing import Any, Dict, List, Optional
from pydantic import BaseModel

class RawVideoDownloadRequest(BaseModel):
    video_url: str
    video_id: str
    title: Optional[str] = None
    cookies: Optional[str] = None
    source_type: Optional[str] = None   # "local": video_id is a registered local file

class PrepareSourceRequest(BaseModel):
    video_url: Optional[str] = None
    video_id: Optional[str] = None
    cookies: Optional[str] = None
    max_end_time: Optional[float] = None
    clips: Optional[List[Dict[str, Any]]] = None
    source_type: Optional[str] = None

class RawClipDownloadRequest(BaseModel):
    video_url: str
    video_id: str
    start_time: float
    end_time: float
    title: Optional[str] = None
    cookies: Optional[str] = None
    proxy: Optional[str] = None
    source_type: Optional[str] = None   # "local": slice the registered file in place
    aspect_ratio: Optional[str] = None  # "9:16": center-crop to vertical; anything else keeps the source frame

class CookiesSaveRequest(BaseModel):
    cookies: Optional[str] = None
    cookies_content: Optional[str] = None
