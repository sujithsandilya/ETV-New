# Change Log — ASR Validator Redesign

This document explains every file that was changed, what was changed, and the reason behind each decision.

---

## 1. `back_end/indic_conformer_asr_api.py`

### What changed

#### Fix 1 — Removed `torchaudio.set_audio_backend("soundfile")`
The original code tried to call `torchaudio.set_audio_backend("soundfile")` to avoid the torchcodec error. This threw a warning on startup:

```
Could not set torchaudio backend to soundfile: module 'torchaudio' has no attribute 'set_audio_backend'
```

#### Why
`set_audio_backend` was completely removed in torchaudio 2.1+. The project uses torchaudio **2.11.0**, where this function no longer exists at all.

---

#### Fix 2 — Monkey-patched `torchaudio.load` with a soundfile implementation

```python
def _torchaudio_load_via_soundfile(uri, ...):
    import soundfile as _sf
    data, sr = _sf.read(uri, dtype="float32", always_2d=True)
    wav = torch.from_numpy(np.ascontiguousarray(data.T))
    return wav, sr

import torchaudio as _torchaudio
_torchaudio.load = _torchaudio_load_via_soundfile
```

#### Why
In torchaudio 2.9+, `torchaudio.load()` was rewritten to call `load_with_torchcodec()` internally. This means **any call to `torchaudio.load()`** — including calls made inside the IndicConformer model's own code (which runs via `trust_remote_code=True`) — would fail with:

```
TorchCodec is required for load_with_torchcodec. Please install torchcodec to use this function.
```

