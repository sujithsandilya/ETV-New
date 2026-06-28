# ETV ASR Validator API — Complete Project Documentation

> Last reviewed: June 2026 | Python 3.11–3.12 | FastAPI + PostgreSQL

---

## Table of Contents

1. [Application Overview](#1-application-overview)
2. [Architecture Diagram](#2-architecture-diagram)
3. [Code Health Summary](#3-code-health-summary)
4. [File-by-File Reference](#4-file-by-file-reference)
   - [Entry Points](#entry-points)
   - [ASR Engine Files](#asr-engine-files)
   - [App Module](#app-module)
   - [API Routes](#api-routes)
   - [Auth Module](#auth-module)
   - [Database Models](#database-models)
   - [Utilities & Supporting Files](#utilities--supporting-files)
5. [API Endpoint Reference](#5-api-endpoint-reference)
6. [Data Flow Walkthrough](#6-data-flow-walkthrough)
7. [Environment Variables](#7-environment-variables)
8. [Known Issues & Risks](#8-known-issues--risks)
9. [Setup & Run Guide](#9-setup--run-guide)

---

## 1. Application Overview

This is the **ETV Validator API** — a production-grade backend service for an **Automatic Speech Recognition (ASR) validation studio**. It also includes a **Text-to-Speech (TTS)** generation and correction pipeline, user authentication, and history management.

### What It Does

| Capability | Details |
|---|---|
| **ASR — English** | Distil-Whisper (`distil-large-v3`) via HuggingFace Transformers |
| **ASR — Hindi** | Sarvam AI `saaras:v3` cloud batch API with diarization |
| **ASR — Telugu** | Sarvam AI `saaras:v3` cloud batch API with diarization |
| **Ground Truth ASR** | AI4Bharat `IndicConformer-600M-Multilingual` (RNNT decoding) |
| **Unified Transcribe** | Single endpoint — routes by language, fires IndicConformer in background |
| **Word Mismatch** | Aligns production transcript vs ground truth word-by-word |
| **TTS Generate** | Sarvam `bulbul:v3` TTS with multi-language and speaker support |
| **TTS Correct** | OmniVoice voice-clone to splice validator corrections into TTS output |
| **Auth** | JWT-based login, registration, OTP password reset via email |
| **History** | Per-user ASR & TTS history stored in PostgreSQL (audio + transcript) |
| **Streamlit UI** | Legacy `app.py` desktop tool for uploading and validating audio files |

---

## 2. Architecture Diagram

```
Client (Browser / Streamlit)
        │
        ▼
FastAPI App  (app/main.py  ←  main.py)
        │
        ├── /health                         → health.py
        ├── /api/auth/*                     → auth.py
        ├── /api/users/me                   → users.py
        │
        ├── /english/transcribe             → eng_asr_api.py   ← Distil-Whisper
        ├── /hindi/transcribe               → hin_asr_api.py   ← Sarvam saaras:v3
        ├── /telugu/transcribe              → tel_asr_api.py   ← Sarvam saaras:v3
        ├── /indicconformer/transcribe      → indic_conformer_asr_api.py ← AI4Bharat
        │
        ├── /asr/transcribe (unified)       → asr_transcribe.py
        ├── /asr/history                    → history.py
        ├── /asr/word-edit                  → asr_transcribe.py
        ├── /asr/save-transcript            → asr_transcribe.py
        │
        ├── /tts/generate-tts              → tts.py  ← Sarvam bulbul:v3
        ├── /tts/correct-tts               → tts.py  ← OmniVoice clone
        ├── /tts/convert-audio             → tts.py
        └── /tts/history                   → tts_history.py
                │
                ▼
        PostgreSQL  (ETV database)
        ├── users
        ├── asr_history
        ├── tts_history
        └── password_reset_otps
```

---

## 3. Code Health Summary

| Area | Status | Notes |
|---|---|---|
| **Overall structure** | ✅ Good | Clear separation between engines, routes, auth, models |
| **Lazy model loading** | ✅ Correct | All heavy models (Whisper, Sarvam, IndicConformer, OmniVoice) load on first use — API starts fast |
| **Thread safety** | ✅ Correct | `threading.Lock()` used on all lazy model globals |
| **Temp file cleanup** | ✅ Correct | All routes use `shutil.rmtree` in `finally` blocks |
| **API key security** | ✅ Correct | `app/deps.py` verify_api_key used consistently |
| **Error propagation** | ✅ Good | `sanitize_user_message` prevents model names leaking to UI |
| **torchaudio.load patch** | ✅ Intentional | Patches torchaudio to use soundfile — avoids torchcodec dependency in newer torchaudio versions |
| **hin_asr_api.py large commented sections** | ⚠️ Noisy | Contains 3 old commented-out versions — safe to delete old code once stable |
| **tel_asr_api.py large commented sections** | ⚠️ Noisy | Same pattern as hin_asr_api.py |
| **eng_asr_api.py large commented section** | ⚠️ Noisy | Bottom of file has an entire diarization version commented out |
| **app.py (Streamlit) — request=None** | ✅ Fixed | `asr_wrapper.py` passes `request=None` to English API, and `_client_ip()` handles that |
| **asr_wrapper.py — ThreadPoolExecutor** | ⚠️ Risk | `run_async()` uses a thread executor to call `asyncio.run` — can cause issues in some async environments; works in Streamlit's sync context |
| **Database URL missing** | ⚠️ Graceful | App starts without DB; auth/history return 503 until `DATABASE_URL` is set |
| **requirements.txt — rapidfuzz duplicate** | 🐛 Minor bug | `rapidfuzz>=3.0.0` appears twice — harmless but should be cleaned up |
| **JWT secret default** | ⚠️ Security | `.env.example` ships a real-looking JWT secret — must be replaced in production |
| **SMTP fallback** | ✅ Good | Falls back to logging OTP in terminal if SMTP not configured |

---

---

## 4. File-by-File Reference

---

### Entry Points

---

#### `main.py`
**Role:** Uvicorn application entrypoint.

```
back_end/main.py
```

**What it does:**
- Imports the FastAPI `app` object from `app/main.py`
- When run directly (`python main.py`), starts Uvicorn on `127.0.0.1:8000`
- In Docker / production, Gunicorn calls `main:app` directly

**Importance:** Critical. This is the file you point Uvicorn/Gunicorn at.

**Command:**
```bash
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

---

#### `app.py`
**Role:** Legacy Streamlit desktop UI for the ASR validator tool.

```
back_end/app.py
```

**What it does:**
- Provides a browser-based desktop interface (via Streamlit) for validators
- Upload multiple audio files (MP3, WAV, M4A, MP4, OGG, FLAC)
- Select a language (English / Hindi / Telugu) and click Transcribe
- View and manually edit the transcript in a text area
- Save edits — builds a full edit history with before/after diffs
- Revoke last edit, download transcript as `.txt`
- Displays edit history with word-add/remove counts and inline HTML diff

**How it calls ASR:** Via `asr_wrapper.py` — not through HTTP, directly calling the Python functions.

**Importance:** Secondary (standalone tool). The main production API is `app/main.py`. This is used by validators who prefer a desktop-style workflow.

**Run command:**
```bash
streamlit run app.py
```

---

---

### ASR Engine Files

---

#### `eng_asr_api.py`
**Role:** English ASR engine — Distil-Whisper (`distil-large-v3`).

**What it does:**
- Registers FastAPI router at prefix `/english`
- **Lazy loads** the Whisper model + processor on first request — API startup remains instant
- Accepts audio upload (MP3, WAV, MP4, M4A, FLAC, OGG, WEBM)
- Converts all formats to 16-bit mono WAV using `_normalize_to_wav()`
- Splits audio into 30-second chunks (60-second chunks for files over 1 hour)
- Transcribes each chunk using the Whisper model with `librosa` for audio loading
- Merges chunk JSON outputs into a final transcript
- Cleans up all temp files on completion

**Key exported functions used by other modules:**
- `_normalize_to_wav()` — audio normalization (used by IndicConformer and unified endpoint)
- `split_audio()` — audio chunking (used everywhere)
- `transcribe_chunk()` — Whisper inference (used by IndicConformer comparison pass)
- `merge_json_transcriptions()` — JSON output merging

**Endpoints:** `GET /english/ready`, `POST /english/transcribe`

**Importance:** High. Its utility functions (`_normalize_to_wav`, `split_audio`, `transcribe_chunk`) are shared across 3 other modules, making this a foundational dependency.

**Note:** The bottom of this file contains a large commented-out diarization version (pyannote). It is inactive — the active version does not use diarization.

---

#### `hin_asr_api.py`
**Role:** Hindi ASR engine — Sarvam AI `saaras:v3` cloud batch API.

**What it does:**
- Registers FastAPI router at prefix `/hindi`
- Accepts audio upload, splits into 5-minute chunks (15-min chunks for long audio)
- Creates a Sarvam AI batch STT job with `language_code="hi-IN"`, `model="saaras:v3"`
- Enables `with_timestamps=True` and `with_diarization=True`
- Waits for job completion, downloads JSON outputs
- `merge_json_transcriptions()` prefers diarized output (`[SPEAKER_X] (start – end): text`) with fallback to plain transcript
- Sarvam client is **lazy-loaded** (first request only)
- API key auth via `x-api-key` header

**Key exported function:**
- `merge_json_transcriptions()` — used by `asr_transcribe.py` for the unified endpoint
- `_sarvam_client()` — used by `indic_conformer_asr_api.py` for comparison pass

**Endpoints:** `POST /hindi/transcribe`

**Importance:** High. Core Hindi transcription engine.

**Note:** This file contains two older commented-out versions (simple without diarization, and one with manual diarization merging). The active version at the bottom is the `saaras:v3` implementation.

---

#### `tel_asr_api.py`
**Role:** Telugu ASR engine — Sarvam AI `saaras:v3` cloud batch API.

**What it does:**
- Identical architecture to `hin_asr_api.py` but uses `language_code="te-IN"`
- Registers FastAPI router at prefix `/telugu`
- Same chunking, diarization, and merge logic as Hindi

**Key exported function:**
- `merge_json_transcriptions()` — used by `asr_transcribe.py`
- `_sarvam_client()` — used by `indic_conformer_asr_api.py`

**Endpoints:** `GET /telugu/health`, `POST /telugu/transcribe`

**Importance:** High. Core Telugu transcription engine.

**Note:** Contains 2 older commented-out versions at the top. Active code starts below the `#saaras v3 -tel_asr_api.py` comment.

---

#### `indic_conformer_asr_api.py`
**Role:** Ground-truth ASR engine — AI4Bharat IndicConformer-600M-Multilingual (RNNT).

**What it does:**
- Registers FastAPI router at prefix `/indicconformer`
- **This is the ground truth engine** — its output is compared against the production model
- Lazy-loads the 600M parameter model via HuggingFace `AutoModel.from_pretrained(..., trust_remote_code=True)`
- Downloads ~2.4GB on first use, then cached locally
- Uses `float16` on CUDA, `float32` on CPU
- Patches `torchaudio.load` to use `soundfile` (avoids torchcodec dependency)
- Supports English (unofficial), Hindi, Telugu
- Optionally runs a **comparison pass**: re-runs the production model (Whisper for English, Sarvam for Hindi/Telugu) on the same chunks so both outputs are returned side-by-side
- Audio normalization and chunking reused from `eng_asr_api.py`

**Endpoints:** `GET /indicconformer/ready`, `POST /indicconformer/transcribe`

**Key form fields:** `file`, `language` (English/Hindi/Telugu), `compare` (bool, default True)

**Response includes:**
- `ground_truth` — IndicConformer transcript
- `model_transcript` — production model output (Whisper / Sarvam)
- `ground_truth_model`, `model_name`, `unofficial_language`, `processing_time_mins`

**Importance:** Critical for the validation workflow. This is the source of truth that the UI uses for word-level mismatch highlighting.

---

#### `asr_wrapper.py`
**Role:** Synchronous Python bridge for the Streamlit app (`app.py`).

**What it does:**
- Provides `transcribe_english()`, `transcribe_hindi()`, `transcribe_telugu()` as simple sync functions
- Streamlit is synchronous; these functions wrap the async FastAPI route handlers
- `run_async()` handles calling async code from a sync context — uses `ThreadPoolExecutor` if an event loop is already running
- Creates mock `UploadFile` and `Request` objects to feed into the route handlers
- English: calls `english_transcription_api(request=None, ...)` — the route handles `None` request gracefully
- Hindi/Telugu: constructs a fake Starlette `Request` with the API key header

**Importance:** Medium. Only used by the Streamlit desktop app. The production web app uses HTTP endpoints directly.

---

---

### App Module

---

#### `app/main.py`
**Role:** FastAPI application factory and startup orchestrator.

**What it does:**
- Creates the FastAPI `app` instance with title "ETV Validator API"
- Sets up CORS for localhost dev servers (ports 3000, 5173, 5174)
- Registers "light" routers at import time: health, auth, users, ASR history
- Defers "heavy" routers to `_startup_init_db()` — this prevents models being imported at module load time (faster startup, avoids circular imports)
- `@app.on_event("startup")` calls `init_db()` then registers all ASR/TTS routers
- Root `GET /` returns a directory of all major endpoints

**Importance:** Critical. This is the application object. Nothing works without it.

---

#### `app/config.py`
**Role:** Shared path constants.

**What it does:**
- Defines `BACKEND_ROOT` as the resolved absolute path to the `back_end/` directory
- Used by all other modules to find `.env` files and construct absolute log/temp paths

**Importance:** Low complexity but widely imported. If you move the project, this resolves correctly automatically.

---

#### `app/db.py`
**Role:** SQLAlchemy engine, session factory, and database initialization.

**What it does:**
- Reads `DATABASE_URL` from `.env` via `BACKEND_ROOT`
- **Graceful degradation:** if no DB URL, the app still starts — routes that need DB return 503
- Creates the SQLAlchemy engine with `pool_pre_ping=True` and a 5-second connect timeout
- `init_db()` runs `Base.metadata.create_all()` to auto-create tables on startup
- Runs a migration: adds `user_id` column to `asr_history` and `tts_history` if missing
- `get_db()` is a FastAPI dependency that yields a session and ensures it's closed

**Importance:** High. All auth, user profile, and history features depend on this.

---

#### `app/deps.py`
**Role:** Shared FastAPI dependencies for API key authentication and IP extraction.

**What it does:**
- Defines `api_key_header` (reads `x-api-key` from request headers)
- `verify_api_key()` — compares against `API_AUTH_KEY` from `.env`; if env key is not set, all requests pass (dev mode)
- `get_client_ip()` — handles `X-Forwarded-For` proxy headers for correct client IP logging

**Importance:** High. Used by all ASR and TTS endpoints for auth.

---

#### `app/ffmpeg_setup.py`
**Role:** Cross-platform ffmpeg/ffprobe resolver for pydub.

**What it does:**
- Tries to find `ffmpeg` on system PATH
- Falls back to `imageio-ffmpeg` bundled binary (pip installable, no system ffmpeg needed)
- Creates a `ffprobe` alias if needed (points to same binary as ffmpeg)
- Adds the binary directory to `PATH`
- `configure_pydub_after_import()` sets `AudioSegment.converter` and overrides `pydub_utils.get_prober_name`
- `convert_file_to_wav()` calls ffmpeg directly via `subprocess.run` — avoids pydub's JSON probe step which fails on some Windows setups
- `ffmpeg_install_hint()` returns a user-friendly message shown in API errors

**Importance:** Critical on Windows. Without this, MP3/M4A/MP4 conversion fails silently.

---

---

### API Routes

---

#### `api/routes/health.py`
**Role:** Simple health check endpoint.

**What it does:**
- `GET /health` returns `{"status": "ok", "service": "asr-validator"}`
- Used by Docker `HEALTHCHECK` directive and monitoring tools

**Importance:** Low functionally, but critical for Docker container health and load balancers.

---

#### `api/routes/auth.py`
**Role:** Full user authentication — register, login, forgot password, OTP verify, reset password.

**What it does:**
- `POST /api/auth/register` — creates a new user with bcrypt-hashed password
- `POST /api/auth/token-login` — validates credentials, returns JWT bearer token + user profile
- `POST /api/auth/forgot-password` — generates a 6-digit OTP, stores hashed OTP, sends email or logs to terminal
- `POST /api/auth/verify-otp` — verifies OTP against hash, returns a short-lived reset token
- `POST /api/auth/reset-password` — verifies reset token, updates password hash, clears OTP row

All endpoints use Pydantic models for input validation. Email is always normalized to lowercase.

**Importance:** High. Required for all features that save history or user-specific data.

---

#### `api/routes/users.py`
**Role:** User profile endpoint.

**What it does:**
- `GET /api/users/me` — returns the authenticated user's profile (name, email, contact, DOB, location, gender)
- Uses `get_current_user` dependency which validates the JWT token

**Importance:** Medium. Used by the frontend to display the logged-in user's profile.

---

#### `api/routes/history.py`
**Role:** ASR transcript history — save, list, stream audio, delete.

**What it does:**
- `GET /asr/history` — returns all history entries for the current user (newest first)
- `POST /asr/history` — saves a completed transcript: uploads audio file (max 80MB), stores transcript text, file metadata, and raw audio bytes in PostgreSQL
- `GET /asr/history/{id}/audio` — streams the stored audio back (correct MIME type for in-browser playback)
- `DELETE /asr/history/{id}` — deletes one entry
- `DELETE /asr/history` — clears all entries for the user
- Sanitizes filenames (strips unsafe characters)
- All operations are user-scoped (other users cannot access your history)

**Importance:** High. Core feature for validators who need to review past work.

---

#### `api/routes/asr_transcribe.py`
**Role:** Unified ASR endpoint — the primary transcription route used by the web frontend.

**What it does:**
- `POST /asr/transcribe` — single endpoint that handles all 3 languages:
  - English → Distil-Whisper (synchronous)
  - Hindi/Telugu → Sarvam `saaras:v3` (synchronous)
  - IndicConformer → runs in a `ThreadPoolExecutor` background thread with a **120-second timeout** (best-effort, never blocks the response)
- Strips diarization labels from the Sarvam output before returning plain text to the UI
- Compares production transcript vs IndicConformer word-by-word using `compare_words()`
- Word comparison uses `rapidfuzz` if available, falls back to `difflib.SequenceMatcher`
- Words with similarity < 85% are flagged as `mismatch: true`
- Appends both transcripts (Sarvam/Whisper and IndicConformer) to cumulative text log files in `logs/`
- `POST /asr/word-edit` — logs each inline correction a validator makes (word index, before, after)
- `POST /asr/save-transcript` — logs the final save event with accuracy stats

**Response shape:**
```json
{
  "transcript": "...",
  "words": [{"word": "hello", "index": 0, "mismatch": false}, ...],
  "mismatch_count": 3,
  "total_words": 120,
  "accuracy": 0.975,
  "language": "English",
  "processing_time_mins": 0.42,
  "ground_truth_available": true,
  "ground_truth": "..."
}
```

**Importance:** Critical. This is the main endpoint the frontend calls for every transcription.

---

#### `api/routes/tts.py`
**Role:** Text-to-Speech generation and voice-clone correction.

**What it does:**
- `POST /tts/generate-tts` — converts uploaded `.txt` script to audio using Sarvam `bulbul:v3`
  - Normalizes text: expands URLs, emails, phone numbers to spoken form
  - Splits script into 180-char chunks for the Sarvam API limit
  - Stitches audio chunks into one final WAV/MP3
  - Supports English (`en-IN`), Hindi (`hi-IN`), Telugu (`te-IN`)
  - Male/Female speakers: ratan, amit, shubh / simran, shruti, kavya, ishita
- `POST /tts/correct-tts` — validator voice correction workflow:
  1. Transcribes the validator's recorded correction using Sarvam `saaras:v3`
  2. Loads OmniVoice (lazy, ~800MB download on first use)
  3. Extracts an 8-second reference clip from the original Bulbul audio
  4. Uses OmniVoice to synthesize the corrected text in the original voice
  5. Splices the generated correction into the original audio with 50ms crossfade
- `POST /tts/convert-audio` — converts between WAV and MP3
- Handles Sarvam quota errors (HTTP 429) and auth errors (403) with clear messages

**Importance:** High. This is the TTS pipeline core.

---

#### `api/routes/tts_history.py`
**Role:** TTS generation history — save, list, stream audio, delete.

**What it does:**
- Same pattern as `history.py` but for TTS sessions
- Stores: script text, language, gender, speaker, audio format, raw audio bytes
- Normalizes "empty script" to `"Audio-only recording"` label
- `GET /tts/history`, `POST /tts/history`, `GET /tts/history/{id}/audio`, `DELETE /tts/history/{id}`, `DELETE /tts/history`

**Importance:** Medium. Allows validators to retrieve and replay past TTS generations.

---

---

### Auth Module

---

#### `app/auth/deps.py`
**Role:** FastAPI dependency for extracting and validating the JWT bearer token.

**What it does:**
- `get_current_user()` dependency — reads `Authorization: Bearer <token>` header
- Decodes JWT, extracts `user_id` (UUID), looks up user in DB
- Returns the `User` ORM object — raises 401 if token invalid, expired, or user not found

**Importance:** High. All user-scoped routes (history, profile) depend on this.

---

#### `app/auth/jwt_utils.py`
**Role:** JWT token creation and verification.

**What it does:**
- `create_access_token(user_id, email)` — creates a signed HS256 JWT with 24-hour expiry (configurable via `AUTH_TOKEN_HOURS`)
- `decode_access_token(token)` — verifies signature and returns the payload
- Secret key from `AUTH_JWT_SECRET` env var; defaults to a dev placeholder

**Importance:** High. Must use a strong secret in production.

---

#### `app/auth/passwords.py`
**Role:** bcrypt password hashing.

**What it does:**
- `hash_password(password)` — bcrypt hash with auto-generated salt
- `verify_password(plain, hashed)` — constant-time comparison
- bcrypt is **lazily imported** (faster startup on Windows)

**Importance:** High. All user passwords are bcrypt-hashed — never stored in plain text.

---

#### `app/auth/otp.py`
**Role:** OTP generation and verification for password reset.

**What it does:**
- Generates a 6-digit numeric OTP (random, not cryptographically guaranteed unique)
- OTP is hashed with bcrypt before storage (same as passwords)
- `otp_expires_at()` — 15-minute TTL
- `generate_reset_token()` — `secrets.token_urlsafe(32)` secure reset token
- `reset_token_expires_at()` — 30-minute TTL
- `log_otp_for_dev()` — prints OTP to log if SMTP not configured (dev convenience)

**Importance:** Medium. Used only for forgot-password flow.

---

#### `app/auth/email_service.py`
**Role:** SMTP email sending for password reset OTP.

**What it does:**
- Sends HTML + plain-text email with the OTP code
- Supports STARTTLS (port 587) and SSL (port 465) via `SMTP_USE_TLS` flag
- `is_smtp_configured()` checks if all 4 SMTP env vars are set
- If not configured, the forgot-password route falls back to logging the OTP

**Importance:** Low-Medium. The app works without it (OTP is logged to console). Required for production use.

---

---

### Database Models

---

#### `app/models/user.py`
**Role:** SQLAlchemy ORM model for the `users` table.

**Columns:**

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | Auto-generated |
| `email` | String(255) | Unique, indexed, lowercase |
| `password_hash` | String(255) | bcrypt hash |
| `firstname` | String(128) | Required |
| `lastname` | String(128) | Required |
| `contactno` | String(32) | Optional |
| `dob` | Date | Optional |
| `place`, `city`, `state`, `pincode` | String | Optional location fields |
| `gender` | String(32) | Optional |
| `is_active` | Boolean | Soft-delete flag |
| `created_at` | DateTime | Server default (UTC) |

---

#### `app/models/asr_history.py`
**Role:** SQLAlchemy ORM model for the `asr_history` table.

**Columns:**

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | Auto-generated |
| `user_id` | UUID FK | References `users.id` |
| `created_at` | DateTime | Server default |
| `file_name` | String(255) | Sanitized filename |
| `download_name` | String(512) | `{name}.{ext}` |
| `language` | String(64) | English/Hindi/Telugu |
| `validator_name` | String(128) | Who validated |
| `audio_format` | String(32) | wav/mp3/etc |
| `mime_type` | String(128) | audio/wav etc |
| `text_preview` | String(512) | First 120 chars |
| `transcript_text` | Text | Full transcript |
| `audio_data` | LargeBinary | Raw audio file (max 80MB) |

---

#### `app/models/tts_history.py`
**Role:** SQLAlchemy ORM model for the `tts_history` table.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `user_id` | UUID FK | References `users.id` |
| `created_at` | DateTime | |
| `file_name`, `download_name` | String | |
| `language` | String(64) | |
| `gender` | String(64) | Male/Female |
| `speaker` | String(16) | A-G speaker code |
| `audio_format` | String(32) | wav/mp3 |
| `text_preview` | String(512) | First 120 chars of script |
| `script_text` | Text | Full script or "Audio-only recording" |
| `audio_data` | LargeBinary | Generated audio (max 80MB) |

---

#### `app/models/password_reset.py`
**Role:** Stores OTP and reset tokens for the forgot-password flow.

| Column | Type | Notes |
|---|---|---|
| `id` | UUID PK | |
| `email` | String(255) | Indexed |
| `otp_hash` | String(255) | bcrypt hash of OTP |
| `reset_token` | String(255) | `secrets.token_urlsafe(32)` |
| `expires_at` | DateTime | OTP: 15 min, token: 30 min |
| `created_at` | DateTime | |

---

---

### Utilities & Supporting Files

---

#### `logger.py`
**Role:** Centralized logging setup for the entire application.

**What it does:**
- Sets up the `ASR` root logger (all submodules use `logging.getLogger("ASR.Something")`)
- **File handler:** Rotating log file at `logs/asr_validator.log` — max 10MB per file, keeps 5 backups
- **Console handler:** Color-coded output (green=INFO, red=ERROR, yellow=WARNING, etc.)
- Suppresses noisy third-party loggers: `httpx`, `httpcore`, `urllib3`, `transformers`
- Log level configurable via `LOG_LEVEL` env var (default: INFO)

**Importance:** Medium. Essential for debugging production issues. The rotating handler prevents disk bloat.

---

#### `app/utils/user_messages.py`
**Role:** Sanitizes error messages before they reach the frontend.

**What it does:**
- `sanitize_user_message(message)` removes internal vendor model names (specifically the `bulbul` pattern) from error strings
- Cleans up double spaces and stray punctuation after removal
- Used in all `except` blocks that return error messages to the client

**Importance:** Medium-High. Prevents leaking internal model names to users, which could cause confusion or information disclosure.

---

#### `Dockerfile`
**Role:** Production Docker container for the backend API.

**What it does:**
- Base: `python:3.12-slim-bookworm`
- Installs system dependencies: `ffmpeg`, `libsndfile1`, `build-essential`
- Creates non-root user `appuser` (UID 1001) for security
- Installs PyTorch with CPU index URL (no CUDA in container by default)
- Installs Gunicorn + Uvicorn workers
- Copies source code, sets ownership
- Health check: polls `/health` every 30s, 120s startup grace period
- Starts Gunicorn with 4 workers, 600s timeout (needed for large model loading)

**Importance:** High for production deployment. The 600s timeout is intentional — IndicConformer downloads 2.4GB on first request.

---

#### `requirements.txt`
**Role:** Python dependency manifest for development.

**Key dependencies:**

| Package | Purpose |
|---|---|
| `fastapi`, `uvicorn` | Web framework and ASGI server |
| `streamlit` | Streamlit desktop UI |
| `pydub`, `imageio-ffmpeg` | Audio processing |
| `librosa`, `soundfile` | Audio loading (avoids torchcodec) |
| `torch`, `torchaudio`, `transformers` | ML models (Whisper, IndicConformer) |
| `sarvamai` | Sarvam AI cloud ASR + TTS |
| `sqlalchemy`, `psycopg2-binary` | PostgreSQL ORM + driver |
| `bcrypt`, `PyJWT`, `email-validator` | Auth stack |
| `rapidfuzz` | Fast word-level alignment (with difflib fallback) |
| `omnivoice` | Voice cloning for TTS correction |
| `onnx`, `onnxruntime` | Required by IndicConformer's RNNT decoder |
| `natsort` | Natural sort for JSON chunk files |

**Known issue:** `rapidfuzz` is listed twice. Harmless but worth cleaning up.

---

#### `.env.example`
**Role:** Template for the required environment variables.

**Variables:**

| Variable | Required | Description |
|---|---|---|
| `DATABASE_URL` | Yes | PostgreSQL connection string |
| `API_AUTH_KEY` | Yes | Shared API key for ASR/TTS endpoints |
| `SARVAM_API_KEY` | Yes | Sarvam AI API key |
| `AUTH_JWT_SECRET` | Yes | JWT signing secret (use a strong random value) |
| `AUTH_TOKEN_HOURS` | No | JWT expiry hours (default: 24) |
| `SMTP_HOST/PORT/USER/PASSWORD/FROM` | No | Email for OTP (falls back to console log) |
| `HF_TOKEN` | No | HuggingFace token (public models don't need it) |
| `HF_HUB_DISABLE_SYMLINKS` | Recommended | Set to 1 on Windows (prevents WinError 1314) |

---

---

## 5. API Endpoint Reference

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/health` | None | Health check |
| GET | `/` | None | API directory |
| POST | `/api/auth/register` | None | Register user |
| POST | `/api/auth/token-login` | None | Login → JWT |
| POST | `/api/auth/forgot-password` | None | Send OTP |
| POST | `/api/auth/verify-otp` | None | Verify OTP → reset token |
| POST | `/api/auth/reset-password` | None | Reset password |
| GET | `/api/users/me` | JWT | Get user profile |
| POST | `/english/transcribe` | API Key | Transcribe English (Whisper) |
| GET | `/english/ready` | None | Whisper model status |
| POST | `/hindi/transcribe` | API Key | Transcribe Hindi (Sarvam) |
| POST | `/telugu/transcribe` | API Key | Transcribe Telugu (Sarvam) |
| GET | `/telugu/health` | None | Telugu engine health |
| POST | `/indicconformer/transcribe` | API Key | Ground truth transcription |
| GET | `/indicconformer/ready` | None | IndicConformer model status |
| POST | `/asr/transcribe` | API Key | Unified transcription + mismatch |
| POST | `/asr/word-edit` | API Key | Log word correction |
| POST | `/asr/save-transcript` | API Key | Log final save event |
| GET | `/asr/history` | JWT | List ASR history |
| POST | `/asr/history` | JWT | Save ASR transcript |
| GET | `/asr/history/{id}/audio` | JWT | Stream stored audio |
| DELETE | `/asr/history/{id}` | JWT | Delete one entry |
| DELETE | `/asr/history` | JWT | Clear all history |
| POST | `/tts/generate-tts` | API Key | Generate TTS audio |
| POST | `/tts/correct-tts` | API Key | Voice-clone correction |
| POST | `/tts/convert-audio` | API Key | Convert WAV ↔ MP3 |
| GET | `/tts/history` | JWT | List TTS history |
| POST | `/tts/history` | JWT | Save TTS session |
| GET | `/tts/history/{id}/audio` | JWT | Stream TTS audio |
| DELETE | `/tts/history/{id}` | JWT | Delete one entry |
| DELETE | `/tts/history` | JWT | Clear all history |

**Auth types:**
- **None** — public, no auth required
- **API Key** — `x-api-key` header must match `API_AUTH_KEY`
- **JWT** — `Authorization: Bearer <token>` header required

---

## 6. Data Flow Walkthrough

### Unified Transcription (`POST /asr/transcribe`)

```
1. Frontend uploads audio + language + validator_name
   ↓
2. asr_transcribe.py validates format (mp3/wav/mp4/m4a/flac/ogg/webm)
   ↓
3. Saves audio to temp dir (./temp_unified_{uuid}/input/)
   ↓
4. SYNCHRONOUS production ASR:
   ├── English → _run_english_asr()
   │     └── _normalize_to_wav → split_audio (30s chunks) → transcribe_chunk × N
   ├── Hindi   → _run_sarvam_asr()
   │     └── split_audio (5min chunks) → Sarvam batch job → merge JSON
   └── Telugu  → _run_sarvam_asr()
         └── same as Hindi with te-IN
   ↓
5. _extract_plain_text() strips [SPEAKER_X] diarization labels
   ↓
6. Append transcript to logs/sarvam_transcripts.txt
   ↓
7. BACKGROUND THREAD (120s timeout): _run_indic_conformer()
   └── normalize → split (30s) → _transcribe_chunk_ground_truth × N
   ↓
8. compare_words(production_text, ground_truth_text)
   └── rapidfuzz OR difflib → word-level mismatch flags
   ↓
9. Append IndicConformer result to logs/indic_conformer_transcripts.txt
   ↓
10. Return JSON with transcript, words[], mismatch_count, accuracy, ground_truth
    ↓
11. shutil.rmtree(temp dir)
```

---

### TTS Generation (`POST /tts/generate-tts`)

```
1. Upload .txt script + language + gender + speaker + format
   ↓
2. decode_text_file() handles UTF-8/UTF-16/BOM
   ↓
3. normalize_text(): expand emails, URLs, phone numbers
   ↓
4. split_text(): chunk into ≤180 char segments at sentence boundaries
   ↓
5. For each chunk: Sarvam bulbul:v3 TTS → base64 audio bytes → chunk_{n}.wav
   ↓
6. Stitch chunks with pydub AudioSegment
   ↓
7. Return final.wav (or .mp3) as audio response
   ↓
8. shutil.rmtree(temp dir)
```

---

### TTS Correction (`POST /tts/correct-tts`)

```
1. Upload: original_audio (Bulbul TTS), correction_audio (validator recording)
   + mistake_start_sec, mistake_end_sec, language
   ↓
2. Transcribe correction_audio via Sarvam saaras:v3 → corrected_text
   ↓
3. extract_ref_audio(): extract 8s clip from original (skip first 1s)
   ↓
4. OmniVoice.generate(text=corrected_text, ref_audio=ref_clip)
   → cloned audio in same voice as original
   ↓
5. Splice: before[0:start] + corrected_clone + after[end:]
   with 50ms crossfade
   ↓
6. Return final_corrected.wav
```

---

## 7. Environment Variables

Copy `.env.example` to `.env` in `back_end/` and fill in your values.

```env
# REQUIRED
DATABASE_URL=postgresql+psycopg2://postgres:password@localhost:5432/ETV
API_AUTH_KEY=some-strong-random-key
SARVAM_API_KEY=sk_your_sarvam_key
AUTH_JWT_SECRET=use-a-64-char-random-string-here

# OPTIONAL — defaults shown
AUTH_TOKEN_HOURS=24
LOG_LEVEL=INFO
HF_HUB_DISABLE_SYMLINKS=1     # Required on Windows
HF_HUB_DOWNLOAD_TIMEOUT=300   # Seconds; increase if model downloads time out

# OPTIONAL — SMTP for password reset emails
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=you@gmail.com
SMTP_PASSWORD=your-app-password
SMTP_FROM=you@gmail.com
SMTP_USE_TLS=true
SMTP_APP_NAME=ASR Studio
```

---

## 8. Known Issues & Risks

### 🐛 Bugs

| Issue | File | Impact | Fix |
|---|---|---|---|
| `rapidfuzz` listed twice in requirements.txt | `requirements.txt` | None (harmless) | Remove one occurrence |
| `tel_asr_api.py` splits audio but does NOT pass `chunk_dir` to `split_audio` — temp dir may not exist | `tel_asr_api.py` line ~470 | Medium — can fail on long audio | Add `os.makedirs(chunk_dir, exist_ok=True)` before split call |
| `asr_wrapper.py` uses `ThreadPoolExecutor` to bridge async/sync — can deadlock if Streamlit adds an event loop | `asr_wrapper.py` | Low (Streamlit is sync) | Move to `nest_asyncio` if this breaks |

### ⚠️ Risks

| Risk | Details |
|---|---|
| Default JWT secret in `.env.example` | The example file ships a real-looking secret. Anyone who copies it without changing will have a predictable JWT key. **Change before deploy.** |
| IndicConformer downloads 2.4GB on first request | First `/indicconformer/transcribe` will timeout for end users unless you pre-warm the model cache. Consider running a warm-up request at startup. |
| OmniVoice downloads ~800MB on first `/tts/correct-tts` | Same issue. Pre-warm or show user a loading message. |
| Audio stored as raw bytes in PostgreSQL | History audio files up to 80MB per entry. For heavy usage, move to S3/MinIO and store only the URL. |
| CORS allows all localhost origins | Fine for dev, but review before exposing the API on a public domain. |
| No rate limiting | Any client with a valid API key can submit unlimited large audio files. Add rate limiting for production. |

### 🗑️ Code Cleanup Opportunities

- Delete the 3 old commented-out versions in `hin_asr_api.py` (approx. 350 lines)
- Delete the 2 old commented-out versions in `tel_asr_api.py` (approx. 280 lines)
- Delete the diarization version in `eng_asr_api.py` (approx. 200 lines)
- The `check_wrapper.py` file exists in the listing but was not readable — check if it's still needed

---

## 9. Setup & Run Guide

### Prerequisites

- Python 3.11 or 3.12
- PostgreSQL (create database named `ETV`)
- ffmpeg — install via `pip install imageio-ffmpeg` (automatic) or `winget install Gyan.FFmpeg`

### Local Development Setup

```bash
# 1. Create and activate virtual environment
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # Linux/Mac

# 2. Install dependencies
pip install -r requirements.txt

# 3. Configure environment
copy .env.example .env           # Windows
# cp .env.example .env           # Linux/Mac
# Edit .env with your DATABASE_URL, API_AUTH_KEY, SARVAM_API_KEY, AUTH_JWT_SECRET

# 4. Start the API
cd back_end
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

### Run Streamlit Desktop UI

```bash
cd back_end
streamlit run app.py
```

### Docker Production Deployment

```bash
# Build and run
docker build -t etv-api .
docker run -p 8000:8000 --env-file .env etv-api
```

### Model Download Behavior

| Model | Size | When Downloaded |
|---|---|---|
| Distil-Whisper `distil-large-v3` | ~1.5GB | First `/english/transcribe` request |
| IndicConformer `600M-Multilingual` | ~2.4GB | First `/indicconformer/transcribe` or `/asr/transcribe` request |
| OmniVoice `k2-fsa/OmniVoice` | ~800MB | First `/tts/correct-tts` request |

All models are cached to `~/.cache/huggingface/` (or `HF_HOME` env var). Subsequent restarts load from cache.

---

*Documentation generated by code review of all 30+ source files. June 2026.*
