"""
Unified ASR transcription endpoint.

POST /asr/transcribe
  - Routes English → Distil-Whisper, Hindi/Telugu → Sarvam saaras:v3
  - Simultaneously fires IndicConformer ground-truth in a background thread
    (120-second timeout, best-effort — never blocks the response)
  - Returns word-level mismatch highlights for the UI

POST /asr/word-edit
  - Logs an inline word correction made by the validator

POST /asr/save-transcript
  - Logs the final save event for a validated transcript
"""
import os
import time
import uuid
import shutil
import unicodedata
import logging
import re
import concurrent.futures
from typing import List

from fastapi import APIRouter, File, Form, HTTPException, Request, Security, UploadFile
from fastapi.responses import JSONResponse

from app.deps import api_key_header, get_client_ip, verify_api_key
from app.utils.user_messages import sanitize_user_message

# Reuse existing engine utilities — no duplication
from eng_asr_api import (
    _normalize_to_wav as _eng_normalize_to_wav,
    split_audio as _eng_split_audio,
    transcribe_chunk as _whisper_transcribe_chunk,
)
from hin_asr_api import (
    _sarvam_client as _hin_sarvam_client,
    merge_json_transcriptions as _hin_merge_json,
    split_audio as _hin_split_audio,
)
from tel_asr_api import (
    _sarvam_client as _tel_sarvam_client,
    merge_json_transcriptions as _tel_merge_json,
    split_audio as _tel_split_audio,
)
from indic_conformer_asr_api import (
    _transcribe_chunk_ground_truth,
    _ensure_indic_conformer_model,
)

logger = logging.getLogger("ASR.Transcribe")

router = APIRouter(prefix="/asr", tags=["ASR Unified"])

SUPPORTED_FORMATS = ["mp3", "wav", "mp4", "m4a", "flac", "ogg", "webm"]

# ── Transcript log files (append-only, one entry per transcription) ──────────
from app.config import BACKEND_ROOT as _BACKEND_ROOT

SARVAM_TRANSCRIPT_LOG = str(_BACKEND_ROOT / "logs" / "sarvam_transcripts.txt")
IC_TRANSCRIPT_LOG     = str(_BACKEND_ROOT / "logs" / "indic_conformer_transcripts.txt")

def _append_transcript_log(filepath: str, validator: str, filename: str,
                            language: str, transcript: str) -> None:
    """Append one transcript entry to the given text file (iterative/cumulative)."""
    import datetime
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    separator = "=" * 80
    entry = (
        f"\n{separator}\n"
        f"Timestamp : {ts}\n"
        f"Validator : {validator or 'anonymous'}\n"
        f"File      : {filename}\n"
        f"Language  : {language}\n"
        f"{separator}\n"
        f"{transcript}\n"
    )
    try:
        with open(filepath, "a", encoding="utf-8") as f:
            f.write(entry)
    except Exception as exc:
        logger.warning("Could not write transcript log %s: %s", filepath, exc)

SUPPORTED_FORMATS = ["mp3", "wav", "mp4", "m4a", "flac", "ogg", "webm"]

LANGUAGE_CODE_MAP = {
    "English": "en",
    "Hindi": "hi",
    "Telugu": "te",
}

SARVAM_LANG_CODE = {
    "Hindi": "hi-IN",
    "Telugu": "te-IN",
}

CHUNK_MS_ENGLISH = 30_000
CHUNK_MS_SARVAM = 300_000        # 5 min for <1hr audio
CHUNK_MS_SARVAM_LONG = 900_000   # 15 min for >=1hr audio
IC_TIMEOUT_SECS = 600


# ─────────────────────────────────────────────────────────────────────────────
# Word Comparison
# ─────────────────────────────────────────────────────────────────────────────

def _normalize_token(token: str) -> str:
    """Lowercase, strip punctuation (keep Telugu/Hindi chars), NFC normalize."""
    token = unicodedata.normalize("NFC", token.lower())
    token = re.sub(r"[^\w\u0900-\u097F\u0C00-\u0C7F]", "", token, flags=re.UNICODE)
    return token


