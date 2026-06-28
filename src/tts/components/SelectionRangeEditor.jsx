import { useEffect, useState } from "react";
import {
  clampSelectionRange,
  formatTimePrecise,
  parseTimePrecise,
} from "../utils/waveform.js";

export default function SelectionRangeEditor({
  selection,
  duration,
  onChange,
  onClear,
}) {
  const [startText, setStartText] = useState("");
  const [endText, setEndText] = useState("");
  const [startError, setStartError] = useState(false);
  const [endError, setEndError] = useState(false);

  useEffect(() => {
    if (!selection) return;
    setStartText(formatTimePrecise(selection.startSec));
    setEndText(formatTimePrecise(selection.endSec));
    setStartError(false);
    setEndError(false);
  }, [selection?.startSec, selection?.endSec]);

  if (!selection || selection.endSec <= selection.startSec) return null;

  const spanSec = selection.endSec - selection.startSec;

  const commitField = (field) => {
    if (!duration || duration <= 0) return;

    const parsedStart = parseTimePrecise(
      field === "start" ? startText : formatTimePrecise(selection.startSec)
    );
    const parsedEnd = parseTimePrecise(
      field === "end" ? endText : formatTimePrecise(selection.endSec)
    );

    if (field === "start" && !Number.isFinite(parsedStart)) {
      setStartError(true);
      return;
    }
    if (field === "end" && !Number.isFinite(parsedEnd)) {
      setEndError(true);
      return;
    }

    setStartError(false);
    setEndError(false);

    const next = clampSelectionRange(
      field === "start" ? parsedStart : selection.startSec,
      field === "end" ? parsedEnd : selection.endSec,
      duration
    );
    setStartText(formatTimePrecise(next.startSec));
    setEndText(formatTimePrecise(next.endSec));
    onChange?.(next);
  };

  return (
    <span className="studio-audio-edit-hint-actions">
      <span className="studio-audio-edit-range">
        <input
          type="text"
          className={`studio-audio-edit-time-input${startError ? " is-invalid" : ""}`}
          value={startText}
          onChange={(e) => {
            setStartText(e.target.value);
            setStartError(false);
          }}
          onBlur={() => commitField("start")}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              commitField("start");
              e.currentTarget.blur();
            }
          }}
          aria-label="Selection start time"
          spellCheck={false}
        />
        <span aria-hidden> – </span>
        <input
          type="text"
          className={`studio-audio-edit-time-input${endError ? " is-invalid" : ""}`}
          value={endText}
          onChange={(e) => {
            setEndText(e.target.value);
            setEndError(false);
          }}
          onBlur={() => commitField("end")}
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              commitField("end");
              e.currentTarget.blur();
            }
          }}
          aria-label="Selection end time"
          spellCheck={false}
        />
        <span className="studio-audio-edit-duration">
          {" "}
          ({formatTimePrecise(spanSec)} selected)
        </span>
      </span>
      <button type="button" className="studio-audio-edit-clear" onClick={onClear}>
        Clear
      </button>
    </span>
  );
}
