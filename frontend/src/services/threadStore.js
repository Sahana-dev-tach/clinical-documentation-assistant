// Remembers workflow thread IDs so a paused workflow can be reloaded with
// GET /api/workflows/{thread_id} after a page refresh.
//
// Only the opaque thread ID is stored, in sessionStorage (cleared when the tab closes).
// Transcripts, drafts, and patient details are never stored in the browser.

function key(consultationId, workflowType) {
  return `workflow:${workflowType}:${consultationId}`;
}

export function saveThreadId(consultationId, workflowType, threadId) {
  sessionStorage.setItem(key(consultationId, workflowType), threadId);
}

export function loadThreadId(consultationId, workflowType) {
  return sessionStorage.getItem(key(consultationId, workflowType));
}

export function clearThreadId(consultationId, workflowType) {
  sessionStorage.removeItem(key(consultationId, workflowType));
}
