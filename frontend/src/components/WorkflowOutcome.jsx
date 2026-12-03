import { errorText } from "../utils/workflowText.js";
import { FindingsList } from "./ReviewPanel.jsx";
import StatusMessage from "./StatusMessage.jsx";

// Messages for a workflow that has finished without being saved.
export default function WorkflowOutcome({ view }) {
  if (view.status === "blocked") {
    return (
      <>
        <StatusMessage tone="error" title="Stopped by safety checks">
          Blocking findings stopped this workflow. Nothing was approved or saved. Correct the
          source information and start a new workflow.
        </StatusMessage>
        {view.report && (
          <section className="card" aria-label="Blocking findings">
            <h3>Findings</h3>
            <FindingsList findings={view.report.findings ?? []} />
          </section>
        )}
      </>
    );
  }
  if (view.status === "rejected") {
    return (
      <StatusMessage tone="info" title="Rejected">
        You rejected this draft. Nothing was approved or saved.
      </StatusMessage>
    );
  }
  if (view.status === "save_unconfirmed") {
    return (
      <StatusMessage tone="warning" title="Save not confirmed">
        {errorText(view.error_code)}
      </StatusMessage>
    );
  }
  if (view.status === "failed") {
    return (
      <StatusMessage tone="error" title="Workflow stopped">
        {errorText(view.error_code)}
      </StatusMessage>
    );
  }
  return null;
}
