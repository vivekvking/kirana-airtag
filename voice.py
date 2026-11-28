"""Hosted open-weight Whisper through OpenRouter; no local inference or audio storage."""
import base64
import json
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class VoiceError(Exception):
    pass


DEFAULT_MODEL = "openai/whisper-large-v3-turbo"
OPEN_MODELS = {DEFAULT_MODEL, "openai/whisper-large-v3"}
MAX_AUDIO_BYTES = 12 * 1024 * 1024
MAX_SECONDS = 90
MIME_FORMATS = {
    "audio/wav": "wav", "audio/wave": "wav", "audio/x-wav": "wav",
    "audio/mpeg": "mp3", "audio/mp3": "mp3", "audio/flac": "flac", "audio/x-flac": "flac",
    "audio/mp4": "m4a", "audio/m4a": "m4a", "audio/x-m4a": "m4a",
    "audio/ogg": "ogg", "audio/webm": "webm", "video/webm": "webm", "audio/aac": "aac",
}


def model_name():
    return os.environ.get("OPENROUTER_VOICE_MODEL") or DEFAULT_MODEL


def configured():
    return bool(os.environ.get("OPENROUTER_API_KEY", "").strip())


def transcribe(audio, language="auto", audio_format="wav"):
    if language not in ("auto", "hi", "en"):
        raise ValueError("Choose auto, Hindi/Hinglish, or English for voice.")
    if not audio or len(audio) > MAX_AUDIO_BYTES:
        raise ValueError("Upload an audio clip under 12 MB.")
    if audio_format not in set(MIME_FORMATS.values()):
        raise ValueError("Use WAV, MP3, FLAC, M4A, OGG, WebM or AAC audio.")
    if not configured():
        raise VoiceError("Add OPENROUTER_API_KEY to .env and restart the server to transcribe voice.")
    model = model_name()
    if model not in OPEN_MODELS:
        raise VoiceError("Choose an open-weight Whisper model in OPENROUTER_VOICE_MODEL.")
    payload = {"model": model, "input_audio": {"data": base64.b64encode(audio).decode("ascii"), "format": audio_format},
               "temperature": 0, "response_format": "json"}
    if language != "auto":
        payload["language"] = language
    request = Request("https://openrouter.ai/api/v1/audio/transcriptions",
                      data=json.dumps(payload).encode(), headers={
                          "Authorization": "Bearer " + os.environ["OPENROUTER_API_KEY"].strip(),
                          "Content-Type": "application/json", "X-Title": "Kirana Order Desk"})
    try:
        with urlopen(request, timeout=65) as response:
            result = json.load(response)
        if not isinstance(result, dict) or not isinstance(result.get("text"), str):
            raise VoiceError("OpenRouter returned an invalid transcript. Please retry.")
        text = result["text"].strip()
        if not text:
            raise VoiceError("No clear speech found. Record again or type your order.")
        if len(text) > 5000:
            raise VoiceError("The transcript is too long. Please record a shorter list.")
        return {"text": text, "language": result.get("language") or language, "model": model,
                "needs_confirmation": True}
    except HTTPError as exc:
        errors = {401: "OpenRouter API key was rejected.", 402: "OpenRouter credits are insufficient.",
                  429: "OpenRouter voice is busy. Please retry shortly."}
        raise VoiceError(errors.get(exc.code, f"OpenRouter transcription failed ({exc.code}). Check model/format availability or retry.")) from None
    except (URLError, TimeoutError):
        raise VoiceError("OpenRouter transcription timed out or could not be reached. Retry a shorter clip.") from None
    except (ValueError, TypeError):
        raise VoiceError("OpenRouter returned an invalid transcript. Please retry.") from None
