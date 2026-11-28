/**
 * Client-side audio extractor & video metadata reader using Web Audio API & HTML5 Video.
 * Extracts lightweight WAV audio directly in the user's browser, reducing upload payload by >95%
 * (e.g. a 1GB video upload becomes a ~10-25MB audio file sent to server).
 */

export interface VideoClientMetadata {
  duration: number;
  width: number;
  height: number;
  objectUrl: string;
}

/**
 * Reads video duration, width, and height client-side via HTML5 video element.
 */
export async function extractVideoClientMetadata(file: File): Promise<VideoClientMetadata> {
  return new Promise((resolve, reject) => {
    const video = document.createElement('video');
    video.preload = 'metadata';
    const objectUrl = URL.createObjectURL(file);

    video.onloadedmetadata = () => {
      const duration = Number(video.duration) || 0;
      const width = video.videoWidth || 1920;
      const height = video.videoHeight || 1080;
      resolve({ duration, width, height, objectUrl });
    };

    video.onerror = () => {
      URL.revokeObjectURL(objectUrl);
      reject(new Error('Unable to read video file metadata in browser. Please check format.'));
    };

    video.src = objectUrl;
  });
}

/** Downmixes an AudioBuffer to mono and encodes it as 16-bit WAV at the buffer's own sample rate. */
export function audioBufferToWav(buffer: AudioBuffer): Blob {
  const mono = new Float32Array(buffer.length);
  for (let c = 0; c < buffer.numberOfChannels; c++) {
    const src = buffer.getChannelData(c);
    for (let i = 0; i < buffer.length; i++) mono[i] += src[i] / buffer.numberOfChannels;
  }
  return pcmToWav([mono], buffer.sampleRate);
}

/** Encodes planar Float32 channels (equal length) as an interleaved 16-bit PCM WAV Blob. */
export function pcmToWav(channels: Float32Array[], sampleRate: number): Blob {
  const numChannels = channels.length;
  const frames = channels[0]?.length ?? 0;
  const blockAlign = numChannels * 2;
  const dataSize = frames * blockAlign;
  const view = new DataView(new ArrayBuffer(44 + dataSize));
  const writeString = (offset: number, str: string) => {
    for (let i = 0; i < str.length; i++) view.setUint8(offset + i, str.charCodeAt(i));
  };

  writeString(0, 'RIFF');
  view.setUint32(4, 36 + dataSize, true);
  writeString(8, 'WAVE');
  writeString(12, 'fmt ');
  view.setUint32(16, 16, true);           // PCM SubChunk1Size
  view.setUint16(20, 1, true);            // PCM format
  view.setUint16(22, numChannels, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * blockAlign, true);   // ByteRate
  view.setUint16(32, blockAlign, true);
  view.setUint16(34, 16, true);           // bits per sample
  writeString(36, 'data');
  view.setUint32(40, dataSize, true);

  let offset = 44;
  for (let i = 0; i < frames; i++) {
    for (let c = 0; c < numChannels; c++, offset += 2) {
      const s = Math.max(-1, Math.min(1, channels[c][i]));
      view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
    }
  }
  return new Blob([view.buffer], { type: 'audio/wav' });
}

/**
 * Extracts audio from a video File in the browser using Web Audio API.
 * Returns a lightweight WAV File ready for speech transcription.
 */
export async function extractAudioFromVideoClient(
  videoFile: File,
  onProgress?: (stage: string) => void,
  sampleRate = 16000,   // Whisper rate; DJ mode passes 22050 (the detector's analysis rate, same as dj_eval.py)
): Promise<{ audioFile: File; metadata: VideoClientMetadata }> {
  onProgress?.('Inspecting video stream and metadata...');
  const metadata = await extractVideoClientMetadata(videoFile);

  try {
    onProgress?.('Decoding audio track in browser memory (Web Audio API)...');
    const arrayBuf = await videoFile.arrayBuffer();

    const AudioContextClass = window.AudioContext || (window as any).webkitAudioContext;
    const audioCtx = new AudioContextClass({ sampleRate });

    let audioBuffer: AudioBuffer;
    try {
      audioBuffer = await audioCtx.decodeAudioData(arrayBuf);
    } finally {
      await audioCtx.close();
    }

    onProgress?.(`Encoding ${(sampleRate / 1000).toFixed(sampleRate % 1000 ? 2 : 0)} kHz mono audio for analysis...`);
    const wavBlob = audioBufferToWav(audioBuffer);
    const cleanBaseName = videoFile.name.replace(/\.[^/.]+$/, '');
    const audioFile = new File([wavBlob], `${cleanBaseName}_audio.wav`, { type: 'audio/wav' });

    return { audioFile, metadata };
  } catch (err) {
    console.warn('Client-side Web Audio decode failed or unsupported codec, falling back to direct stream:', err);
    // Return original video file as graceful fallback
    return { audioFile: videoFile, metadata };
  }
}
