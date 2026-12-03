import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { BLOCK_FINDING, REVIEW_FINDING, noteView } from "../test/fixtures.js";
import NoteReview from "./NoteReview.jsx";

function renderReview(view, onResume = vi.fn().mockResolvedValue(null)) {
  render(<NoteReview view={view} busy={false} onResume={onResume} />);
  return onResume;
}

const approveButton = () => screen.getByRole("button", { name: "Approve and save" });
const confirmBox = () => screen.getByRole("checkbox", { name: /reviewed the exact note content/ });

describe("NoteReview", () => {
  it("shows the backend-rendered note content", () => {
    renderReview(noteView());

    expect(screen.getByText("Patient reports a dry cough for three days")).toBeTruthy();
    expect(screen.getAllByText("Not documented in this consultation.").length).toBe(8);
  });

  it("PASS: approval needs the doctor's confirmation and is never automatic", () => {
    const onResume = renderReview(noteView());

    expect(screen.getByText("Passed checks")).toBeTruthy();
    expect(approveButton().disabled).toBe(true);
    expect(onResume).not.toHaveBeenCalled();

    fireEvent.click(confirmBox());
    fireEvent.click(approveButton());

    expect(onResume).toHaveBeenCalledWith({
      action: "approve",
      review_confirmed: true,
      acknowledged_finding_ids: [],
    });
  });

  it("NEEDS_REVIEW: every finding must be acknowledged before approving", () => {
    const view = noteView({ report: { findings: [REVIEW_FINDING], decision: "needs_review" } });
    const onResume = renderReview(view);

    fireEvent.click(confirmBox());
    expect(approveButton().disabled).toBe(true);

    fireEvent.click(screen.getByRole("checkbox", { name: "I have checked this" }));
    fireEvent.click(approveButton());

    expect(onResume).toHaveBeenCalledWith({
      action: "approve",
      review_confirmed: true,
      acknowledged_finding_ids: [REVIEW_FINDING.id],
    });
  });

  it("BLOCK: a blocked workflow shows its findings and cannot be approved", () => {
    renderReview(noteView({ status: "blocked", report: { findings: [BLOCK_FINDING], decision: "block" } }));

    expect(screen.getByText("Stopped by safety checks")).toBeTruthy();
    expect(screen.getByText(BLOCK_FINDING.message)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Approve and save" })).toBeNull();
  });

  it("rejects the draft", () => {
    const onResume = renderReview(noteView());

    fireEvent.click(screen.getByRole("button", { name: "Reject" }));

    expect(onResume).toHaveBeenCalledWith({ action: "reject" });
  });

  it("sends edits back for validation, marking changed statements as clinician-authored", () => {
    const onResume = renderReview(noteView());

    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByDisplayValue("Patient reports a dry cough for three days"), {
      target: { value: "Patient reports a dry cough for three days, worse at night" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Submit edits for validation" }));

    const decision = onResume.mock.calls[0][0];
    expect(decision.action).toBe("edit");
    const statement = decision.draft.history_of_presenting_complaint.statements[0];
    expect(statement.text).toBe("Patient reports a dry cough for three days, worse at night");
    expect(statement.provenance).toBe("clinician_authored");
    expect(statement.evidence).toEqual([
      { source_id: "s1", quote: "Patient reports a dry cough for three days" },
    ]);
    expect(decision.draft.assessment).toEqual({ status: "not_documented", statements: [] });
  });

  it("shows citations read-only: the editor cannot change or invent them", () => {
    const onResume = renderReview(noteView());

    fireEvent.click(screen.getByText("Sources (1)"));
    expect(screen.getAllByText(/“Patient reports a dry cough for three days”/).length).toBe(1);

    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    // The quote is displayed, but no form field holds it.
    expect(screen.getByText(/“Patient reports a dry cough for three days”/)).toBeTruthy();
    const fieldValues = [...document.querySelectorAll("input, textarea")].map((el) => el.value);
    expect(fieldValues).toEqual(["Patient reports a dry cough for three days"]); // statement text only

    // A statement the doctor adds has no citation.
    fireEvent.click(screen.getAllByRole("button", { name: "Add statement" })[6]); // assessment
    fireEvent.change(document.querySelectorAll("textarea")[1], { target: { value: "Likely viral" } });
    fireEvent.change(screen.getAllByRole("combobox")[6], { target: { value: "documented" } });
    fireEvent.click(screen.getByRole("button", { name: "Submit edits for validation" }));

    const { draft } = onResume.mock.calls[0][0];
    expect(draft.assessment.statements).toEqual([
      { kind: "text", provenance: "clinician_authored", text: "Likely viral", evidence: [] },
    ]);
    expect(draft.history_of_presenting_complaint).toEqual(noteView().draft.history_of_presenting_complaint);
  });

  it("stays in the editor when the backend refuses the edited structure", async () => {
    const onResume = vi.fn().mockResolvedValue(noteView({ refusal_code: "INVALID_EDIT" }));
    renderReview(noteView(), onResume);

    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.click(screen.getByRole("button", { name: "Submit edits for validation" }));

    expect(await screen.findByRole("button", { name: "Submit edits for validation" })).toBeTruthy();
  });

  it("explains why the backend refused a decision", () => {
    renderReview(noteView({ refusal_code: "ACKNOWLEDGEMENT_MISMATCH" }));

    expect(screen.getByText(/Acknowledge every finding that needs review/)).toBeTruthy();
  });

  it("shows the saved note and failure states from the backend", () => {
    renderReview(noteView({ status: "saved", note_id: "note-1", version: 1 }));
    expect(screen.getByText(/Saved through the MCP server as note note-1, version 1/)).toBeTruthy();
  });

  it("shows a clear message when generation failed", () => {
    renderReview(noteView({ status: "failed", error_code: "generation_timeout" }));
    expect(screen.getByText(/Note generation timed out/)).toBeTruthy();
  });
});
