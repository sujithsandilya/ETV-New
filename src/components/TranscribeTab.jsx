import { useCallback, useEffect, useRef, useState } from "react";
import { Spinner } from "react-bootstrap";
import StudioIcon from "./StudioIcon.jsx";
import StudioSelect from "./StudioSelect.jsx";
import { useStudioToast } from "./StudioToast.jsx";
import AudioPlayer from "./AudioPlayer.jsx";
import { transcribeUnified, logWordEdit, logWordRevoke, saveTranscriptLog } from "../utils/asrApi.js";
import { audioMimeType, formatFromFile } from "../utils/audioFormat.js";
import { sanitizeDisplayValue, sanitizeUserMessage } from "../utils/apiError.js";
import { saveHistoryEntry } from "../utils/historyApi.js";

const LANGUAGES = [
  { value: "English", label: "English" },
  { value: "Hindi", label: "Hindi" },
  { value: "Telugu", label: "Telugu" },
];

function sanitizeFileName(name) {
  const trimmed = sanitizeDisplayValue(name)
    .trim()
    .replace(/[<>:"/\\|?*\x00-\x1f]/g, "")
    .slice(0, 120);
  return trimmed || "untitled";
}

// ── SaveModal ─────────────────────────────────────────────────────────────────
function SaveModal({ open, fileName, saving, onFileNameChange, onClose, onSave }) {
  if (!open) return null;
  return (
    <div className="studio-save-backdrop" role="presentation" onClick={onClose}>
      <div className="studio-save-modal" role="dialog" aria-modal="true"
        aria-labelledby="studio-save-title" onClick={(e) => e.stopPropagation()}>
        <div className="studio-save-head">
          <h2 id="studio-save-title" className="studio-save-title">SAVE TRANSCRIPT</h2>
          <div className="studio-save-head-actions">
            <button type="button" className="studio-save-confirm" disabled={saving} onClick={onSave}>
              {saving ? <Spinner animation="border" size="sm" /> : "Save"}
            </button>
            <button type="button" className="studio-save-close" aria-label="Close" onClick={onClose}>×</button>
          </div>
        </div>
        <div className="studio-save-body">
          <label className="studio-save-label" htmlFor="save-file-name">File name</label>
          <input id="save-file-name" className="studio-save-input"
            value={sanitizeDisplayValue(fileName)}
            onChange={(e) => onFileNameChange(sanitizeDisplayValue(e.target.value))}
            placeholder="my_recording" />
        </div>
      </div>
    </div>
  );
}

// ── WordHighlightTranscript ───────────────────────────────────────────────────
// Highlight mode: words with mismatches shown as red pills (double-click to edit)
// Active word (cursor sync) shown with blue highlight
const MISMATCH_STYLE = {
  display: "inline-block",
  background: "rgba(239,68,68,0.13)",
  border: "1.5px solid rgba(239,68,68,0.7)",
  borderRadius: "6px",
  padding: "1px 6px",
  color: "#dc2626",
  cursor: "pointer",
  margin: "0 1px",
  fontWeight: 500,
  userSelect: "none",
};

const ACTIVE_STYLE = {
  display: "inline-block",
  background: "rgba(59,130,246,0.18)",
  outline: "1.5px solid rgba(59,130,246,0.55)",
  borderRadius: "4px",
  padding: "1px 4px",
  margin: "0 1px",
  cursor: "pointer",  // single click to edit
};

const CORRECTED_STYLE = {
  display: "inline-block",
  background: "rgba(16,185,129,0.1)",
  border: "1px solid rgba(16,185,129,0.4)",
  borderRadius: "6px",
  padding: "1px 5px",
  color: "#059669",
  margin: "0 1px",
};

function WordHighlightTranscript({
  words, editedWords, editingIndex, editValue,
  activeWordIndex, onDoubleClick, onSingleClickActive,
  onEditChange, onEditCommit, onEditCancel,
}) {
  const inputRef = useRef(null);
  const activeRef = useRef(null);
  const containerRef = useRef(null);

  useEffect(() => {
    if (editingIndex !== null && inputRef.current) {
      inputRef.current.focus();
      inputRef.current.select();
    }
  }, [editingIndex]);

  // Scroll active word into view on cursor move
  useEffect(() => {
    if (activeWordIndex != null && activeRef.current && containerRef.current) {
      activeRef.current.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
  }, [activeWordIndex]);

  if (!words || words.length === 0) {
    return (
      <div style={{
        flex: 1, minHeight: "200px", padding: "14px 16px",
        background: "#ffffff", borderRadius: "8px",
        border: "1px solid #e2e8f0",
        color: "#94a3b8", fontSize: "14px", fontStyle: "italic",
        display: "flex", alignItems: "flex-start",
      }}>
        Transcription will appear here after you transcribe…
      </div>
    );
  }

  return (
    <div ref={containerRef} style={{
      flex: 1, overflowY: "auto", padding: "14px 16px",
      background: "#ffffff", borderRadius: "8px",
      border: "1px solid #e2e8f0",
      fontSize: "15px", lineHeight: "2.6",
      wordBreak: "break-word", color: "#1e293b",
    }} aria-label="Transcript with highlights">
      {words.map((wordObj) => {
        const { word, index, mismatch } = wordObj;
        const isCorrected = editedWords.has(index);
        const displayWord = isCorrected ? editedWords.get(index) : word;
        const isActive = index === activeWordIndex;

        if (editingIndex === index) {
          return (
            <span key={index}>
              <input ref={inputRef} value={editValue}
                onChange={(e) => onEditChange(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") { e.preventDefault(); onEditCommit(); }
                  else if (e.key === "Escape") { onEditCancel(); }
                }}
                onBlur={onEditCancel}
                aria-label={`Edit word at position ${index}`}
                style={{
                  display: "inline-block",
                  background: "rgba(16,185,129,0.12)",
                  border: "1.5px solid #10b981",
                  borderRadius: "6px",
                  padding: "1px 5px", color: "#065f46", outline: "none",
                  fontFamily: "inherit", fontSize: "inherit",
                  width: `${Math.max((editValue || "").length + 1, 3)}ch`, margin: "0 1px",
                }} />{" "}
            </span>
          );
        }

        if (mismatch && !isCorrected) {
          return (
            <span key={index}>
              <span ref={isActive ? activeRef : null}
                style={{ ...MISMATCH_STYLE, ...(isActive ? { outline: "2px solid #3b82f6" } : {}) }}
                onDoubleClick={() => onDoubleClick(index, word)}
                title="Double-click to correct this word"
                role="button" tabIndex={0}
                onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") onDoubleClick(index, word); }}>
                {word}
              </span>{" "}
            </span>
          );
        }

        return (
          <span key={index}>
            <span ref={isActive ? activeRef : null}
              style={isCorrected ? CORRECTED_STYLE : isActive ? ACTIVE_STYLE : undefined}
              onClick={isActive ? () => onSingleClickActive(index, displayWord) : undefined}
              title={isActive ? "Click to edit this word" : undefined}
              role={isActive ? "button" : undefined}
              tabIndex={isActive ? 0 : undefined}
              onKeyDown={isActive ? (e) => { if (e.key === "Enter" || e.key === " ") onSingleClickActive(index, displayWord); } : undefined}>
              {displayWord}
            </span>{" "}
          </span>
        );
      })}
    </div>
  );
}

// ── Edit mode: plain textarea (full free-text editing) ────────────────────────
function EditModeTranscript({ value, onChange }) {
  return (
    <textarea
      className="studio-textarea"
      value={value}
      onChange={(e) => onChange(e.target.value)}
      placeholder="Transcription will appear here after you transcribe…"
      style={{
        flex: 1, minHeight: "200px", width: "100%",
        background: "#ffffff", color: "#1e293b",
        border: "1px solid #e2e8f0", borderRadius: "8px",
        padding: "14px 16px", fontSize: "15px", lineHeight: "1.8",
        resize: "vertical",
      }}
    />
  );
}

// ── Cursor position from audio time ──────────────────────────────────────────
// Words don't have timestamps from the new endpoint, so we simulate position
// proportionally across the transcript based on current playback time / duration.
function getActiveWordIndex(words, currentTime, duration) {
  if (!words.length || !duration || currentTime <= 0) return null;
  const ratio = Math.min(currentTime / duration, 1);
  const idx = Math.floor(ratio * words.length);
  return Math.min(idx, words.length - 1);
}

// ── Main Component ────────────────────────────────────────────────────────────
export default function TranscribeTab({
  apiBaseUrl, apiKey, accessToken,
  loadRequest, onLoadRequestConsumed, onHistorySaved,
}) {
  const toast = useStudioToast();
  const fileInputRef = useRef(null);

  const [language, setLanguage] = useState("Telugu");
  const [validatorName, setValidatorName] = useState("");
  const [audioBlob, setAudioBlob] = useState(null);
  const [audioFormat, setAudioFormat] = useState("wav");
  const [sourceFileName, setSourceFileName] = useState("");

  // Transcript state
  const [words, setWords] = useState([]);
  const [transcript, setTranscript] = useState("");       // plain text (edit mode)
  const [groundTruthText, setGroundTruthText] = useState(""); // IC transcript (stored, not shown)
  const [stats, setStats] = useState(null);

  // View mode: "highlight" = word pills, "edit" = plain textarea
  const [viewMode, setViewMode] = useState("highlight");

  // Inline word editing (highlight mode only)
  const [editedWords, setEditedWords] = useState(new Map());
  const [editingIndex, setEditingIndex] = useState(null);
  const [editValue, setEditValue] = useState("");

  // Edit history stack — each entry: { type, wordIndex, before, after }
  // Used by the Revoke button to undo the last correction (both modes)
  const [editHistory, setEditHistory] = useState([]);
  // Edit mode text history stack — previous textarea values
  const [textHistory, setTextHistory] = useState([]);

  // Cursor / playback sync
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState(0);

  // UI
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [saveOpen, setSaveOpen] = useState(false);
  const [saveName, setSaveName] = useState("");
  const [saving, setSaving] = useState(false);

  const [sessionId] = useState(() =>
    typeof crypto !== "undefined" && crypto.randomUUID
      ? crypto.randomUUID()
      : `${Date.now()}-${Math.random().toString(36).slice(2)}`
  );

  const hasAudio = Boolean(audioBlob);
  const hasTranscript = words.length > 0 || transcript.trim().length > 0;

  // Active word index for cursor sync
  const activeWordIndex = viewMode === "highlight"
    ? getActiveWordIndex(words, currentTime, duration)
    : null;

  // Rebuild plain text from words + edits (used for save and edit mode)
  const buildFinalTranscript = useCallback(() => {
    if (words.length === 0) return transcript;
    return words.map((w) => {
      const c = editedWords.get(w.index);
      return c !== undefined ? c : w.word;
    }).join(" ");
  }, [words, editedWords, transcript]);

  // Keep textarea in sync when switching to edit mode
  useEffect(() => {
    if (viewMode === "edit") {
      setTranscript(buildFinalTranscript());
    }
  }, [viewMode]);

  // ── Load from history ───────────────────────────────────────────────────────
  useEffect(() => {
    if (!loadRequest?.token) return;
    const fmt = loadRequest.audioFormat || "wav";
    const mime =
      loadRequest.mimeType?.split(";")[0]?.trim() ||
      loadRequest.audioBlob?.type?.split(";")[0]?.trim() ||
      audioMimeType(fmt);

    setLanguage(loadRequest.language || "Telugu");
    setValidatorName(sanitizeDisplayValue(loadRequest.validatorName || ""));
    setAudioFormat(fmt);
    setSourceFileName(sanitizeDisplayValue(loadRequest.fileName || ""));
    setSaveName(sanitizeFileName(loadRequest.fileName || "recording"));
    setError("");

    const rawText = sanitizeUserMessage(loadRequest.transcriptText || "");
    setTranscript(rawText);
    const plainWords = rawText.split(/\s+/).filter(Boolean)
      .map((w, i) => ({ word: w, index: i, mismatch: false }));
    setWords(plainWords);
    setStats(null);
    setEditedWords(new Map());
    setEditingIndex(null);
    setGroundTruthText("");
    setViewMode("highlight");
    setCurrentTime(0);
    setDuration(0);
    setEditHistory([]);
    setTextHistory([]);

    const source = loadRequest.audioBlob;
    if (source) {
      source.arrayBuffer().then((bytes) => {
        if (bytes.byteLength) setAudioBlob(new Blob([bytes], { type: mime }));
      });
    }
    onLoadRequestConsumed?.();
  }, [loadRequest?.token]);

  // ── File picker ─────────────────────────────────────────────────────────────
  const onPickFile = (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    setError("");
    setWords([]); setTranscript(""); setStats(null);
    setEditedWords(new Map()); setEditingIndex(null);
    setGroundTruthText(""); setViewMode("highlight");
    setEditHistory([]); setTextHistory([]);
    setCurrentTime(0); setDuration(0);
    setSourceFileName(sanitizeDisplayValue(file.name));
    setSaveName(sanitizeFileName(file.name.replace(/\.[^.]+$/, "")));
    setAudioFormat(formatFromFile(file));
    setAudioBlob(file);
    toast.show({ message: `${file.name} ready to transcribe`, variant: "success" });
  };

  // ── Transcribe ──────────────────────────────────────────────────────────────
  const handleTranscribe = async () => {
    if (!audioBlob) { setError("Upload an audio file first."); return; }
    setError(""); setLoading(true);
    setWords([]); setTranscript(""); setStats(null);
    setEditedWords(new Map()); setEditingIndex(null);
    setGroundTruthText(""); setViewMode("highlight");
    setEditHistory([]); setTextHistory([]);

    try {
      const file = audioBlob instanceof File ? audioBlob
        : new File([audioBlob], sourceFileName || `audio.${audioFormat}`, {
            type: audioBlob.type || audioMimeType(audioFormat),
          });

      const result = await transcribeUnified(language, file, apiKey, validatorName, apiBaseUrl);

      setWords(result.words);
      setTranscript(result.transcript);
      setStats({
        mismatch_count: result.mismatch_count,
        total_words: result.total_words,
        accuracy: result.accuracy,
        ground_truth_available: result.ground_truth_available,
      });
      // Store IndicConformer ground truth text internally (never shown to user)
      // It drives the mismatch highlighting but is also saved alongside the history entry
      // in the transcript metadata for future analysis.
      if (result.ground_truth_available && result.groundTruth) {
        setGroundTruthText(result.groundTruth);
      }
      setSaveName(sanitizeFileName(sourceFileName.replace(/\.[^.]+$/, "") || "recording"));
      toast.show({ message: "Transcription complete", variant: "success" });
    } catch (e) {
      const msg = sanitizeUserMessage(e.message || e);
      setError(msg);
      toast.show({ message: msg, variant: "danger" });
    } finally {
      setLoading(false);
    }
  };

  // ── Inline word editing ─────────────────────────────────────────────────────
  const handleDoubleClick = useCallback((index, word) => {
    const corrected = editedWords.get(index);
    setEditingIndex(index);
    setEditValue(corrected !== undefined ? corrected : word);
  }, [editedWords]);

  // Single click on active (blue) word → opens green edit box
  const handleSingleClickActive = useCallback((index, displayWord) => {
    setEditingIndex(index);
    setEditValue(displayWord);
  }, []);

  const handleEditChange = useCallback((val) => setEditValue(val), []);

  const handleEditCommit = useCallback(() => {
    if (editingIndex === null) return;
    const corrected = editValue.trim();
    if (!corrected) { setEditingIndex(null); return; }
    const originalWord = words.find((w) => w.index === editingIndex)?.word || "";
    const prevCorrected = editedWords.get(editingIndex);
    const before = prevCorrected !== undefined ? prevCorrected : originalWord;
    setEditedWords((prev) => { const n = new Map(prev); n.set(editingIndex, corrected); return n; });
    // Push to undo history
    setEditHistory((prev) => [...prev, {
      type: "word",
      wordIndex: editingIndex,
      before,
      after: corrected,
      // restore to original (null means remove from editedWords map)
      restoreToOriginal: prevCorrected === undefined,
    }]);
    logWordEdit({
      session_id: sessionId, word_index: editingIndex,
      original_word: originalWord, corrected_word: corrected,
      validator_name: validatorName, file_name: sourceFileName, language,
    }, apiKey, apiBaseUrl);
    setEditingIndex(null);
  }, [editingIndex, editValue, words, editedWords, sessionId, validatorName, sourceFileName, language, apiKey, apiBaseUrl]);

  const handleEditCancel = useCallback(() => setEditingIndex(null), []);

  // ── Revoke last edit ────────────────────────────────────────────────────────
  const canRevoke = viewMode === "highlight"
    ? editHistory.length > 0
    : textHistory.length > 0;

  const handleRevoke = useCallback(() => {
    if (viewMode === "highlight") {
      if (editHistory.length === 0) return;
      const last = editHistory[editHistory.length - 1];
      const revokedWord = last.after;
      const restoredWord = last.before;

      setEditedWords((prev) => {
        const n = new Map(prev);
        if (last.restoreToOriginal) {
          n.delete(last.wordIndex);
        } else {
          n.set(last.wordIndex, last.before);
        }
        return n;
      });
      setEditHistory((prev) => prev.slice(0, -1));

      logWordRevoke({
        session_id: sessionId,
        word_index: last.wordIndex,
        revoked_word: revokedWord,
        restored_word: restoredWord,
        validator_name: validatorName,
        file_name: sourceFileName,
        language,
      }, apiKey, apiBaseUrl);

      toast.show({ message: `Revoked: "${revokedWord}" → "${restoredWord}"`, variant: "warning" });
    } else {
      // Edit mode: restore previous textarea value
      if (textHistory.length === 0) return;
      const previous = textHistory[textHistory.length - 1];
      const revokedText = transcript;
      setTranscript(previous);
      setTextHistory((prev) => prev.slice(0, -1));

      logWordRevoke({
        session_id: sessionId,
        word_index: -1,
        revoked_word: revokedText.slice(0, 120),
        restored_word: previous.slice(0, 120),
        validator_name: validatorName,
        file_name: sourceFileName,
        language,
      }, apiKey, apiBaseUrl);

      toast.show({ message: "Last edit revoked", variant: "warning" });
    }
  }, [viewMode, editHistory, textHistory, transcript, sessionId, validatorName, sourceFileName, language, apiKey, apiBaseUrl, toast]);

  // Track textarea changes so edit mode can also be revoked
  const handleEditModeChange = useCallback((newVal) => {
    setTextHistory((prev) => [...prev, transcript]);
    setTranscript(newVal);
  }, [transcript]);

  // ── Audio cursor callbacks ──────────────────────────────────────────────────
  const handleTimeUpdate = useCallback((t) => setCurrentTime(t), []);
  const handleDurationChange = useCallback((d) => setDuration(d), []);

  // ── Save ────────────────────────────────────────────────────────────────────
  const handleSave = async () => {
    const name = sanitizeFileName(saveName);
    if (!name) { toast.show({ message: "Enter a file name", variant: "danger" }); return; }
    if (!audioBlob) { toast.show({ message: "No audio to save", variant: "danger" }); return; }
    setSaving(true);
    try {
      // Final transcript: if in edit mode use textarea value, else rebuild from words+edits
      const finalTranscript = viewMode === "edit" ? transcript : buildFinalTranscript();

      await saveHistoryEntry(apiBaseUrl, accessToken, {
        transcriptText: finalTranscript,
        fileName: name, language, validatorName, audioBlob, audioFormat,
      });

      // Fire-and-forget structured log (includes ground truth reference internally)
      saveTranscriptLog({
        session_id: sessionId, transcript: finalTranscript,
        validator_name: validatorName, file_name: sourceFileName, language,
        edit_count: editedWords.size,
        mismatch_count: stats?.mismatch_count ?? 0,
        accuracy: stats?.accuracy ?? 1,
      }, apiKey, apiBaseUrl);

      setSaveOpen(false);
      toast.show({ message: "Saved to history", variant: "success" });
      onHistorySaved?.();
    } catch (e) {
      toast.show({ message: sanitizeUserMessage(e.message || e), variant: "danger" });
    } finally {
      setSaving(false);
    }
  };

  // ── Render ──────────────────────────────────────────────────────────────────
  return (
    <>
      <div className="studio-dashboard">
        {error ? (
          <div className="studio-alerts">
            <div className="history-alert" role="alert">{sanitizeUserMessage(error)}</div>
          </div>
        ) : null}

        {/* ── LEFT: AUDIO ───────────────────────────────────────────────── */}
        <div className="studio-card studio-card-audio studio-glass">
          <div className="studio-card-head">
            <h2 className="studio-card-title studio-card-title-plain">AUDIO</h2>
          </div>
          <div className="studio-card-body studio-card-body-audio">
            <div className="studio-select-row studio-audio-toolbar">
              <div className="studio-field studio-field--language">
                <span className="studio-field-icon"><StudioIcon name="language" size={18} /></span>
                <StudioSelect value={language}
                  onChange={(val) => {
                    setLanguage(val);
                    setWords([]); setTranscript(""); setStats(null);
                    setEditedWords(new Map()); setEditingIndex(null);
                    setGroundTruthText("");
                  }}
                  options={LANGUAGES} aria-label="Language" />
              </div>
              {hasAudio ? (
                <button type="button"
                  className="studio-btn studio-btn-ghost studio-replace-file-btn"
                  onClick={() => fileInputRef.current?.click()}
                  title={sourceFileName || "Replace audio file"}>
                  <StudioIcon name="upload" size={18} className="studio-btn-icon" />
                  Replace file
                </button>
              ) : null}
            </div>

            <input ref={fileInputRef} type="file"
              accept="audio/*,.mp3,.wav,.m4a,.mp4,.ogg,.flac"
              className="studio-sr-only" onChange={onPickFile} />

            <div className="studio-preview-shell">
              <div className="studio-preview-body">
                {!hasAudio ? (
                  <div className="studio-preview-empty">
                    <p className="studio-preview-empty-title">Upload audio</p>
                    <p className="studio-preview-empty-sub">MP3, WAV, M4A, FLAC, OGG</p>
                    <button type="button" className="studio-btn studio-btn-glow mt-3"
                      onClick={() => fileInputRef.current?.click()}>
                      <StudioIcon name="upload" size={18} className="studio-btn-icon" />
                      Choose file
                    </button>
                  </div>
                ) : (
                  <div className="studio-preview-audio">
                    <AudioPlayer blob={audioBlob}
                      mimeType={audioBlob?.type?.split(";")[0]?.trim() || audioMimeType(audioFormat)}
                      variant="studio" editMode={false}
                      onTimeUpdate={handleTimeUpdate}
                      onDurationChange={handleDurationChange} />
                    {sourceFileName ? (
                      <p className="studio-audio-filename" title={sanitizeDisplayValue(sourceFileName)}>
                        {sanitizeDisplayValue(sourceFileName)}
                      </p>
                    ) : null}
                  </div>
                )}
              </div>
            </div>

            <div className="studio-card-actions studio-card-actions-end">
              <button type="button" className="studio-btn studio-btn-glow"
                disabled={!hasAudio || loading} onClick={handleTranscribe}>
                {loading ? (
                  <><Spinner animation="border" size="sm" className="studio-btn-spinner" />Transcribing…</>
                ) : (
                  <><StudioIcon name="nav-transcribe" size={18} className="studio-btn-icon" />Transcribe</>
                )}
              </button>
            </div>
          </div>
        </div>

        {/* ── RIGHT: TRANSCRIPT ─────────────────────────────────────────── */}
        <div className="studio-card studio-card-script studio-glass">
          <div className="studio-card-head studio-card-head-split">
            <h2 className="studio-card-title studio-card-title-plain">TRANSCRIPT</h2>
            <div className="studio-transcript-head-actions">
              {/* Revoke button — left of mode toggle, visible whenever there is something to undo */}
              {hasTranscript && canRevoke && (
                <button type="button"
                  className="studio-btn studio-btn-ghost"
                  style={{ fontSize: "12px", padding: "4px 10px", color: "#dc2626", borderColor: "rgba(239,68,68,0.4)" }}
                  onClick={handleRevoke}
                  title="Undo the last edit">
                  ↩ Revoke
                </button>
              )}
              {/* Mode toggle — only visible after transcription */}
              {hasTranscript && (
                <button type="button"
                  className="studio-btn studio-btn-ghost"
                  style={{ fontSize: "12px", padding: "4px 10px" }}
                  onClick={() => setViewMode((m) => m === "highlight" ? "edit" : "highlight")}
                  title={viewMode === "highlight" ? "Switch to free-text edit mode" : "Switch to highlight mode"}>
                  {viewMode === "highlight" ? "✏️ Edit mode" : "🔍 Highlight mode"}
                </button>
              )}
              <button type="button" className="studio-toolbar-btn"
                disabled={!hasTranscript || !hasAudio} onClick={() => setSaveOpen(true)}>
                <StudioIcon name="save" className="studio-toolbar-btn-icon" size={18} />
                Save
              </button>
            </div>
          </div>

          <div className="studio-card-body" style={{ display: "flex", flexDirection: "column", gap: "10px", flex: 1 }}>
            <label className="studio-save-label" htmlFor="validator-name">Validator name</label>
            <input id="validator-name" className="studio-save-input"
              value={sanitizeDisplayValue(validatorName)}
              onChange={(e) => setValidatorName(sanitizeDisplayValue(e.target.value))}
              placeholder="Your name (optional)" />

            {/* Transcript area — white background, full height */}
            {viewMode === "highlight" ? (
              <WordHighlightTranscript words={words} editedWords={editedWords}
                editingIndex={editingIndex} editValue={editValue}
                activeWordIndex={activeWordIndex}
                onDoubleClick={handleDoubleClick}
                onSingleClickActive={handleSingleClickActive}
                onEditChange={handleEditChange}
                onEditCommit={handleEditCommit} onEditCancel={handleEditCancel} />
            ) : (
              <EditModeTranscript
                value={transcript}
                onChange={handleEditModeChange} />
            )}

            {/* Accuracy stats — only when ground truth available */}
            {stats && stats.ground_truth_available && (
              <p style={{ fontSize: "12px", color: "#64748b", margin: 0 }}>
                {stats.total_words - stats.mismatch_count} of {stats.total_words} words matched
                ({Math.round(stats.accuracy * 100)}% accuracy)
                {editedWords.size > 0 && (
                  <span style={{ marginLeft: "8px", color: "#6366f1" }}>
                    · {editedWords.size} correction{editedWords.size !== 1 ? "s" : ""}
                  </span>
                )}
              </p>
            )}

            {/* Double-click hint */}
            {viewMode === "highlight" && stats?.ground_truth_available && stats.mismatch_count > 0 && (
              <p style={{ fontSize: "11px", color: "#94a3b8", margin: 0 }}>
                Double-click a <span style={{ color: "#dc2626", fontWeight: 600 }}>highlighted</span> word to correct it.
              </p>
            )}
          </div>
        </div>
      </div>

      <SaveModal open={saveOpen} fileName={saveName} saving={saving}
        onFileNameChange={setSaveName} onClose={() => setSaveOpen(false)} onSave={handleSave} />
    </>
  );
}
