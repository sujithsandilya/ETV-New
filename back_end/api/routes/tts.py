import os

# Windows: HF Hub uses symlinks by default; without Developer Mode this raises WinError 1314.
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import uuid
import time
import base64
import re
import shutil
import logging
from datetime import datetime
from io import BytesIO
from typing import List

import torch
import soundfile as sf
from app.ffmpeg_setup import configure_pydub_after_import, ensure_ffmpeg_configured

ensure_ffmpeg_configured()
from pydub import AudioSegment
from pydub.utils import which

configure_pydub_after_import()

from fastapi import APIRouter, UploadFile, File, Form, Request, HTTPException, BackgroundTasks, Security
from fastapi.responses import FileResponse
from dotenv import load_dotenv
from sarvamai import SarvamAI

from app.config import BACKEND_ROOT
from app.deps import api_key_header, verify_api_key, get_client_ip

# ----------------------------
# Load environment variables (before OmniVoice — HF_TOKEN etc.)
# ----------------------------
load_dotenv(BACKEND_ROOT / ".env")


# ============================ OmniVoice (lazy — first /correct-tts only) ============================
_omni_model = None
_omni_last_error = None


def _omnivoice_unavailable_detail(exc: Exception | None = None) -> str:
    msg = str(exc or _omni_last_error or "")
    win_symlink = "1314" in msg or "symlink" in msg.lower() or "privilege" in msg.lower()
    base = (
        "OmniVoice (voice clone) is not loaded. "
        "The first Clone can take several minutes while ~800MB of models download."
    )
    if win_symlink:
        return (
            f"{base} On Windows, symlink creation failed. "
            "Add HF_HUB_DISABLE_SYMLINKS=1 to back_end/.env (or enable Developer Mode in "
            "Settings → System → For developers), delete the partial cache folder "
            "%USERPROFILE%\\.cache\\huggingface\\hub\\models--k2-fsa--OmniVoice, "
            "then restart the backend and try Clone again."
        )
    if msg:
        return f"{base} Error: {msg}"
    return base


def get_omni_model():
    """Load OmniVoice on first successful correction request so /generate-tts stays fast."""
    global _omni_model, _omni_last_error
    log = logging.getLogger("TTS")
    if _omni_model is not None:
        return _omni_model
    try:
        from omnivoice import OmniVoice

        log.info("Loading OmniVoice (first Clone may download large models; please wait)...")
        _omni_model = OmniVoice.from_pretrained(
            "k2-fsa/OmniVoice",
            device_map="cuda" if torch.cuda.is_available() else "cpu",
            dtype=torch.float16 if torch.cuda.is_available() else torch.float32,
        )
        _omni_last_error = None
        log.info("OmniVoice loaded successfully (voice cloning ready)")
    except Exception as e:
        _omni_last_error = str(e)
        _omni_model = None
        log.warning("OmniVoice failed to load: %s. Cloning will be disabled.", e)
    return _omni_model


# ================================================================================
SARVAM_API_KEY = os.getenv("SARVAM_API_KEY")

# ----------------------------
# Logger
# ----------------------------
logger = logging.getLogger("TTS")
logger.setLevel(logging.INFO)


router = APIRouter(prefix="/tts", tags=["TTS"])

# ----------------------------
# SarvamAI client
# ----------------------------
client = SarvamAI(api_subscription_key=SARVAM_API_KEY or "")
if not (SARVAM_API_KEY or "").strip():
    logger.warning(
        "SARVAM_API_KEY is not set — Generate and Clone will fail. "
        "Add SARVAM_API_KEY to back_end/.env and restart the API."
    )


def _raise_if_sarvam_auth_error(exc: Exception) -> None:
    """Map Sarvam 403 invalid_api_key to a clear HTTP error (not opaque 500)."""
    msg = str(exc).lower()
    if "invalid_api_key" in msg or "invalid or missing authentication" in msg:
        raise HTTPException(
            status_code=503,
            detail=(
                "Sarvam API key is missing or invalid. Set SARVAM_API_KEY in back_end/.env "
                "(from https://dashboard.sarvam.ai), then restart the API: "
                "docker compose up -d --build api"
            ),
        ) from exc

