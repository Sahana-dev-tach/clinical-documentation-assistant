import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "../services/api.js";
import { saveThreadId } from "../services/threadStore.js";
import { CONSULTATION, CONTENT, noteView, RECORD } from "../test/fixtures.js";
import ConsultationPage from "./ConsultationPage.jsx";

vi.mock("../services/api.js", async (importOriginal) => ({
  ...(await importOriginal()),
  startNoteWorkflow: vi.fn(),
  resumeWorkflow: vi.fn(),
  getWorkflow: vi.fn(),
  getPatientRecord: vi.fn(),
  recordFollowUpNotNeeded: vi.fn(),
}));

function Page() {
  const [transcript, setTranscript] = useState("");
  return <ConsultationPage consultation={CONSULTATION} transcript={transcript} onTranscriptChange={setTranscript} />;
}

beforeEach(() => api.getPatientRecord.mockResolvedValue(RECORD));

describe("ConsultationPage", () => {
  it("shows the patient's recorded context next to the transcript", async () => {
    render(<Page />);

    expect(await screen.findByText("Penicillin")).toBeTruthy();
    expect(api.getPatientRecord).toHaveBeenCalledWith(CONSULTATION.consultation_id, CONSULTATION.patient.id);
  });

  it("sends the transcript to the note workflow and resumes the same thread on approval", async () => {
    api.startNoteWorkflow.mockResolvedValue(noteView());
    api.resumeWorkflow.mockResolvedValue(noteView({ status: "saved", note_id: "note-1", version: 1 }));
    render(<Page />);

    fireEvent.change(screen.getByLabelText("Transcript"), {
      target: { value: "Patient reports a dry cough for three days.\n\nPlan to review in 2 weeks." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Generate draft note" }));

    expect(await screen.findByText("Passed checks")).toBeTruthy();
    expect(api.startNoteWorkflow).toHaveBeenCalledWith(CONSULTATION.consultation_id, {
      patientId: CONSULTATION.patient.id,
      sourceSegments: [
        { id: "s1", text: "Patient reports a dry cough for three days." },
        { id: "s2", text: "Plan to review in 2 weeks." },
      ],
    });

    fireEvent.click(screen.getByRole("checkbox", { name: /reviewed the exact note content/ }));
    fireEvent.click(screen.getByRole("button", { name: "Approve and save" }));

    expect(await screen.findByText("Note approved and saved")).toBeTruthy();
    expect(api.resumeWorkflow).toHaveBeenCalledWith("thread-note-1", {
      action: "approve",
      review_confirmed: true,
      acknowledged_finding_ids: [],
    });
  });

  it("does not call the backend without a transcript", () => {
    render(<Page />);

    fireEvent.click(screen.getByRole("button", { name: "Generate draft note" }));

    expect(screen.getByText("Enter the consultation transcript first.")).toBeTruthy();
    expect(api.startNoteWorkflow).not.toHaveBeenCalled();
  });

  it("shows backend errors", async () => {
    api.startNoteWorkflow.mockRejectedValue(new api.ApiError("Could not reach the backend. Is it running?"));
    render(<Page />);

    fireEvent.change(screen.getByLabelText("Transcript"), { target: { value: "Synthetic line." } });
    fireEvent.click(screen.getByRole("button", { name: "Generate draft note" }));

    expect(await screen.findByText("Could not reach the backend. Is it running?")).toBeTruthy();
  });

  it("restores a paused workflow from its saved thread id after a reload", async () => {
    saveThreadId(CONSULTATION.consultation_id, "note", "thread-note-1");
    api.getWorkflow.mockResolvedValue(noteView());
    render(<Page />);

    expect(await screen.findByText("Passed checks")).toBeTruthy();
    expect(api.getWorkflow).toHaveBeenCalledWith("thread-note-1");
    // Only the thread id is kept in the browser; no transcript or draft.
    expect(Object.values(sessionStorage)).toEqual(["thread-note-1"]);
  });

  it("shows a signed consultation as locked, with no way to draft a new note", async () => {
    render(<ConsultationPage consultation={{ ...CONSULTATION, saved_note_count: 1 }} transcript="" onTranscriptChange={vi.fn()} />);

    expect(screen.getByText("Note signed and locked")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Generate draft note" })).toBeNull();
    expect(screen.queryByLabelText("Transcript")).toBeNull();
    expect(api.startNoteWorkflow).not.toHaveBeenCalled();
  });

  it("locks the page after the note is saved: no 'Start a new note'", async () => {
    saveThreadId(CONSULTATION.consultation_id, "note", "thread-note-1");
    api.getWorkflow.mockResolvedValue(noteView({ status: "saved", note_id: "note-1", version: 1 }));
    render(<Page />);

    expect(await screen.findByText("Note approved and saved")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Start a new note" })).toBeNull();
  });

  it("switches to the locked view when the backend refuses a new draft", async () => {
    api.startNoteWorkflow.mockRejectedValue(
      new api.ApiError("This consultation already has a signed clinical note.", {
        status: 409,
        detail: { code: "note_locked", message: "This consultation already has a signed clinical note." },
      }),
    );
    render(<Page />);

    fireEvent.change(screen.getByLabelText("Transcript"), { target: { value: "Synthetic line." } });
    fireEvent.click(screen.getByRole("button", { name: "Generate draft note" }));

    expect(await screen.findByText("Note signed and locked")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Generate draft note" })).toBeNull();
  });

  describe("follow-up decision after signing", () => {
    const PLAN = "Review in 2 weeks if the cough persists.";
    const savedWithPlan = () =>
      noteView({ status: "saved", note_id: "note-1", version: 1, content: { ...CONTENT, follow_up_plan: PLAN } });

    function renderSaved(onCreateFollowUp = vi.fn()) {
      saveThreadId(CONSULTATION.consultation_id, "note", "thread-note-1");
      api.getWorkflow.mockResolvedValue(savedWithPlan());
      render(
        <ConsultationPage consultation={CONSULTATION} transcript="" onTranscriptChange={vi.fn()} onCreateFollowUp={onCreateFollowUp} />,
      );
    }

    it("asks for a follow-up request or a reason when the signed note has a plan", async () => {
      const onCreateFollowUp = vi.fn();
      renderSaved(onCreateFollowUp);

      expect(await screen.findByText("Follow-up action required")).toBeTruthy();
      expect(screen.getByText(PLAN)).toBeTruthy();
      fireEvent.click(screen.getByRole("button", { name: "Create follow-up request" }));
      expect(onCreateFollowUp).toHaveBeenCalledTimes(1);
    });

    it("records 'no request needed' only with a reason", async () => {
      api.recordFollowUpNotNeeded.mockResolvedValue({ status: "recorded" });
      renderSaved();

      const submit = await screen.findByRole("button", { name: "No request needed" });
      expect(submit.disabled).toBe(true);
      fireEvent.change(screen.getByLabelText(/no request needed because/i), { target: { value: "patient_declined" } });
      fireEvent.click(submit);

      expect(await screen.findByText("Decision recorded")).toBeTruthy();
      expect(api.recordFollowUpNotNeeded).toHaveBeenCalledWith(CONSULTATION.consultation_id, {
        patientId: CONSULTATION.patient.id,
        reason: "patient_declined",
      });
    });

    it("does not ask when the note has no follow-up plan", async () => {
      saveThreadId(CONSULTATION.consultation_id, "note", "thread-note-1");
      api.getWorkflow.mockResolvedValue(noteView({ status: "saved", note_id: "note-1", version: 1 }));
      render(<Page />);

      expect(await screen.findByText("Note approved and saved")).toBeTruthy();
      expect(screen.queryByText("Follow-up action required")).toBeNull();
    });

    it("asks again when a signed consultation is reopened with the follow-up still missing", () => {
      render(
        <ConsultationPage
          consultation={{ ...CONSULTATION, status: "completed", saved_note_count: 1, follow_up_missing: true }}
          transcript=""
          onTranscriptChange={vi.fn()}
          onCreateFollowUp={vi.fn()}
        />,
      );

      expect(screen.getByText("Note signed and locked")).toBeTruthy();
      expect(screen.getByText("Follow-up action required")).toBeTruthy();
    });
  });
});