By replacing `torchaudio.load` at the module level before the model is loaded, every code path (ours and the model's internals) gets a working soundfile-based implementation without needing torchcodec installed.

---

#### Fix 3 — Replaced `torchaudio.load` in `_transcribe_chunk_ground_truth` with `librosa.load`

```python
# Before
wav, sr = torchaudio.load(chunk_path)

# After
speech_array, _sr = librosa.load(chunk_path, sr=TARGET_SR, mono=True)
wav = torch.from_numpy(speech_array).unsqueeze(0).to(_ic_device)
```

#### Why
This is a belt-and-suspenders fix for our own audio loading code. `librosa.load()` reads WAV files via `soundfile` internally and has zero dependency on torchaudio or torchcodec. It also handles resampling and mono conversion in one call, simplifying the code. The English engine (`eng_asr_api.py`) was already using this approach — this makes IndicConformer consistent with it.

---

## 2. `back_end/api/routes/asr_transcribe.py` *(New file)*

### What changed
This is a completely new file. It introduces three new API endpoints under the `/asr` prefix.

### Why
The original design exposed model names (IndicConformer, Sarvam, Whisper) directly to the frontend. The requirement was to hide all of this and give the frontend a single clean endpoint that handles routing, ground-truth comparison, and logging internally.

---

### `POST /asr/transcribe`

**What it does:**

1. Accepts `file`, `language` (English / Hindi / Telugu), and `validator_name` from the frontend.
2. Routes the audio to the correct production ASR engine:
   - English → Distil-Whisper (reuses `transcribe_chunk` from `eng_asr_api.py`)
   - Hindi → Sarvam saaras:v3 (reuses `_sarvam_client`, `split_audio` from `hin_asr_api.py`)
   - Telugu → Sarvam saaras:v3 (reuses `_sarvam_client`, `split_audio` from `tel_asr_api.py`)
3. Fires the IndicConformer ground-truth engine in a background `ThreadPoolExecutor` with a **120-second timeout** so it never blocks the user's response.
4. Once both results are ready, runs word-level comparison using `rapidfuzz` (falls back to Python's built-in `difflib.SequenceMatcher` if rapidfuzz is not available).
5. Returns:
   - `transcript` — plain text (speaker labels stripped)
   - `words` — array of `{word, index, mismatch: bool}` for every word
   - `mismatch_count`, `total_words`, `accuracy`
   - `ground_truth_available` — tells the frontend whether comparison data is valid

**Why:**
- A single endpoint means the frontend has no knowledge of which engine ran.
- The 120-second background timeout ensures IndicConformer never makes the user wait if it's slow to load (first run downloads ~2.4 GB of weights).
- Word-level output allows the UI to highlight individual mismatched words without doing any NLP on the frontend.

---

### Word comparison logic

```python
def compare_words(hypothesis, reference):
    # normalize: lowercase, strip punctuation, NFC unicode
    # align using rapidfuzz greedy window search (ratio >= 0.85 = match)
    # fallback: difflib.SequenceMatcher
```

**Why:**
- Normalization (lowercase, strip punctuation, NFC) prevents false mismatches caused by encoding differences or trailing punctuation (e.g. `"word."` vs `"word"`).
- Telugu and Hindi scripts are preserved during normalization — only ASCII punctuation is stripped.
- A match threshold of 0.85 handles minor spelling variants and ASR noise without marking them as errors.
- The greedy window (looks 5 positions ahead) handles insertions and deletions between the two transcripts naturally.

---

### `POST /asr/word-edit`

**What it does:** Receives a JSON body with the original word, the corrected word, the word position, validator name, file name, and language. Logs it.

**Why:** Enables post-hoc analysis of which words validators commonly correct, which audio segments are hardest for ASR, and which validators are active.

---

### `POST /asr/save-transcript`

**What it does:** Receives the final transcript metadata (edit count, mismatch count, accuracy) at save time. Logs it.

**Why:** Provides a complete audit trail: transcription start → ASR output → ground truth → comparison → word edits → save. Every stage is timestamped and named.

---

### Structured log format

Every log line follows a consistent key=value format:

```
[TRANSCRIBE START] validator=John | file=ACCIDENT.wav | language=Telugu | size=2048000B
[ASR OUTPUT]       validator=John | file=ACCIDENT.wav | language=Telugu | model=Sarvam | words=142 | time=18.4s
[GROUND TRUTH]     validator=John | file=ACCIDENT.wav | language=Telugu | status=ok | words=138 | time=45.2s
[COMPARISON]       validator=John | file=ACCIDENT.wav | language=Telugu | total_words=142 | mismatches=11 | accuracy=92.3%
[TRANSCRIBE END]   validator=John | file=ACCIDENT.wav | language=Telugu | total_time=63.6s
[WORD EDIT]        validator=John | file=ACCIDENT.wav | language=Telugu | position=23 | original="వస్తుంది" | corrected="వస్తాయి"
[SAVE]             validator=John | file=ACCIDENT.wav | language=Telugu | edits=3 | mismatches=11 | accuracy=92.3%
```

**Why:** Machine-parseable format means logs can be aggregated into a dashboard or fed into a data pipeline without custom parsing.

---

## 3. `back_end/app/main.py`

### What changed

```python
# Added inside _register_heavy_routers():
from api.routes.asr_transcribe import router as asr_transcribe_router
app.include_router(asr_transcribe_router)
```

### Why
The new `asr_transcribe.py` router needs to be registered with FastAPI at startup. It's placed inside `_register_heavy_routers()` because it imports from `eng_asr_api`, `hin_asr_api`, `tel_asr_api`, and `indic_conformer_asr_api` — all of which are "heavy" (load ML models lazily) and must not be imported at module level.

---

## 4. `back_end/requirements.txt`

### What changed

```
# Added:
rapidfuzz>=3.0.0
```

### Why
`rapidfuzz` is a fast fuzzy string matching library (C extension). It is used for the word-level comparison in `asr_transcribe.py`. Compared to Python's built-in `difflib`, rapidfuzz is 10–100x faster on large transcripts and provides ratio-based matching which is more appropriate for ASR output alignment than edit-distance alone. Version 3.14.5 was installed.

---

## 5. `src/utils/asrApi.js`

### What changed
Three new exported functions were added. The existing `transcribeAudio` and `transcribeGroundTruth` functions were kept unchanged for backward compatibility.

#### New: `transcribeUnified(language, audioFile, apiKey, validatorName, apiBaseUrl)`

```js
// POSTs to /asr/transcribe
// Returns: { transcript, words, mismatch_count, total_words, accuracy,
//            language, processing_time_mins, ground_truth_available }
```

**Why:** The frontend no longer needs to know which model handles which language. It calls one function, gets one result, and renders it.

#### New: `logWordEdit(payload, apiKey, apiBaseUrl)`

```js
// Fire-and-forget POST to /asr/word-edit
// Never throws — failures are console.warn only
```

**Why:** Word edits must be logged without interrupting the user's editing flow. Fire-and-forget ensures a slow or failed network call never freezes the UI.

#### New: `saveTranscriptLog(payload, apiKey, apiBaseUrl)`

```js
// Fire-and-forget POST to /asr/save-transcript
```

**Why:** Same reason — save logging is supplementary to the actual history save and must not block it.

---

## 6. `src/components/TranscribeTab.jsx`

### What changed
Complete rewrite. The file was mostly commented-out old code with a partially active newer version. It was replaced with a clean, fully working implementation.

---

### Removed: model-selection dropdown (ENGINES)

```jsx
// Before — visible to user:
<StudioSelect value={engine} onChange={setEngine} options={ENGINES} />

// After — gone entirely
```

**Why:** The requirement is that no model name is ever visible. The backend now handles routing automatically based on language.

---

### Removed: `transcribeGroundTruth` import

```jsx
// Before:
import { transcribeAudio, transcribeGroundTruth } from "../utils/asrApi.js";

// After:
import { transcribeUnified, logWordEdit, saveTranscriptLog } from "../utils/asrApi.js";
```

**Why:** The frontend no longer orchestrates the ground-truth call. That is now entirely the backend's responsibility.

---

### Added: `WordHighlightTranscript` component

This component renders the transcript word by word. Each word is one of three states:

| State | Visual | Interaction |
|---|---|---|
| Normal | Plain white text | None |
| Mismatch (unfixed) | Red rounded pill `rgba(239,68,68,0.15)` with red border | Double-click to edit |
| Being edited | Indigo inline `<input>` | Enter = commit, Escape = cancel |
| Corrected | Green tinted pill | None |

**Why:**
- Red highlighting draws the validator's attention to words the ground-truth engine disagrees with.
- Double-click is a natural interaction for inline editing (consistent with spreadsheet UX).
- Enter/Escape are standard keyboard commit/cancel patterns.
- Green on corrected words gives the validator visual feedback that their edit was registered.
- The ground-truth transcript is **never rendered** — only the comparison result (mismatch flags) is used.

---

### Added: `editedWords` Map state

```jsx
const [editedWords, setEditedWords] = useState(new Map()); // Map<wordIndex, correctedString>
```

**Why:** A `Map` is the right data structure here because:
- Word index is the natural key
- O(1) lookup when rendering each word
- Immutable update pattern (`new Map(prev)`) works correctly with React state

---

### Added: Session ID

```jsx
const [sessionId] = useState(() => crypto.randomUUID());
```

**Why:** Every log call (word edit, save) includes the same session ID, allowing all events from one transcription session to be correlated in the logs even when multiple validators work simultaneously.

---

### Added: Accuracy stats display

```jsx
{stats && stats.ground_truth_available && (
  <p>
    {stats.total_words - stats.mismatch_count} of {stats.total_words} words
    matched ({Math.round(stats.accuracy * 100)}% accuracy)
  </p>
)}
```

**Why:** Validators need a quick summary of how many words need review. This is only shown when `ground_truth_available === true` — if IndicConformer timed out or failed, no stats are shown and no words are highlighted (all words render as plain text), so the user experience degrades gracefully.

---

### Preserved: all existing props and CSS classes

All props (`apiBaseUrl`, `apiKey`, `accessToken`, `loadRequest`, `onLoadRequestConsumed`, `onHistorySaved`) work identically to before. All CSS class names (`studio-dashboard`, `studio-card`, `studio-card-audio`, `studio-glass`, etc.) are unchanged so the visual design is not affected.

---

## Summary Table

| File | Type | Reason |
|---|---|---|
| `back_end/indic_conformer_asr_api.py` | Bug fix | torchaudio 2.11 removed `set_audio_backend`; `torchaudio.load` now requires torchcodec |
| `back_end/api/routes/asr_transcribe.py` | New file | Unified endpoint hiding model routing, ground-truth comparison, and structured logging |
| `back_end/app/main.py` | Updated | Register the new router at startup |
| `back_end/requirements.txt` | Updated | Add `rapidfuzz` for fast word-level comparison |
| `src/utils/asrApi.js` | Updated | Add `transcribeUnified`, `logWordEdit`, `saveTranscriptLog` |
| `src/components/TranscribeTab.jsx` | Rewrite | Remove model dropdown, add word highlighting, inline editing, accuracy stats |
