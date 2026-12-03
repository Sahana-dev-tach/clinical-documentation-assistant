import { useEffect, useState } from "react";

import { ApiError, getWorkflow, resumeWorkflow } from "../services/api.js";
import { clearThreadId, loadThreadId, saveThreadId } from "../services/threadStore.js";

// One LangGraph workflow (note or follow-up) for one consultation.
//
// The backend pauses the workflow at doctor review and returns its thread_id. We keep
// that id (in memory and in sessionStorage) and send every doctor decision to
// POST /api/workflows/{thread_id}/resume, which continues the same paused workflow.
export function useWorkflow(consultationId, workflowType) {
  const [view, setView] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  // Machine-readable reason for the last error, e.g. "note_locked" (null if none).
  const [errorCode, setErrorCode] = useState(null);

  // After a page refresh, reload a workflow this tab started earlier.
  useEffect(() => {
    setView(null);
    setError(null);
    setErrorCode(null);
    const threadId = loadThreadId(consultationId, workflowType);
    if (!threadId) return undefined;

    let cancelled = false;
    setBusy(true);
    getWorkflow(threadId)
      .then((restored) => {
        if (!cancelled) setView(restored);
      })
      .catch(() => {
        clearThreadId(consultationId, workflowType);
        if (!cancelled) {
          setError("The previous workflow is no longer available (the backend may have restarted).");
        }
      })
      .finally(() => {
        if (!cancelled) setBusy(false);
      });
    return () => {
      cancelled = true;
    };
  }, [consultationId, workflowType]);

  // Runs one backend call and stores the workflow view it returns. Returns the new
  // view, or null if the call failed (the error message is then in `error`).
  async function run(call) {
    setBusy(true);
    setError(null);
    setErrorCode(null);
    try {
      const next = await call();
      saveThreadId(consultationId, workflowType, next.thread_id);
      setView(next);
      return next;
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong. Please try again.");
      setErrorCode(err instanceof ApiError ? (err.detail?.code ?? err.code ?? null) : null);
      return null;
    } finally {
      setBusy(false);
    }
  }

  return {
    view,
    busy,
    error,
    errorCode,
    start: (startCall) => run(startCall),
    resume: (decision) => run(() => resumeWorkflow(view.thread_id, decision)),
    refresh: () => run(() => getWorkflow(view.thread_id)),
    reset: () => {
      clearThreadId(consultationId, workflowType);
      setView(null);
      setError(null);
      setErrorCode(null);
    },
  };
}