# ----------------------------
# Language & Voice Mapping
# ----------------------------
LANGUAGE_MAP = {
    "Hindi": "hi-IN",
    "Telugu": "te-IN",
    "English": "en-IN"
}

VOICE_MAP = {
    "Male": {"A": "ratan", "B": "amit", "C": "shubh"},
    "Female": {"D": "simran", "E": "shruti", "F": "kavya", "G": "ishita"}
}

SUPPORTED_AUDIO_FORMATS = {"wav", "mp3"}
AUDIO_MEDIA_TYPES = {"wav": "audio/wav", "mp3": "audio/mpeg"}


def normalize_audio_format(fmt: str) -> str:
    normalized = (fmt or "wav").lower().strip().lstrip(".")
    if normalized not in SUPPORTED_AUDIO_FORMATS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported audio format '{fmt}'. Use wav or mp3.",
        )
    return normalized


def audio_response(content: bytes, audio_format: str, filename: str):
    from fastapi.responses import Response

    fmt = normalize_audio_format(audio_format)
    return Response(
        content=content,
        media_type=AUDIO_MEDIA_TYPES[fmt],
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

# =========================================================
# TEXT NORMALIZATION LAYER
# =========================================================
def spell_out(text: str) -> str:
    return " ".join(list(text))

def normalize_urls(text: str) -> str:
    pattern = r"\b(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}\b"
    def convert(match):
        url = match.group()
        parts = url.split(".")
        parts = [spell_out(p) for p in parts]
        return " dot ".join(parts)
    return re.sub(pattern, convert, text)

def normalize_emails(text: str) -> str:
    pattern = r"\b[\w\.-]+@[\w\.-]+\.\w+\b"
    def convert(match):
        email = match.group()
        name, domain = email.split("@")
        domain_parts = domain.split(".")
        return (
            spell_out(name)
            + " at "
            + " dot ".join([spell_out(p) for p in domain_parts])
        )
    return re.sub(pattern, convert, text)

def normalize_phone_numbers(text: str) -> str:
    pattern = r"\b\d{10}\b"
    def convert(match):
        return " ".join(list(match.group()))
    return re.sub(pattern, convert, text)

def normalize_text(text: str) -> str:
    text = normalize_emails(text)
    text = normalize_urls(text)
    text = normalize_phone_numbers(text)
    return text

# ----------------------------
# Text Splitter
# ----------------------------
def split_text(text: str, max_len: int = 180) -> List[str]:
    """Split script into Sarvam-sized chunks; never emit empty segments."""
    if not text or not text.strip():
        return []

    # Sentence boundaries: Latin punctuation, newlines, Hindi danda (।)
    sentences = re.split(r"(?<=[।.!?])\s*|\n+", text)
    chunks: List[str] = []
    current = ""

    def flush_current() -> None:
        nonlocal current
        part = current.strip()
        if part:
            chunks.append(part)
        current = ""

    def append_long_segment(segment: str) -> None:
        nonlocal current
        segment = segment.strip()
        if not segment:
            return
        if len(segment) <= max_len:
            if len(current) + len(segment) + 2 <= max_len:
                current = f"{current}{segment}. " if current else f"{segment}. "
            else:
                flush_current()
                current = f"{segment}. "
            return
        flush_current()
        for i in range(0, len(segment), max_len):
            piece = segment[i : i + max_len].strip()
            if piece:
                chunks.append(piece)

    for raw in sentences:
        append_long_segment(raw)

    flush_current()
    return [c for c in chunks if c.strip()]

# ----------------------------
# TTS Processor (Original Bulbul v3)
# ----------------------------
def process_text_to_speech(
    text: str,
    language: str,
    speaker: str,
    audio_format: str,
    output_dir: str
) -> str:
    logger.info("Normalizing text...")
    text = normalize_text(text)
    logger.info("Splitting text...")
    chunks = split_text(text)
    if not chunks:
        raise HTTPException(
            status_code=400,
            detail="No speakable text found. Enter script content or upload a non-empty .txt file.",
        )
    chunk_files = []
    for idx, chunk in enumerate(chunks, 1):
        if not chunk.strip():
            continue
        logger.info(f"Generating chunk {idx}/{len(chunks)}")
        res = client.text_to_speech.convert(
            text=chunk,
            target_language_code=language,
            speaker=speaker,
            output_audio_codec=audio_format,
            speech_sample_rate=22050,
            enable_preprocessing=True,
            model="bulbul:v3"
        )
        audio_bytes = base64.b64decode(res.audios[0])
        chunk_path = os.path.join(output_dir, f"chunk_{idx}.{audio_format}")
        with open(chunk_path, "wb") as f:
            f.write(audio_bytes)
        chunk_files.append(chunk_path)

    if not chunk_files:
        raise HTTPException(
            status_code=400,
            detail="No audio could be generated from the script. Check your text and try again.",
        )

    logger.info("Combining audio chunks...")
    combined = AudioSegment.empty()
    for f in chunk_files:
        combined += AudioSegment.from_file(f, format=audio_format)
        os.remove(f)

    final_path = os.path.join(output_dir, f"final.{audio_format}")
    combined.export(final_path, format=audio_format)
    return final_path

# ----------------------------
# Helper: Extract clean reference for cloning
# ----------------------------
def extract_ref_audio(original_path: str, ref_duration_ms: int = 8000) -> str:
    audio = AudioSegment.from_file(original_path)
    if len(audio) > ref_duration_ms + 2000:
        ref = audio[1000 : 1000 + ref_duration_ms]
    else:
        ref = audio[:ref_duration_ms]
    ref_path = original_path.replace(".wav", "_ref.wav")
    ref.export(ref_path, format="wav")
    return ref_path


def decode_text_file(raw: bytes) -> str:
    """Decode uploaded script bytes (UTF-8 / UTF-16 BOM / common Windows encodings)."""
    if not raw:
        return ""
    if len(raw) >= 2 and raw[:2] == b"\xff\xfe":
        return raw.decode("utf-16-le")
    if len(raw) >= 2 and raw[:2] == b"\xfe\xff":
        return raw.decode("utf-16-be")
    if len(raw) >= 3 and raw[:3] == b"\xef\xbb\xbf":
        return raw.decode("utf-8-sig")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return raw.decode("cp1252")
        except UnicodeDecodeError:
            return raw.decode("latin-1")


# ============================ GENERATE TTS ENDPOINT ============================
@router.post("/generate-tts")
async def generate_tts(
    request: Request,
    background_tasks: BackgroundTasks,
    api_key: str = Security(api_key_header),
    language: str = Form("English"),
    gender: str = Form("Female"),
    speaker: str = Form("D"),
    audio_format: str = Form("wav"),
    file: UploadFile = File(...)
):
    verify_api_key(request, api_key)
    start_time = time.time()
    client_ip = get_client_ip(request)
    uid = str(uuid.uuid4())[:8]
    logger.info(
        "[GENERATE START] from=%s | uid=%s | language=%s | gender=%s | speaker=%s | format=%s",
        client_ip, uid, language, gender, speaker, audio_format,
    )

    base_dir = os.path.join(str(BACKEND_ROOT), "temp_tts", uid)
    os.makedirs(base_dir, exist_ok=True)

    try:
        if not file:
            raise HTTPException(status_code=400, detail="Upload file required")
        content = decode_text_file(await file.read())
        if not content.strip():
            raise HTTPException(status_code=400, detail="Empty file")

        lang_code = LANGUAGE_MAP.get(language.title(), "en-IN")
        if gender.title() not in VOICE_MAP or speaker.upper() not in VOICE_MAP[gender.title()]:
            raise HTTPException(status_code=400, detail="Invalid speaker")
        actual_speaker = VOICE_MAP[gender.title()][speaker.upper()]
        fmt = normalize_audio_format(audio_format)

        final_audio = process_text_to_speech(
            text=content,
            language=lang_code,
            speaker=actual_speaker,
            audio_format=fmt,
            output_dir=base_dir
        )

        with open(final_audio, "rb") as f:
            content = f.read()
        shutil.rmtree(base_dir, ignore_errors=True)

        processing_time = round(time.time() - start_time, 2)
        logger.info(
            "[GENERATE END] uid=%s | language=%s | speaker=%s | format=%s | time=%.2fs",
            uid, language, actual_speaker, fmt, processing_time,
        )
        return audio_response(content, fmt, os.path.basename(final_audio))

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"ERROR: {e}")
        try:
            _raise_if_sarvam_auth_error(e)
        except HTTPException:
            raise
        msg = str(e)
        if (
            "insufficient_quota_error" in msg
            or "No credits available" in msg
            or "status_code: 429" in msg
        ):
            raise HTTPException(
                status_code=429,
                detail=(
                    "Sarvam TTS quota exhausted. Add credits or switch API key in the "
                    "Sarvam dashboard — see https://dashboard.sarvam.ai (or your plan page)."
                ),
            )
        if "text' cannot be empty" in msg or "cannot be empty" in msg.lower():
            raise HTTPException(
                status_code=400,
                detail="Script text is empty or could not be split for TTS. Add text in the script box or upload a .txt file.",
            )
        if "status_code: 400" in msg:
            raise HTTPException(
                status_code=400,
                detail="Sarvam rejected the request. Check that your script has readable text and try again.",
            )
        raise HTTPException(status_code=500, detail=msg)

