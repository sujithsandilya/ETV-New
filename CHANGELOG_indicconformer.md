# Changelog — IndicConformer Ground-Truth ASR Engine

Adds a 4th ASR engine, **IndicConformer-600M-Multilingual** (AI4Bharat, hybrid CTC+RNNT,
RNNT decoding only), selectable explicitly alongside English / Hindi / Telugu. It is
treated as **ground truth**: every request also runs the production model already used
for that language — Distil-Whisper for English, Sarvam `saaras:v3` for Hindi/Telugu —
so the validator sees both transcripts side by side.

---

## File summary

| File | Status | What changed |
|------|--------|---------------|
| `back_end/indic_conformer_asr_api.py` | **New** | The engine itself — model load, transcribe, comparison logic, routes |
| `back_end/app/main.py` | Modified | Registers the new router; documents the endpoint in `GET /` |
| `back_end/requirements.txt` | Modified | Adds `onnx`, `onnxruntime` (per the model's official install instructions) |
| `back_end/requirements-docker.txt` | Modified | Same, for the Docker build |
| `vite.config.js` | Modified | Adds a dev-server proxy entry for `/indicconformer` |
| `nginx.conf` | Modified | Adds an nginx proxy block for `/indicconformer/` (Docker deployment) |
| `src/utils/asrApi.js` | Modified | New `transcribeGroundTruth()` function calling the endpoint |
| `src/components/TranscribeTab.jsx` | Modified | Engine selector, ground-truth display, comparison panel, save logic |

No existing files were touched beyond what's listed above — `eng_asr_api.py`,
`hin_asr_api.py`, and `tel_asr_api.py` are untouched; the new engine just imports their
already-lazy model/client to run the comparison pass.

---

## Backend

### `back_end/indic_conformer_asr_api.py` (new)

- **Router:** `/indicconformer`, two endpoints:
  - `GET /indicconformer/ready` — health check, reports whether the model is loaded and on which device.
  - `POST /indicconformer/transcribe` — form fields `file` (audio), `language` (`English`/`Hindi`/`Telugu`), `compare` (bool, default `true`).
- **Model load:** lazy, on first request only — `transformers.AutoModel.from_pretrained("ai4bharat/indic-conformer-600m-multilingual", trust_remote_code=True)`. Same pattern as the existing English Whisper engine, so API startup time is unaffected.
- **Decoding:** RNNT only, per requirement (the model also supports CTC, not exposed here).
- **Audio handling:** reuses `eng_asr_api.py`'s existing `_normalize_to_wav` and `split_audio` helpers — one normalize-and-chunk pass produces the same chunks fed to *both* the ground-truth model and the comparison model.
- **Comparison pass:**
  - English → calls `eng_asr_api.transcribe_chunk()` per chunk (same loaded Whisper model).
  - Hindi/Telugu → recreates the Sarvam batch-job call (`saaras:v3`, diarization + timestamps on) using each language module's existing lazy `_sarvam_client()` and `merge_json_transcriptions()` helpers.
  - A comparison failure is logged and returned as an empty string — it never blocks a successful ground-truth result.
- **Response shape:**
  ```json
  {
    "status": "success",
    "language": "Hindi",
    "decoding": "rnnt",
    "processing_time_mins": 0.42,
    "ground_truth": "...",
    "ground_truth_model": "IndicConformer-600M-Multilingual",
    "model_transcript": "...",
    "model_name": "Sarvam saaras:v3",
    "unofficial_language": false
  }
  ```
- **English caveat:** IndicConformer's official training set is India's 22 scheduled languages and does **not** include English. English requests still go through (language code `"en"`) per the product decision, but the response sets `"unofficial_language": true"` so this is surfaced rather than hidden. If the model rejects the `"en"` code outright, the error message explains why instead of returning a generic 500.

### `back_end/app/main.py`

- Imports and registers `indic_conformer_asr_api.router` inside `_register_heavy_routers()`, alongside the English/Hindi/Telugu routers.
- `GET /` now lists `"ground_truth": "/indicconformer/transcribe"` under `asr`.

### `requirements.txt` / `requirements-docker.txt`

- Added `onnx>=1.16.0` and `onnxruntime>=1.18.0` — listed on the model's official Hugging Face install instructions alongside `transformers`/`torchaudio` (both already present). On a CUDA box, swap `onnxruntime` for `onnxruntime-gpu`.

### `vite.config.js` / `nginx.conf`

- Added `/indicconformer` (dev proxy) and `/indicconformer/` (nginx) entries, mirroring the existing `/english`, `/hindi`, `/telugu` blocks exactly (same timeouts).

---

## Frontend

### `src/utils/asrApi.js`

- New `transcribeGroundTruth(language, audioFile, apiKey, { compare })` — posts to `/indicconformer/transcribe`, returns `{ groundTruth, modelTranscript, modelName, groundTruthModel, unofficialLanguage }`.

### `src/components/TranscribeTab.jsx`

- New **Engine** dropdown next to the Language dropdown: `Standard` | `IndicConformer (Ground Truth)`.
- When `IndicConformer (Ground Truth)` is selected and the user transcribes:
  - The main transcript box fills with the **ground truth** text (still fully editable, same as before).
  - A read-only panel appears below it: *"Comparison — \<model name\> output"*, showing what the production model produced for the same audio.
  - If the selected language is English, an amber warning banner explains that IndicConformer doesn't officially support English.
- **Saving to history:** when using the ground-truth engine, the saved transcript text includes both the ground truth and the comparison transcript, clearly labeled and separated — no database schema change was needed for this.
- Switching files, or loading a saved entry from History back into the editor, resets the engine to `Standard` and clears the comparison panel (you're editing saved text at that point, not making a fresh model call).

---

## Known limitations / things to verify on your end

- **Untested in this environment** — I had no network/GPU access to actually `pip install` or run the model, so everything above is validated at the syntax level only (`py_compile` for Python, `@babel/parser` for the JSX). Please do a real run before shipping.
- **`onnx`/`onnxruntime` dependency is inferred** from the model card's install line, not confirmed against the actual remote-code dependency tree — if model loading errors on a missing package, that's the first place to check.
- **RNNT decoding is slower than CTC.** Expect first-run latency (plus the one-time ~2.4GB model download) to be noticeably higher than Whisper or Sarvam, especially on CPU.
- **No WER/diff scoring yet** — the UI shows both transcripts side by side but doesn't compute a similarity/error score between them. Worth a follow-up if validators want a quantitative comparison.
