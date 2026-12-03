import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "../services/api.js";
import { CONSULTATION, RECORD, pendingFollowUp } from "../test/fixtures.js";
import PendingFollowUpsPage, { formatTimeframe } from "./PendingFollowUpsPage.jsx";

vi.mock("../services/api.js", async (importOriginal) => ({
  ...(await importOriginal()),
  listPendingFollowUps: vi.fn(),
  getPatientRecord: vi.fn(),
}));

const OTHER_CONSULTATION = {
  ...CONSULTATION,
  consultation_id: "55555555-5555-4555-8555-555555555555",
  patient: { ...CONSULTATION.patient, id: "p-2", reference_code: "SYNTHETIC-DEMO-002", given_name: "Sample" },
};
const FIRST = pendingFollowUp();
const SECOND_SAME_PATIENT = pendingFollowUp({
  follow_up_request_id: "66666666-6666-4666-8666-666666666666",
  follow_up_type: "blood test review",
  clinical_reason: "Review blood results",
  requested_interval_value: 1,
  requested_interval_unit: "weeks",
});
const OTHER_PATIENT = pendingFollowUp({
  follow_up_request_id: "77777777-7777-4777-8777-777777777777",
  clinical_reason: "Review knee pain",
  consultation: OTHER_CONSULTATION,
});

const list = () => within(screen.getByRole("list", { name: "Pending follow-up requests" }));
const renderPage = (props = {}) =>
  render(<PendingFollowUpsPage onBack={vi.fn()} onOpenConsultation={vi.fn()} {...props} />);

beforeEach(() => {
  vi.clearAllMocks();
  api.getPatientRecord.mockResolvedValue(RECORD);
});

describe("PendingFollowUpsPage", () => {
  it("lists multiple pending requests from the backend", async () => {
    api.listPendingFollowUps.mockResolvedValue([FIRST, SECOND_SAME_PATIENT, OTHER_PATIENT]);
    renderPage();

    await screen.findByRole("list", { name: "Pending follow-up requests" });
    expect(list().getAllByRole("button")).toHaveLength(3);
    expect(screen.getByText("3 requests · 2 patients")).toBeTruthy();
    expect(list().getAllByText("Pending scheduling")).toHaveLength(3);
    expect(list().getByText("Review knee pain")).toBeTruthy();
  });

  it("shows each request for the same patient separately", async () => {
    api.listPendingFollowUps.mockResolvedValue([FIRST, SECOND_SAME_PATIENT]);
    renderPage();

    await screen.findByRole("list", { name: "Pending follow-up requests" });
    expect(list().getAllByText("Fictional Demo Patient")).toHaveLength(2);
    expect(list().getByText("Review cough in 2 weeks if it persists")).toBeTruthy();
    expect(list().getByText("Review blood results")).toBeTruthy();
    expect(screen.getByText("2 requests · 1 patient")).toBeTruthy();
  });

  it("handles a single pending request", async () => {
    api.listPendingFollowUps.mockResolvedValue([FIRST]);
    renderPage();

    expect(await screen.findByText("1 request · 1 patient")).toBeTruthy();
    expect(list().getAllByRole("button")).toHaveLength(1);
  });

  it("shows an empty state when nothing is pending", async () => {
    api.listPendingFollowUps.mockResolvedValue([]);
    renderPage();

    expect(await screen.findByText("No follow-ups pending scheduling")).toBeTruthy();
    expect(screen.queryByRole("list", { name: "Pending follow-up requests" })).toBeNull();
  });

  it("shows a loading state until the list arrives", async () => {
    let resolve;
    api.listPendingFollowUps.mockReturnValue(new Promise((r) => { resolve = r; }));
    renderPage();

    expect(screen.getByText("Loading pending follow-ups...")).toBeTruthy();
    resolve([FIRST]);
    expect(await screen.findByText("1 request · 1 patient")).toBeTruthy();
  });

  it("shows the error with a retry", async () => {
    api.listPendingFollowUps.mockRejectedValueOnce(new api.ApiError("Follow-up requests are unavailable."));
    api.listPendingFollowUps.mockResolvedValueOnce([FIRST]);
    renderPage();

    expect(await screen.findByText("Follow-up requests are unavailable.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("1 request · 1 patient")).toBeTruthy();
  });

  it("shows a request's details with its patient, consultation and record", async () => {
    const onOpenConsultation = vi.fn();
    api.listPendingFollowUps.mockResolvedValue([FIRST, OTHER_PATIENT]);
    renderPage({ onOpenConsultation });

    await screen.findByRole("list", { name: "Pending follow-up requests" });
    expect(screen.getByText("No request selected")).toBeTruthy();
    fireEvent.click(list().getByText("Review knee pain"));

    const details = within(screen.getByRole("region", { name: "Follow-up request details" }));
    expect(details.getByText("Review knee pain")).toBeTruthy();
    expect(details.getByText("2 weeks")).toBeTruthy();
    expect(details.getByText(OTHER_PATIENT.follow_up_request_id)).toBeTruthy();
    expect(details.getByText(OTHER_CONSULTATION.consultation_id)).toBeTruthy();
    expect(details.getByText(/not a confirmed appointment/)).toBeTruthy();

    const patient = within(screen.getByRole("region", { name: "Patient and consultation" }));
    expect(patient.getByText("Sample Demo Patient")).toBeTruthy();
    expect(patient.getByText("p-2")).toBeTruthy();

    expect(await screen.findByText("Penicillin")).toBeTruthy();
    expect(api.getPatientRecord).toHaveBeenCalledWith(OTHER_CONSULTATION.consultation_id, "p-2");

    fireEvent.click(patient.getByRole("button", { name: "Open consultation workspace" }));
    expect(onOpenConsultation).toHaveBeenCalledWith(OTHER_CONSULTATION);
  });

  it("offers no way to schedule or confirm a request", async () => {
    api.listPendingFollowUps.mockResolvedValue([FIRST]);
    renderPage();

    await screen.findByRole("list", { name: "Pending follow-up requests" });
    fireEvent.click(list().getByText("Fictional Demo Patient"));
    expect(screen.queryByRole("button", { name: /schedule|confirm|book/i })).toBeNull();
  });

  it("returns to the dashboard", async () => {
    const onBack = vi.fn();
    api.listPendingFollowUps.mockResolvedValue([]);
    renderPage({ onBack });

    fireEvent.click(await screen.findByRole("button", { name: "Back to dashboard" }));
    expect(onBack).toHaveBeenCalled();
  });
});

describe("formatTimeframe", () => {
  it("uses the singular for one unit and says when nothing is recorded", () => {
    expect(formatTimeframe(1, "weeks")).toBe("1 week");
    expect(formatTimeframe(3, "months")).toBe("3 months");
    expect(formatTimeframe(null, null)).toBe("Not recorded");
  });
});