# ============================ CONVERT AUDIO FORMAT ============================
@router.post("/convert-audio")
async def convert_audio(
    request: Request,
    api_key: str = Security(api_key_header),
    file: UploadFile = File(...),
    audio_format: str = Form("mp3"),
    source_format: str = Form("wav"),
):
    """Convert uploaded audio to wav or mp3 (requires ffmpeg for mp3 export)."""
    verify_api_key(request, api_key)
    target = normalize_audio_format(audio_format)
    source = normalize_audio_format(source_format)

    try:
        raw = await file.read()
        if not raw:
            raise HTTPException(status_code=400, detail="Empty audio file")

        segment = AudioSegment.from_file(BytesIO(raw), format=source)
        out = BytesIO()
        segment.export(out, format=target)
        filename = f"converted.{target}"
        return audio_response(out.getvalue(), target, filename)
    except HTTPException:
        raise
    except FileNotFoundError:
        raise HTTPException(
            status_code=503,
            detail=(
                "MP3 conversion needs ffmpeg. Run: pip install imageio-ffmpeg "
                "then restart the backend."
            ),
        )
    except Exception as e:
        logger.error(f"Convert audio error: {e}")
        err = str(e)
        if "WinError 2" in err or "ffmpeg" in err.lower() or "avconv" in err.lower():
            raise HTTPException(
                status_code=503,
                detail=(
                    "MP3 conversion needs ffmpeg. Run: pip install imageio-ffmpeg "
                    "then restart the backend."
                ),
            )
        raise HTTPException(status_code=500, detail=err)


