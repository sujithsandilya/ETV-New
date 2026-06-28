const DEFAULT_MS = 20_000;

/**
 * fetch() that rejects if the server does not respond in time.
 * @param {string} url
 * @param {RequestInit} [options]
 * @param {number} [timeoutMs]
 */
export async function fetchWithTimeout(url, options = {}, timeoutMs = DEFAULT_MS) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } catch (err) {
    if (err?.name === "AbortError") {
      throw new Error(
        "Request timed out. Ensure the ASR API is running on port 8000: " +
          "cd ETV/back_end && uvicorn main:app --reload --host 127.0.0.1 --port 8000. " +
          "Then restart npm run dev."
      );
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}
