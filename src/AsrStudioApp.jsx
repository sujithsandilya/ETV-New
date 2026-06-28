import { useCallback, useEffect, useState } from "react";
import { Alert, Container } from "react-bootstrap";
import TranscribeTab from "./components/TranscribeTab.jsx";
import HistoryTab from "./components/HistoryTab.jsx";
import EtvLogo from "./components/EtvLogo.jsx";
import StudioIcon from "./components/StudioIcon.jsx";
import StudioBreadcrumb from "./components/StudioBreadcrumb.jsx";
import StudioProfileMenu from "./components/StudioProfileMenu.jsx";
import { StudioToastProvider } from "./components/StudioToast.jsx";
import { defaultApiBaseUrl, defaultApiAuthKey } from "./utils/config.js";
import { sanitizeUserMessage } from "./utils/apiError.js";
import { getAuthToken, getStoredUser } from "./utils/authSession.js";
import {
  deleteHistoryEntries,
  deleteHistoryEntry,
  fetchHistoryAudio,
  fetchHistoryList,
} from "./utils/historyApi.js";
export default function AsrStudioApp({ onSignOut, onBackToHub }) {
  const apiBaseUrl = defaultApiBaseUrl;
  const apiKey = defaultApiAuthKey;
  const accessToken = getAuthToken();
  const user = getStoredUser();
  const [activeKey, setActiveKey] = useState("transcribe");
  const [historyItems, setHistoryItems] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState("");
  const [historyEditLoadingId, setHistoryEditLoadingId] = useState(null);
  const [transcribeLoadRequest, setTranscribeLoadRequest] = useState(null);

  const displayName = user
    ? `${user.firstname || ""} ${user.lastname || ""}`.trim()
    : "";

  const loadHistory = useCallback(async () => {
    if (!accessToken) {
      setHistoryItems([]);
      return;
    }
    setHistoryLoading(true);
    setHistoryError("");
    try {
      const items = await fetchHistoryList(apiBaseUrl, accessToken);
      setHistoryItems(items);
    } catch (e) {
      setHistoryError(sanitizeUserMessage(e.message || e));
      setHistoryItems([]);
    } finally {
      setHistoryLoading(false);
    }
  }, [apiBaseUrl, accessToken]);

  useEffect(() => {
    loadHistory();
  }, [loadHistory]);

  useEffect(() => {
    if (activeKey === "history") loadHistory();
  }, [activeKey, loadHistory]);

  const deleteHistoryItem = async (id) => {
    setHistoryError("");
    try {
      await deleteHistoryEntry(apiBaseUrl, accessToken, id);
      await loadHistory();
    } catch (e) {
      setHistoryError(sanitizeUserMessage(e.message || e));
    }
  };

  const deleteHistoryItems = async (ids) => {
    setHistoryError("");
    try {
      await deleteHistoryEntries(apiBaseUrl, accessToken, ids);
      await loadHistory();
    } catch (e) {
      setHistoryError(sanitizeUserMessage(e.message || e));
    }
  };

  const handleEditHistoryItem = async (item) => {
    setHistoryEditLoadingId(item.id);
    setHistoryError("");
    try {
      const audioBlob = await fetchHistoryAudio(apiBaseUrl, accessToken, item.id);
      setTranscribeLoadRequest({
        token: Date.now(),
        transcriptText: sanitizeUserMessage(item.transcriptText || item.textPreview || ""),
        language: item.language || "English",
        validatorName: item.validatorName || "",
        audioFormat: item.audioFormat || "wav",
        mimeType: item.mimeType,
        fileName: item.fileName || "",
        audioBlob,
      });
      setActiveKey("transcribe");
    } catch (e) {
      setHistoryError(sanitizeUserMessage(e.message || e));
    } finally {
      setHistoryEditLoadingId(null);
    }
  };

  const welcomeTitle =
    activeKey === "history"
      ? "Your history"
      : displayName
        ? `Welcome, ${displayName}!`
        : "Welcome Validator!";

  return (
    <StudioToastProvider>
      <div className="app-studio">
        <div className="app-studio-bg" aria-hidden />
        <div className="app-studio-inner">
          <header className="studio-nav glass-nav">
            <Container fluid="lg" className="studio-nav-inner">
              <button
                type="button"
                className="studio-logo"
                onClick={() => setActiveKey("transcribe")}
                aria-label="Go to Transcribe"
              >
                <EtvLogo className="etv-logo-img--studio-nav" alt="ASR Studio" />
              </button>
              <div className="studio-nav-right">
                <nav className="studio-nav-links" aria-label="Primary">
                  <button
                    type="button"
                    className={`studio-nav-item${activeKey === "transcribe" ? " is-active" : ""}`}
                    onClick={() => setActiveKey("transcribe")}
                  >
                    <StudioIcon name="nav-transcribe" className="studio-nav-icon" size={18} alt="" />
                    Transcribe
                  </button>
                  <button
                    type="button"
                    className={`studio-nav-item${activeKey === "history" ? " is-active" : ""}`}
                    onClick={() => setActiveKey("history")}
                  >
                    <StudioIcon name="nav-history" className="studio-nav-icon" size={18} alt="" />
                    History
                  </button>
                </nav>
                <StudioProfileMenu user={user} displayName={displayName} onSignOut={onSignOut} />
              </div>
            </Container>
          </header>

          <main className="studio-main">
            <Container fluid="lg">
              <StudioBreadcrumb studioLabel="ASR" onHome={onBackToHub} />

              {!apiKey && (
                <Alert variant="warning" className="studio-alert mb-4">
                  Set <code>VITE_API_AUTH_KEY</code> in <code>.env.local</code> (must match backend{" "}
                  <code>API_AUTH_KEY</code> for Hindi/Telugu transcription).
                </Alert>
              )}

              <div
                className="studio-tab-panel"
                hidden={activeKey !== "transcribe"}
                aria-hidden={activeKey !== "transcribe"}
              >
                <TranscribeTab
                  apiBaseUrl={apiBaseUrl}
                  apiKey={apiKey}
                  accessToken={accessToken}
                  loadRequest={transcribeLoadRequest}
                  onLoadRequestConsumed={() => setTranscribeLoadRequest(null)}
                  onHistorySaved={loadHistory}
                />
              </div>
              <div
                className="history-section"
                hidden={activeKey !== "history"}
                aria-hidden={activeKey !== "history"}
              >
                <HistoryTab
                  apiBaseUrl={apiBaseUrl}
                  accessToken={accessToken}
                  historyItems={historyItems}
                  loading={historyLoading}
                  error={historyError}
                  editLoadingId={historyEditLoadingId}
                  onEditItem={handleEditHistoryItem}
                  onDeleteItem={deleteHistoryItem}
                  onDeleteItems={deleteHistoryItems}
                />
              </div>
            </Container>
          </main>
        </div>
      </div>
    </StudioToastProvider>
  );
}