# ============================ VALIDATOR CORRECTION ENDPOINT ============================
@router.post("/correct-tts")
async def correct_tts(
    request: Request,
    background_tasks: BackgroundTasks,
    api_key: str = Security(api_key_header),
    original_audio: UploadFile = File(...),
    correction_audio: UploadFile = File(...),
    mistake_start_sec: float = Form(...),
    mistake_end_sec: float = Form(...),
    language: str = Form("English"),
):
    verify_api_key(request, api_key)
    start_time = time.time()
    client_ip = get_client_ip(request)
    uid = str(uuid.uuid4())[:8]
    logger.info(
        "[CORRECT START] from=%s | uid=%s | language=%s | mistake=%.2fs-%.2fs",
        client_ip, uid, language, mistake_start_sec, mistake_end_sec,
    )

    base_dir = os.path.join(str(BACKEND_ROOT), "temp_tts", uid)
    os.makedirs(base_dir, exist_ok=True)

    try:
        # Save files
        original_path = os.path.join(base_dir, "original_bulbul.wav")
        correction_path = os.path.join(base_dir, "validator_correction.wav")

        with open(original_path, "wb") as f:
            f.write(await original_audio.read())
        with open(correction_path, "wb") as f:
            f.write(await correction_audio.read())

        # 1. Transcribe validator correction (Saaras v3)
        with open(correction_path, "rb") as f:
            asr_response = client.speech_to_text.transcribe(
                file=f,
                model="saaras:v3",
                mode="transcribe"
            )
        corrected_text = asr_response.transcript.strip()
        logger.info(f"Transcribed correction: '{corrected_text}'")

        if not corrected_text:
            raise HTTPException(status_code=400, detail="Could not transcribe correction audio")

        # 2. Extract reference from original
        ref_path = extract_ref_audio(original_path)

        # 3. Clone with OmniVoice (same Bulbul v3 voice)
        omni_model = get_omni_model()
        if omni_model is None:
            raise HTTPException(
                status_code=503,
                detail=_omnivoice_unavailable_detail(),
            )

        logger.info("Generating correction in Bulbul v3 voice (first run may download large HF models)...")
        gen_audio = omni_model.generate(text=corrected_text, ref_audio=ref_path)

        corrected_gen_path = os.path.join(base_dir, "corrected_cloned.wav")
        sf.write(corrected_gen_path, gen_audio[0], 24000)

        # 4. Splice with crossfade
        original_seg = AudioSegment.from_file(original_path)
        correction_seg = AudioSegment.from_file(corrected_gen_path).set_frame_rate(22050)

        start_ms = int(mistake_start_sec * 1000)
        end_ms = int(mistake_end_sec * 1000)

        before = original_seg[:start_ms]
        after = original_seg[end_ms:]

        cross_ms = 50
        if len(before) > cross_ms:
            before = before.fade_out(cross_ms)
        if len(correction_seg) > cross_ms:
            correction_seg = correction_seg.fade_in(cross_ms)

        final_seg = before + correction_seg + after

        final_path = os.path.join(base_dir, "final_corrected.wav")
        final_seg.export(final_path, format="wav")

        processing_time = round(time.time() - start_time, 2)
        logger.info(
            "[CORRECT END] uid=%s | language=%s | mistake=%.2fs-%.2fs | time=%.2fs",
            uid, language, mistake_start_sec, mistake_end_sec, processing_time,
        )

        with open(final_path, "rb") as f:
            content = f.read()
        shutil.rmtree(base_dir, ignore_errors=True)
        from fastapi.responses import Response
        return Response(content=content, media_type="audio/wav", headers={"Content-Disposition": "attachment; filename=corrected_tts.wav"})

    except HTTPException:
        raise
    except FileNotFoundError as e:
        logger.error(f"Validator error: {e}")
        raise HTTPException(
            status_code=503,
            detail=(
                "Audio processing needs ffmpeg/ffprobe. Run: pip install imageio-ffmpeg "
                "then restart the backend."
            ),
        )
    except Exception as e:
        logger.error(f"Validator error: {e}")
        try:
            _raise_if_sarvam_auth_error(e)
        except HTTPException:
            raise
        err = str(e)
        if "WinError 2" in err or "ffprobe" in err.lower() or "ffmpeg" in err.lower():
            raise HTTPException(
                status_code=503,
                detail=(
                    "Audio processing needs ffmpeg/ffprobe. Run: pip install imageio-ffmpeg "
                    "then restart the backend."
                ),
            )
        raise HTTPException(status_code=500, detail=err)

# ----------------------------
# Health Check
# ----------------------------
@router.get("/")
def tts_health():
    return {"status": "ok"}
