export async function correctTtsSegment(apiBaseUrl, apiKey, {
  originalBlob,
  correctionBlob,
  startSec,
  endSec,
  language = "English",
}) {
  const base = apiBaseUrl.replace(/\/$/, "");
  const form = new FormData();
  const origName =
    originalBlob instanceof File && originalBlob.name ? originalBlob.name : "original.wav";
  const corrExt = correctionBlob.type?.includes("webm") ? "webm" : "wav";
  const origMime = originalBlob.type?.split(";")[0]?.trim() || "audio/wav";
  const corrMime = correctionBlob.type?.split(";")[0]?.trim() || "audio/wav";
  const [origBytes, corrBytes] = await Promise.all([
    originalBlob.arrayBuffer(),
    correctionBlob.arrayBuffer(),
  ]);
  form.append("original_audio", new Blob([origBytes], { type: origMime }), origName);
  form.append("correction_audio", new Blob([corrBytes], { type: corrMime }), `correction.${corrExt}`);
  form.append("mistake_start_sec", String(startSec));
  form.append("mistake_end_sec", String(endSec));
  form.append("language", language);

  const res = await fetch(`${base}/correct-tts`, {
    method: "POST",
    headers: { "x-api-key": apiKey },
    body: form,
  });
  if (!res.ok) {
    const t = await res.text();
    let message = t || `Correction failed (${res.status})`;
    try {
      const parsed = JSON.parse(t);
      if (parsed.detail) {
        message = typeof parsed.detail === "string" ? parsed.detail : JSON.stringify(parsed.detail);
      }
    } catch {
      /* plain text body */
    }
    throw new Error(message);
  }
  return res.blob();
}
