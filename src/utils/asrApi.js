import { readApiError, sanitizeUserMessage, wrapNetworkError } from "./apiError.js";

const LANGUAGE_PATH = {
  English: "/english/transcribe",
  Hindi: "/hindi/transcribe",
  Telugu: "/telugu/transcribe",
};

const GROUND_TRUTH_PATH = "/indicconformer/transcribe";

// Kept for backward compat (history, etc.)
export const ENGINES = [
  { value: "standard", label: "Standard" },
  { value: "groundtruth", label: "Ground Truth" },
];

function authHeaders(apiKey) {
  const h = {};
  if (apiKey) h["x-api-key"] = apiKey;
  return h;
}

/**
 * Legacy per-language transcription (kept for backward compat).
 * @param {string} language English | Hindi | Telugu
 * @param {File} audioFile
 * @param {string} apiKey
 */
export async function transcribeAudio(language, audioFile, apiKey) {
  const path = LANGUAGE_PATH[language];
  if (!path) {
    throw new Error(`Unsupported language: ${language}`);
  }

  const form = new FormData();
  form.append("file", audioFile, audioFile.name);

  try {
    const res = await fetch(path, {
      method: "POST",
      headers: { ...authHeaders(apiKey) },
      body: form,
    });
    if (!res.ok) {
      throw new Error(await readApiError(res));
    }
    const data = await res.json();
    const text = data.transcription ?? data.text ?? "";
    if (!String(text).trim()) {
      throw new Error("Transcription returned empty text.");
    }
    return sanitizeUserMessage(String(text));
  } catch (err) {
    throw wrapNetworkError(err);
  }
}

/**
 * Legacy ground-truth transcription (kept for backward compat).
 * @param {string} language English | Hindi | Telugu
 * @param {File} audioFile
 * @param {string} apiKey
 * @param {{ compare?: boolean }} [options]
 */
export async function transcribeGroundTruth(language, audioFile, apiKey, options = {}) {
  const { compare = true } = options;

  const form = new FormData();
  form.append("file", audioFile, audioFile.name);
  form.append("language", language);
  form.append("compare", compare ? "true" : "false");

  try {
    const res = await fetch(GROUND_TRUTH_PATH, {
      method: "POST",
      headers: { ...authHeaders(apiKey) },
      body: form,
    });
    if (!res.ok) {
      throw new Error(await readApiError(res));
    }
    const data = await res.json();
    const groundTruth = sanitizeUserMessage(String(data.ground_truth ?? ""));
    if (!groundTruth.trim()) {
      throw new Error("Ground truth transcription returned empty text.");
    }
    return {
      groundTruth,
      modelTranscript: sanitizeUserMessage(String(data.model_transcript ?? "")),
      modelName: data.model_name ?? "",
      groundTruthModel: data.ground_truth_model ?? "IndicConformer-600M-Multilingual",
      unofficialLanguage: Boolean(data.unofficial_language),
    };
  } catch (err) {
    throw wrapNetworkError(err);
  }
}

/**
 * Unified transcription endpoint.
 * Routes English → Whisper, Hindi/Telugu → Sarvam internally.
 * IndicConformer runs silently in the background as ground truth.
 * No model names are exposed in the response.
 *
 * @param {string} language "English" | "Hindi" | "Telugu"
 * @param {File} audioFile
 * @param {string} apiKey
 * @param {string} [validatorName]
 * @param {string} [apiBaseUrl]  e.g. "/asr"
 * @returns {{ transcript, words, mismatch_count, total_words, accuracy, language, processing_time_mins, ground_truth_available }}
 */
export async function transcribeUnified(
  language,
  audioFile,
  apiKey,
  validatorName = "",
  apiBaseUrl = "/asr"
) {
  const form = new FormData();
  form.append("file", audioFile, audioFile.name);
  form.append("language", language);
  if (validatorName) form.append("validator_name", validatorName);

  try {
    const res = await fetch(`${apiBaseUrl}/transcribe`, {
      method: "POST",
      headers: { ...authHeaders(apiKey) },
      body: form,
    });
    if (!res.ok) {
      throw new Error(await readApiError(res));
    }
    const data = await res.json();
    return {
      transcript: sanitizeUserMessage(String(data.transcript ?? "")),
      words: Array.isArray(data.words) ? data.words : [],
      mismatch_count: Number(data.mismatch_count ?? 0),
      total_words: Number(data.total_words ?? 0),
      accuracy: Number(data.accuracy ?? 1),
      language: data.language ?? language,
      processing_time_mins: Number(data.processing_time_mins ?? 0),
      ground_truth_available: Boolean(data.ground_truth_available),
      // Ground truth text — stored internally by the frontend, never shown to user
      groundTruth: String(data.ground_truth ?? ""),
    };
  } catch (err) {
    throw wrapNetworkError(err);
  }
}

/**
 * Log a single word edit made by the validator (fire-and-forget).
 * @param {{ session_id, word_index, original_word, corrected_word, validator_name, file_name, language }} payload
 * @param {string} apiKey
 * @param {string} [apiBaseUrl]
 */
export async function logWordEdit(payload, apiKey, apiBaseUrl = "/asr") {
  try {
    const res = await fetch(`${apiBaseUrl}/word-edit`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...authHeaders(apiKey),
      },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      console.warn("[logWordEdit] non-ok response:", res.status);
    }
  } catch (err) {
    console.warn("[logWordEdit] failed (non-critical):", err);
  }
}

/**
 * Log a word-edit revoke action made by the validator (fire-and-forget).
 * @param {{ session_id, word_index, revoked_word, restored_word, validator_name, file_name, language }} payload
 * @param {string} apiKey
 * @param {string} [apiBaseUrl]
 */
export async function logWordRevoke(payload, apiKey, apiBaseUrl = "/asr") {
  try {
    const res = await fetch(`${apiBaseUrl}/word-revoke`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...authHeaders(apiKey),
      },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      console.warn("[logWordRevoke] non-ok response:", res.status);
    }
  } catch (err) {
    console.warn("[logWordRevoke] failed (non-critical):", err);
  }
}

/**
 * Log the final transcript save event (fire-and-forget).
 * @param {{ session_id, transcript, validator_name, file_name, language, edit_count, mismatch_count, accuracy }} payload
 * @param {string} apiKey
 * @param {string} [apiBaseUrl]
 */
export async function saveTranscriptLog(payload, apiKey, apiBaseUrl = "/asr") {
  try {
    const res = await fetch(`${apiBaseUrl}/save-transcript`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...authHeaders(apiKey),
      },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      console.warn("[saveTranscriptLog] non-ok response:", res.status);
    }
  } catch (err) {
    console.warn("[saveTranscriptLog] failed (non-critical):", err);
  }
}
