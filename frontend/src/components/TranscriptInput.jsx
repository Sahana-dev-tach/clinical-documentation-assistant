import { Eraser } from "lucide-react";

import { MAX_SEGMENTS, toSourceSegments } from "../utils/transcript.js";
import { IconButton } from "./ui.jsx";

// The consultation transcript. Each non-empty line becomes one source segment that the
// draft and the safety checks cite, so one statement per line works best.
export default function TranscriptInput({ value, onChange, disabled, rows = 12 }) {
  const lines = toSourceSegments(value).length;
  return (
    <div className="transcript">
      <label className="field">
        Transcript
        <textarea
          rows={rows}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          placeholder={"Patient reports a dry cough for three days.\nNo fever.\nPlan to review in 2 weeks if the cough persists."}
          disabled={disabled}
          spellCheck
        />
      </label>
      <div className="transcript__footer">
        <span className={lines > MAX_SEGMENTS ? "field__error" : "text-muted"}>
          {lines} line{lines === 1 ? "" : "s"} · {value.length} characters
          {lines > MAX_SEGMENTS && ` (maximum ${MAX_SEGMENTS} lines)`}
        </span>
        <IconButton icon={Eraser} size="small" variant="ghost" disabled={disabled || value === ""} onClick={() => onChange("")}>
          Clear
        </IconButton>
      </div>
      <p className="hint">Synthetic data only. Write one statement per line; each line is cited as a source.</p>
    </div>
  );
}