def compare_words(hypothesis: str, reference: str) -> List[dict]:
    """
    Align hypothesis (visible transcript) against reference (ground truth).
    Returns list of {word, index, mismatch: bool} for each word in hypothesis.
    Uses rapidfuzz token-level alignment; falls back to difflib SequenceMatcher.
    """
    hyp_words = [w for w in hypothesis.split() if w]
    if not hyp_words:
        return []
    if not reference.strip():
        return [{"word": w, "index": i, "mismatch": False} for i, w in enumerate(hyp_words)]

    ref_words = [w for w in reference.split() if w]
    hyp_norm = [_normalize_token(w) for w in hyp_words]
    ref_norm = [_normalize_token(w) for w in ref_words]

    try:
        mismatches = _compare_with_rapidfuzz(hyp_norm, ref_norm)
    except ImportError:
        mismatches = _compare_with_difflib(hyp_norm, ref_norm)

    return [
        {"word": hyp_words[i], "index": i, "mismatch": mismatches[i]}
        for i in range(len(hyp_words))
    ]


def _compare_with_rapidfuzz(hyp_norm: List[str], ref_norm: List[str]) -> List[bool]:
    from rapidfuzz import fuzz

    if not ref_norm:
        return [True] * len(hyp_norm)

    mismatches = [True] * len(hyp_norm)
    ref_pos = 0
    for i, h in enumerate(hyp_norm):
        if ref_pos >= len(ref_norm):
            break
        best_ratio = 0.0
        best_j = ref_pos
        for j in range(ref_pos, min(ref_pos + 5, len(ref_norm))):
            ratio = fuzz.ratio(h, ref_norm[j]) / 100.0
            if ratio > best_ratio:
                best_ratio = ratio
                best_j = j
        if best_ratio >= 0.85:
            mismatches[i] = False
            ref_pos = best_j + 1

    return mismatches


