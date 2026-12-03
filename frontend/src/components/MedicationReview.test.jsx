import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { fieldLabel } from "../utils/workflowText.js";
import {
  AMOXICILLIN_CHANGE,
  ALLERGY_CONFLICT_FINDING,
  FREQUENCY_BLOCK,
  RECORD,
  medicationView,
  noteView,
} from "../test/fixtures.js";
import NoteReview from "./NoteReview.jsx";

function renderReview(view, onResume = vi.fn().mockResolvedValue(null)) {
  render(<NoteReview view={view} busy={false} onResume={onResume} record={RECORD} />);
  return onResume;
}

const medicationSection = () => within(screen.getByRole("region", { name: "Medication review" }));
const approveButton = () => screen.getByRole("button", { name: "Approve and save" });
const confirmNote = () => fireEvent.click(screen.getByRole("checkbox", { name: /reviewed the exact note content/ }));

describe("Medication review", () => {
  it("shows existing medications, the extracted prescription and missing details separately", () => {
    renderReview(medicationView());

    const section = medicationSection();
    expect(section.getByText(/does not issue, sign, or send a prescription/)).toBeTruthy();
    expect(section.getByText("Salbutamol")).toBeTruthy(); // current medication from the record
    expect(section.getByText("New prescription")).toBeTruthy();
    expect(section.getByText("Amoxicillin")).toBeTruthy();
    expect(section.getAllByText("Not stated").length).toBe(4); // strength, duration, start, end
    expect(section.getByText(/Start amoxicillin 500 mg oral/)).toBeTruthy();
    expect(section.getByText(/Drug interactions were not checked/)).toBeTruthy();
  });

  it("shows a possible allergy conflict with the reaction exactly as recorded", () => {
    renderReview(medicationView());

    const alert = medicationSection().getByRole("alert");
    expect(alert.textContent).toMatch(/Penicillin/);
    expect(alert.textContent).toMatch(/same drug class: penicillins/);
    expect(alert.textContent).toMatch(/Recorded reaction: Nausea/);
    expect(alert.textContent).toMatch(/does not show whether this is an immune-mediated allergy/);
  });

  it("approval waits for the item confirmation and the acknowledgement, then sends both", () => {
    const onResume = renderReview(medicationView());
    confirmNote();
    expect(approveButton().disabled).toBe(true);

    fireEvent.click(medicationSection().getByRole("checkbox", { name: "I confirm this new prescription." }));
    expect(approveButton().disabled).toBe(true); // the allergy finding is not yet ticked
    fireEvent.click(medicationSection().getByRole("checkbox", { name: "I have checked this" }));
    fireEvent.click(approveButton());

    expect(onResume).toHaveBeenCalledWith({
      action: "approve",
      review_confirmed: true,
      acknowledged_finding_ids: [],
      medications_confirmed: true,
      acknowledged_medication_finding_ids: [ALLERGY_CONFLICT_FINDING.id],
    });
  });

  it("a blocked medication cannot be confirmed and stops approval", () => {
    renderReview(medicationView({
      medication_changes: [{ ...AMOXICILLIN_CHANGE, frequency: null }],
      medication_report: { decision: "block", findings: [FREQUENCY_BLOCK] },
      medication_conflicts: [],
    }));
    confirmNote();

    expect(approveButton().disabled).toBe(true);
    expect(screen.getByText("Fix or reject the blocked medication items before approving.")).toBeTruthy();
    expect(medicationSection().queryByRole("checkbox", { name: /I confirm/ })).toBeNull();
    expect(medicationSection().getByText(/Fix this item \(Edit\) or remove it \(Reject\)/)).toBeTruthy();
  });

  it("editing an item sends it back for re-checking as clinician-authored", () => {
    const onResume = renderReview(medicationView());
    fireEvent.click(medicationSection().getByRole("button", { name: /Edit/ }));
    fireEvent.change(screen.getByLabelText("Duration"), { target: { value: "5 days" } });
    fireEvent.change(screen.getByLabelText("Route"), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: "Save and re-check" }));

    expect(onResume).toHaveBeenCalledWith({
      action: "edit",
      medication_changes: [{ ...AMOXICILLIN_CHANGE, duration: "5 days", route: null, provenance: "clinician_authored" }],
    });
  });

  it("rejecting an item asks first, then removes it", () => {
    const onResume = renderReview(medicationView());
    fireEvent.click(medicationSection().getByRole("button", { name: /Reject/ }));
    expect(onResume).not.toHaveBeenCalled();
    fireEvent.click(medicationSection().getByRole("button", { name: "Remove it" }));

    expect(onResume).toHaveBeenCalledWith({ action: "edit", medication_changes: [] });
  });

  it("without medication changes the note approval is unchanged", () => {
    const onResume = renderReview(noteView());
    expect(medicationSection().getByText(/No medication was started, changed, or stopped/)).toBeTruthy();
    confirmNote();
    fireEvent.click(approveButton());
    expect(onResume).toHaveBeenCalledWith({ action: "approve", review_confirmed: true, acknowledged_finding_ids: [] });
  });

  it("reports saved medication changes only when the backend confirmed them", () => {
    const { unmount } = render(
      <NoteReview busy={false} onResume={vi.fn()} view={noteView({
        status: "saved", note_id: "note-1", version: 1, medication_status: "saved",
        medication_result: { created_medication_ids: ["m1"], ended_medication_ids: [] },
      })} />,
    );
    expect(screen.getByText("Medication changes saved")).toBeTruthy();
    expect(screen.getByText(/No prescription was issued or sent/)).toBeTruthy();
    unmount();

    render(
      <NoteReview busy={false} onResume={vi.fn()} view={noteView({
        status: "saved", note_id: "note-1", version: 1, medication_status: "save_unconfirmed",
        medication_error_code: "save_outcome_unknown",
      })} />,
    );
    expect(screen.getByText("Medication changes not confirmed")).toBeTruthy();
    expect(screen.queryByText("Medication changes saved")).toBeNull();
  });

  it("labels medication finding paths readably", () => {
    expect(fieldLabel("medication_changes[0].frequency")).toBe("Medication 1 · frequency");
    expect(fieldLabel("medication_changes[1].allergy.record.allergies.0")).toBe("Medication 2 · allergy check");
    expect(fieldLabel("medication_changes")).toBe("Medications");
  });
});
