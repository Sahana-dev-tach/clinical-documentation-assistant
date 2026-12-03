import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";

import * as api from "../services/api.js";
import { CONSULTATION, followUpView, REVIEW_FINDING } from "../test/fixtures.js";
import FollowUpPage from "./FollowUpPage.jsx";

vi.mock("../services/api.js", async (importOriginal) => ({
  ...(await importOriginal()),
  startFollowUpWorkflow: vi.fn(),
  resumeWorkflow: vi.fn(),
  getWorkflow: vi.fn(),
}));

const TRANSCRIPT = "Patient reports a dry cough.\nPlan to review in 2 weeks if the cough persists.";
const BOOKED_WORDING = /appointment (is )?(booked|confirmed)/i;

function Page() {
  const [transcript, setTranscript] = useState(TRANSCRIPT);
  return <FollowUpPage consultation={CONSULTATION} transcript={transcript} onTranscriptChange={setTranscript} />;
}

function fillForm({ quote = "review in 2 weeks" } = {}) {
  fireEvent.change(screen.getByLabelText("Follow-up type"), { target: { value: "Cough review" } });
  fireEvent.change(screen.getByLabelText("Requested interval"), { target: { value: "2" } });
  fireEvent.change(screen.getByLabelText("Patient response"), { target: { value: "accepted" } });
  fireEvent.change(screen.getByLabelText("Clinical reason"), { target: { value: "Review cough" } });
  fireEvent.change(screen.getByLabelText(/Supporting quote/), { target: { value: quote } });
}

describe("FollowUpPage", () => {
  it("submits clinician-entered details to the follow-up workflow", async () => {
    api.startFollowUpWorkflow.mockResolvedValue(followUpView());
    render(<Page />);

    fillForm();
    fireEvent.click(screen.getByRole("button", { name: "Check follow-up request" }));

    expect(await screen.findByText("Passed checks")).toBeTruthy();
    expect(api.startFollowUpWorkflow).toHaveBeenCalledWith(CONSULTATION.consultation_id, {
      patientId: CONSULTATION.patient.id,
      sourceSegments: [
        { id: "s1", text: "Patient reports a dry cough." },
        { id: "s2", text: "Plan to review in 2 weeks if the cough persists." },
      ],
      followUp: {
        follow_up_type: "Cough review",
        requested_interval_value: 2,
        requested_interval_unit: "weeks",
        clinical_reason: "Review cough",
        patient_response: "accepted",
        provenance: "clinician_authored",
        evidence: [{ source_id: "s2", quote: "review in 2 weeks" }],
      },
    });
  });

  it("refuses a supporting quote that is not in the transcript", () => {
    render(<Page />);

    fillForm({ quote: "review in 6 weeks" });
    fireEvent.click(screen.getByRole("button", { name: "Check follow-up request" }));

    expect(screen.getByText(/must be copied exactly from the transcript/)).toBeTruthy();
    expect(api.startFollowUpWorkflow).not.toHaveBeenCalled();
  });

  it("needs acknowledgement and approval, then shows the backend's request status", async () => {
    const review = followUpView({ report: { findings: [REVIEW_FINDING], decision: "needs_review" } });
    api.startFollowUpWorkflow.mockResolvedValue(review);
    api.resumeWorkflow.mockResolvedValue(followUpView({
      status: "saved",
      follow_up_request_id: "request-1",
      follow_up_request_status: "pending_scheduling",
    }));
    render(<Page />);

    fillForm();
    fireEvent.click(screen.getByRole("button", { name: "Check follow-up request" }));
    fireEvent.click(await screen.findByRole("checkbox", { name: /reviewed this follow-up request/ }));
    const approve = screen.getByRole("button", { name: "Approve and save" });
    expect(approve.disabled).toBe(true);

    fireEvent.click(screen.getByRole("checkbox", { name: "I have checked this" }));
    fireEvent.click(approve);

    expect(await screen.findByText("pending scheduling")).toBeTruthy();
    expect(document.body.textContent).toMatch(/Request status: pending scheduling/);
    expect(screen.getByText("Request created").className).toMatch(/steps__item--current|steps__item--done/);
    expect(screen.getByText("Doctor approval").className).toMatch(/steps__item--done/);
    expect(api.resumeWorkflow).toHaveBeenCalledWith("thread-follow-up-1", {
      action: "approve",
      review_confirmed: true,
      acknowledged_finding_ids: [REVIEW_FINDING.id],
    });
    expect(document.body.textContent).toMatch(/not an appointment/);
    expect(document.body.textContent).not.toMatch(BOOKED_WORDING);
  });

  it("does not invent a status the backend did not report", async () => {
    api.startFollowUpWorkflow.mockResolvedValue(followUpView({
      status: "saved", follow_up_request_id: "request-9", follow_up_request_status: null,
    }));
    render(<Page />);

    fillForm();
    fireEvent.click(screen.getByRole("button", { name: "Check follow-up request" }));

    expect(await screen.findByText(/did not report the request status/)).toBeTruthy();
    expect(document.body.textContent).not.toMatch(BOOKED_WORDING);
  });

  it("rejects a request", async () => {
    api.startFollowUpWorkflow.mockResolvedValue(followUpView());
    api.resumeWorkflow.mockResolvedValue(followUpView({ status: "rejected" }));
    render(<Page />);

    fillForm();
    fireEvent.click(screen.getByRole("button", { name: "Check follow-up request" }));
    fireEvent.click(await screen.findByRole("button", { name: "Reject" }));

    expect(await screen.findByText(/Nothing was approved or saved/)).toBeTruthy();
    expect(screen.getByText("Rejected by doctor")).toBeTruthy();
    expect(api.resumeWorkflow).toHaveBeenCalledWith("thread-follow-up-1", { action: "reject" });
  });

  it("shows a blocked request without an approve button", async () => {
    api.startFollowUpWorkflow.mockResolvedValue(followUpView({
      status: "blocked",
      report: {
        decision: "block",
        findings: [{
          id: "f1", code: "FOLLOW_UP_REPRESENTED_AS_BOOKED", severity: "block",
          field_path: "follow_up.clinical_reason",
          message: "A follow-up request must not be described as a booked or confirmed appointment.",
        }],
      },
    }));
    render(<Page />);

    fillForm();
    fireEvent.click(screen.getByRole("button", { name: "Check follow-up request" }));

    expect(await screen.findByText("Stopped by safety checks")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Approve and save" })).toBeNull();
  });
});