def _compare_with_difflib(hyp_norm: List[str], ref_norm: List[str]) -> List[bool]:
    from difflib import SequenceMatcher

    mismatches = [True] * len(hyp_norm)
    if not ref_norm:
        return mismatches

    matcher = SequenceMatcher(None, hyp_norm, ref_norm, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for i in range(i1, i2):
                mismatches[i] = False
        elif tag == "replace":
            from difflib import SequenceMatcher as SM
            for offset in range(min(i2 - i1, j2 - j1)):
                ratio = SM(None, hyp_norm[i1 + offset], ref_norm[j1 + offset]).ratio()
                if ratio >= 0.85:
                    mismatches[i1 + offset] = False
    return mismatches


# ─────────────────────────────────────────────────────────────────────────────
# Production ASR engines (reuse existing modules)
# ─────────────────────────────────────────────────────────────────────────────

def _run_english_asr(input_path: str, ext: str, base_dir: str) -> str:
    """Run Distil-Whisper on the audio file, returns plain transcript text."""
    wav_path = os.path.join(base_dir, "eng_input.wav")
    _eng_normalize_to_wav(input_path, ext, wav_path)
    chunk_dir = os.path.join(base_dir, "eng_chunks")
    chunk_paths = _eng_split_audio(wav_path, CHUNK_MS_ENGLISH, chunk_dir)

    texts = []
    for cp in chunk_paths:
        try:
            texts.append(_whisper_transcribe_chunk(cp).strip())
        except Exception as exc:
            logger.warning("[ASR] Whisper chunk failed: %s", exc)

    return "\n\n".join(t for t in texts if t).strip()


def _run_sarvam_asr(input_path: str, language: str, base_dir: str) -> str:
    """Run Sarvam saaras:v3 for Hindi or Telugu, returns plain transcript text."""
    from pydub import AudioSegment

    chunk_dir = os.path.join(base_dir, "sarvam_chunks")
    output_dir = os.path.join(base_dir, "sarvam_output")
    os.makedirs(output_dir, exist_ok=True)

    audio = AudioSegment.from_file(input_path)
    duration_min = len(audio) / (1000 * 60)
    chunk_ms = CHUNK_MS_SARVAM if duration_min < 60 else CHUNK_MS_SARVAM_LONG

    if language == "Hindi":
        chunk_paths = _hin_split_audio(input_path, chunk_ms, chunk_dir)
        client = _hin_sarvam_client()
        lang_code = SARVAM_LANG_CODE["Hindi"]
        merge_fn = _hin_merge_json
    else:
        chunk_paths = _tel_split_audio(input_path, chunk_ms, chunk_dir)
        client = _tel_sarvam_client()
        lang_code = SARVAM_LANG_CODE["Telugu"]
        merge_fn = _tel_merge_json

    job = client.speech_to_text_job.create_job(
        model="saaras:v3",
        mode="transcribe",
        language_code=lang_code,
        with_timestamps=True,
        with_diarization=True,
    )
    job.upload_files(file_paths=chunk_paths)
    job.start()
    job.wait_until_complete()

    if job.is_failed():
        raise RuntimeError("Sarvam STT job failed")

    job.download_outputs(output_dir=output_dir)
    final_text_path = merge_fn(output_dir)
    if not final_text_path:
        return ""
    with open(final_text_path, "r", encoding="utf-8") as f:
        return f.read().strip()


def _run_indic_conformer(input_path: str, ext: str, language: str, base_dir: str) -> str:
    """Run IndicConformer ground-truth, returns plain transcript."""
    lang_code = LANGUAGE_CODE_MAP.get(language, "te")
    wav_path = os.path.join(base_dir, "ic_input.wav")
    _eng_normalize_to_wav(input_path, ext, wav_path)
    chunk_dir = os.path.join(base_dir, "ic_chunks")
    chunk_paths = _eng_split_audio(wav_path, CHUNK_MS_ENGLISH, chunk_dir)

    _ensure_indic_conformer_model()
    texts = []
    for cp in chunk_paths:
        try:
            texts.append(_transcribe_chunk_ground_truth(cp, lang_code).strip())
        except Exception as exc:
            logger.warning("[GROUND TRUTH] IC chunk failed (lang=%s): %s", lang_code, exc)

    return " ".join(t for t in texts if t).strip()


def _extract_plain_text(transcript: str) -> str:
    """Strip [SPEAKER_X] (start – end): diarization labels, return plain text."""
    lines = transcript.split("\n")
    plain_parts = []
    speaker_re = re.compile(r"^\[SPEAKER_[^\]]+\]\s*\([^)]+\):\s*", re.IGNORECASE)
    for line in lines:
        line = line.strip()
        if not line:
            continue
        cleaned = speaker_re.sub("", line).strip()
        if cleaned:
            plain_parts.append(cleaned)
    return " ".join(plain_parts) if plain_parts else transcript.strip()


# ─────────────────────────────────────────────────────────────────────────────
# Routes
# ─────────────────────────────────────────────────────────────────────────────

@router.post("/transcribe")
async def unified_transcribe(
    request: Request,
    api_key: str = Security(api_key_header),
    file: UploadFile = File(...),
    language: str = Form(...),
    validator_name: str = Form(""),
):
    """
    Unified transcription endpoint.
    - English → Distil-Whisper
    - Hindi/Telugu → Sarvam saaras:v3
    - IndicConformer runs in background thread (best-effort, 120s timeout)
    Returns word-level mismatch highlights. No model names exposed.
    """
    verify_api_key(request, api_key)

    language = (language or "").strip().title()
    if language not in LANGUAGE_CODE_MAP:
        raise HTTPException(status_code=400, detail="language must be English, Hindi, or Telugu")

    validator = (validator_name or "").strip()
    filename = file.filename or "upload.wav"
    file_bytes = await file.read()
    file_size = len(file_bytes)

    start_time = time.time()

    logger.info(
        "[TRANSCRIBE START] validator=%s | file=%s | language=%s | size=%dB",
        validator or "anonymous",
        filename,
        language,
        file_size,
    )

    req_id = uuid.uuid4().hex
    base_dir = f"./temp_unified_{req_id}"
    input_dir = os.path.join(base_dir, "input")
    os.makedirs(input_dir, exist_ok=True)

    try:
        ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "wav"
        if ext not in SUPPORTED_FORMATS:
            raise HTTPException(
                status_code=400,
                detail=f"Supported formats: {', '.join(SUPPORTED_FORMATS)}",
            )

        input_path = os.path.join(input_dir, f"input.{ext}")
        with open(input_path, "wb") as f:
            f.write(file_bytes)

        # ── 1. Production ASR (synchronous) ──────────────────────────────────
        asr_start = time.time()
        if language == "English":
            raw_transcript = _run_english_asr(input_path, ext, base_dir)
            model_label = "Whisper"
        else:
            raw_transcript = _run_sarvam_asr(input_path, language, base_dir)
            model_label = "Sarvam"
        asr_elapsed = time.time() - asr_start

        plain_transcript = _extract_plain_text(raw_transcript)
        word_count_asr = len(plain_transcript.split())

        logger.info(
            "[ASR OUTPUT] validator=%s | file=%s | language=%s | model=%s | words=%d | time=%.1fs",
            validator or "anonymous",
            filename,
            language,
            model_label,
            word_count_asr,
            asr_elapsed,
        )

        # Append Sarvam/Whisper transcript to cumulative text file
        _append_transcript_log(
            SARVAM_TRANSCRIPT_LOG, validator, filename, language, plain_transcript
        )

        # ── 2. IndicConformer ground truth (background thread, 120s timeout) ─
        #
        # IMPORTANT: the IC task gets its OWN isolated temp directory that is
        # separate from base_dir.  This prevents the race condition where the
        # main finally-block calls shutil.rmtree(base_dir) after a timeout,
        # but the background thread is still running and tries to read chunk
        # files that were just deleted (causing "[Errno 2] No such file").
        # The IC temp dir is cleaned up by a daemon thread after the task
        # actually finishes, however long that takes.
        gt_text = ""
        gt_status = "not_started"
        gt_start = time.time()

        ic_dir = f"./temp_ic_{req_id}"
        os.makedirs(ic_dir, exist_ok=True)

        def _gt_task():
            return _run_indic_conformer(input_path, ext, language, ic_dir)

        def _cleanup_ic_dir():
            """Deferred cleanup: runs in background after thread finishes."""
            shutil.rmtree(ic_dir, ignore_errors=True)

        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        future = executor.submit(_gt_task)
        try:
            gt_text = future.result(timeout=IC_TIMEOUT_SECS)
            gt_status = "ok"
        except concurrent.futures.TimeoutError:
            # future.cancel() only prevents tasks not yet started — the running
            # thread cannot be stopped, so we let it finish on its own and
            # clean up ic_dir once it does.
            future.cancel()
            gt_status = "timeout"
            logger.warning(
                "[GROUND TRUTH] validator=%s | file=%s | language=%s | status=timeout",
                validator or "anonymous",
                filename,
                language,
            )
        except Exception as exc:
            gt_status = "failed"
            logger.warning(
                "[GROUND TRUTH] validator=%s | file=%s | language=%s | status=failed | error=%s",
                validator or "anonymous",
                filename,
                language,
                exc,
            )
        finally:
            # Schedule ic_dir cleanup to run after the thread actually ends.
            # Using a daemon thread so it never blocks server shutdown.
            import threading as _threading
            def _deferred():
                executor.shutdown(wait=True)
                _cleanup_ic_dir()
            _threading.Thread(target=_deferred, daemon=True).start()

        gt_elapsed = time.time() - gt_start
        gt_word_count = len(gt_text.split()) if gt_text else 0

        logger.info(
            "[GROUND TRUTH] validator=%s | file=%s | language=%s | status=%s | words=%d | time=%.1fs",
            validator or "anonymous",
            filename,
            language,
            gt_status,
            gt_word_count,
            gt_elapsed,
        )

        # Append IndicConformer transcript to cumulative text file (only if successful)
        if gt_text and gt_status == "ok":
            _append_transcript_log(
                IC_TRANSCRIPT_LOG, validator, filename, language, gt_text
            )

        # ── 3. Word comparison ────────────────────────────────────────────────
        ground_truth_available = bool(gt_text and gt_status == "ok")

        if ground_truth_available:
            words = compare_words(plain_transcript, gt_text)
        else:
            words = [
                {"word": w, "index": i, "mismatch": False}
                for i, w in enumerate(plain_transcript.split())
                if w
            ]

        total_words = len(words)
        mismatch_count = sum(1 for w in words if w["mismatch"])
        accuracy = round((total_words - mismatch_count) / total_words, 4) if total_words else 1.0

        logger.info(
            "[COMPARISON] validator=%s | file=%s | language=%s | total_words=%d | mismatches=%d | accuracy=%.1f%%",
            validator or "anonymous",
            filename,
            language,
            total_words,
            mismatch_count,
            accuracy * 100,
        )

        processing_time = round((time.time() - start_time) / 60, 4)

        logger.info(
            "[TRANSCRIBE END] validator=%s | file=%s | language=%s | total_time=%.1fs",
            validator or "anonymous",
            filename,
            language,
            time.time() - start_time,
        )

        return JSONResponse({
            "transcript": plain_transcript,
            "words": words,
            "mismatch_count": mismatch_count,
            "total_words": total_words,
            "accuracy": accuracy,
            "language": language,
            "processing_time_mins": processing_time,
            "ground_truth_available": ground_truth_available,
            # ground_truth is returned so the frontend can store it internally
            # for the session. It is NEVER displayed in the UI.
            "ground_truth": gt_text if ground_truth_available else "",
        })

    except HTTPException:
        raise
    except Exception as exc:
        logger.exception(
            "[TRANSCRIBE ERROR] validator=%s | file=%s | error=%s",
            validator or "anonymous",
            filename,
            exc,
        )
        return JSONResponse(
            {"detail": sanitize_user_message(f"Transcription failed: {exc}")},
            status_code=500,
        )
    finally:
        shutil.rmtree(base_dir, ignore_errors=True)


@router.post("/word-edit")
async def log_word_edit(
    request: Request,
    api_key: str = Security(api_key_header),
):
    """Log an inline word correction made by the validator."""
    verify_api_key(request, api_key)

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    word_index = int(body.get("word_index", -1))
    original_word = str(body.get("original_word", ""))
    corrected_word = str(body.get("corrected_word", ""))
    validator_name = str(body.get("validator_name", ""))
    file_name = str(body.get("file_name", ""))
    language = str(body.get("language", ""))

    logger.info(
        '[WORD EDIT] validator=%s | file=%s | language=%s | position=%d | original="%s" | corrected="%s"',
        validator_name or "anonymous",
        file_name,
        language,
        word_index,
        original_word,
        corrected_word,
    )

    return JSONResponse({"status": "ok", "word_index": word_index})


@router.post("/save-transcript")
async def log_save_transcript(
    request: Request,
    api_key: str = Security(api_key_header),
):
    """Log the final save event for a validated transcript."""
    verify_api_key(request, api_key)

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    validator_name = str(body.get("validator_name", ""))
    file_name = str(body.get("file_name", ""))
    language = str(body.get("language", ""))
    edit_count = int(body.get("edit_count", 0))
    mismatch_count = int(body.get("mismatch_count", 0))
    accuracy = float(body.get("accuracy", 1.0))

    logger.info(
        "[SAVE] validator=%s | file=%s | language=%s | edits=%d | mismatches=%d | accuracy=%.1f%%",
        validator_name or "anonymous",
        file_name,
        language,
        edit_count,
        mismatch_count,
        accuracy * 100,
    )

    return JSONResponse({"status": "ok"})


@router.post("/word-revoke")
async def log_word_revoke(
    request: Request,
    api_key: str = Security(api_key_header),
):
    """Log a revoke (undo) action made by the validator on a previous word edit."""
    verify_api_key(request, api_key)

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    word_index = int(body.get("word_index", -1))
    revoked_word = str(body.get("revoked_word", ""))
    restored_word = str(body.get("restored_word", ""))
    validator_name = str(body.get("validator_name", ""))
    file_name = str(body.get("file_name", ""))
    language = str(body.get("language", ""))

    if word_index == -1:
        # Edit-mode bulk revoke
        logger.info(
            "[REVOKE] validator=%s | file=%s | language=%s | mode=edit-mode | revoked_preview=\"%s\" | restored_preview=\"%s\"",
            validator_name or "anonymous",
            file_name,
            language,
            revoked_word[:60],
            restored_word[:60],
        )
    else:
        logger.info(
            '[REVOKE] validator=%s | file=%s | language=%s | position=%d | revoked="%s" | restored="%s"',
            validator_name or "anonymous",
            file_name,
            language,
            word_index,
            revoked_word,
            restored_word,
        )

    return JSONResponse({"status": "ok", "word_index": word_index})
