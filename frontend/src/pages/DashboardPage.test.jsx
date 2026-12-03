import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "../services/api.js";
import { CONSULTATION, RECORD, pendingFollowUp } from "../test/fixtures.js";
import DashboardPage, { mostRecent } from "./DashboardPage.jsx";

vi.mock("../services/api.js", async (importOriginal) => ({
  ...(await importOriginal()),
  listConsultations: vi.fn(),
  getPatientRecord: vi.fn(),
}));

// Two pending requests on one consultation: the dashboard counts requests, not consultations.
const FIRST = {
  ...CONSULTATION, saved_note_count: 2, latest_follow_up_status: "pending_scheduling",
  pending_follow_up_count: 2,
};
const OTHER = {
  ...CONSULTATION,
  status: "in_progress",
  consultation_id: "33333333-3333-4333-8333-333333333333",
  saved_note_count: 0,
  latest_follow_up_status: null,
  pending_follow_up_count: 0,
  patient: { ...CONSULTATION.patient, id: "p-2", reference_code: "SYNTHETIC-DEMO-002", given_name: "Sample", date_of_birth: null },
};

const patientsPanel = () => within(screen.getByRole("region", { name: "Patients" }));

beforeEach(() => api.getPatientRecord.mockResolvedValue(RECORD));

describe("DashboardPage", () => {
  it("shows summary counts from the backend's consultation list", async () => {
    api.listConsultations.mockResolvedValue([FIRST, OTHER]);
    render(<DashboardPage onOpenConsultation={vi.fn()} />);

    const summary = within(await screen.findByRole("region", { name: "Summary" }));
    expect(summary.getByText("Patients").previousSibling.textContent).toBe("2");
    expect(summary.getByText("Consultations").previousSibling.textContent).toBe("2");
    // FIRST has two (legacy) note versions but is one signed consultation.
    expect(summary.getByText("Signed notes").previousSibling.textContent).toBe("1");
    expect(summary.getByText("Follow-ups pending scheduling").previousSibling.textContent).toBe("2");
  });

  it("does not count a consultation whose latest request is no longer pending", async () => {
    const rejectedLatest = { ...OTHER, latest_follow_up_status: "rejected", pending_follow_up_count: 1 };
    api.listConsultations.mockResolvedValue([rejectedLatest]);
    render(<DashboardPage onOpenConsultation={vi.fn()} />);

    // One earlier request is still pending even though the newest one was rejected.
    const summary = within(await screen.findByRole("region", { name: "Summary" }));
    expect(summary.getByText("Follow-ups pending scheduling").previousSibling.textContent).toBe("1");
  });

  it("opens the pending follow-ups screen from the whole card", async () => {
    api.listConsultations.mockResolvedValue([FIRST, OTHER]);
    const onOpenPendingFollowUps = vi.fn();
    render(<DashboardPage onOpenConsultation={vi.fn()} onOpenPendingFollowUps={onOpenPendingFollowUps} />);

    const card = await screen.findByRole("button", { name: /2 Follow-ups pending scheduling\. View pending follow-ups/ });
    fireEvent.click(card);
    expect(onOpenPendingFollowUps).toHaveBeenCalledTimes(1);
  });

  it("shows the same number as the pending list it opens", async () => {
    // The backend builds both from the same query; mirror one list into dashboard rows.
    const items = [
      pendingFollowUp({ follow_up_request_id: "r1" }),
      pendingFollowUp({ follow_up_request_id: "r2" }),
      pendingFollowUp({ follow_up_request_id: "r3", consultation: OTHER }),
    ];
    const counts = items.reduce((map, item) => {
      const id = item.consultation.consultation_id;
      return { ...map, [id]: (map[id] ?? 0) + 1 };
    }, {});
    const rows = [FIRST, OTHER].map((row) => ({ ...row, pending_follow_up_count: counts[row.consultation_id] ?? 0 }));
    api.listConsultations.mockResolvedValue(rows);
    render(<DashboardPage onOpenConsultation={vi.fn()} onOpenPendingFollowUps={vi.fn()} />);

    const summary = within(await screen.findByRole("region", { name: "Summary" }));
    expect(summary.getByText("Follow-ups pending scheduling").previousSibling.textContent).toBe(String(items.length));
  });

  it("lists, searches, and selects patients, then opens a consultation", async () => {
    api.listConsultations.mockResolvedValue([FIRST, OTHER]);
    const onOpen = vi.fn();
    render(<DashboardPage onOpenConsultation={onOpen} />);

    await screen.findByRole("region", { name: "Patients" });
    expect(patientsPanel().getByText("Fictional Demo Patient")).toBeTruthy();
    expect(patientsPanel().getByText(/SYNTHETIC-DEMO-002 · DOB Not recorded/)).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Search by name or reference"), { target: { value: "002" } });
    expect(patientsPanel().queryByText("Fictional Demo Patient")).toBeNull();
    expect(patientsPanel().getByText("1 of 2 patients")).toBeTruthy();

    fireEvent.click(patientsPanel().getByText("Sample Demo Patient"));
    fireEvent.click(screen.getByRole("button", { name: "Open workspace" }));

    expect(onOpen).toHaveBeenCalledWith(OTHER);
  });

  it("shows the selected patient's record from the backend", async () => {
    api.listConsultations.mockResolvedValue([FIRST]);
    render(<DashboardPage onOpenConsultation={vi.fn()} />);

    await screen.findByRole("region", { name: "Patients" });
    fireEvent.click(patientsPanel().getByText("Fictional Demo Patient"));

    expect(await screen.findByText("Penicillin")).toBeTruthy();
    expect(screen.getByText("Salbutamol")).toBeTruthy();
    expect(screen.getByText("Asthma")).toBeTruthy();
    expect(api.getPatientRecord).toHaveBeenCalledWith(FIRST.consultation_id, FIRST.patient.id);
  });

  it("shows an error with a retry when the list cannot be loaded", async () => {
    api.listConsultations.mockRejectedValueOnce(new api.ApiError("Consultations are unavailable."));
    api.listConsultations.mockResolvedValueOnce([FIRST]);
    render(<DashboardPage onOpenConsultation={vi.fn()} />);

    expect(await screen.findByText("Consultations are unavailable.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findByRole("region", { name: "Patients" })).toBeTruthy();
  });

  it("explains an empty list without developer instructions", async () => {
    api.listConsultations.mockResolvedValue([]);
    render(<DashboardPage onOpenConsultation={vi.fn()} />);

    expect(await screen.findByText("No consultations assigned to you")).toBeTruthy();
    expect(screen.getByText("Consultations assigned to your account will appear here.")).toBeTruthy();
    expect(screen.queryByText(/seed_synthetic_patients/)).toBeNull();
  });

  it("shows one status badge per consultation", async () => {
    api.listConsultations.mockResolvedValue([FIRST, OTHER]);
    render(<DashboardPage onOpenConsultation={vi.fn()} />);

    const recent = within(await screen.findByRole("region", { name: "Recent consultations" }));
    expect(recent.getAllByText("Completed · note signed")).toHaveLength(1);
    expect(recent.getAllByText("In progress · note pending")).toHaveLength(1);
  });

  it("filters My patients by status, counting patients, and leaves Recent unfiltered", async () => {
    api.listConsultations.mockResolvedValue([FIRST, OTHER]);
    render(<DashboardPage onOpenConsultation={vi.fn()} />);

    const filters = within(await screen.findByRole("group", { name: "Filter patients by status" }));
    expect(filters.getByRole("button", { name: "All (2)" }).getAttribute("aria-pressed")).toBe("true");
    expect(filters.getByRole("button", { name: "Completed (1)" })).toBeTruthy();
    expect(filters.getByRole("button", { name: "Follow-up pending (1)" })).toBeTruthy();

    fireEvent.click(filters.getByRole("button", { name: "In progress (1)" }));

    expect(patientsPanel().getByText("Sample Demo Patient")).toBeTruthy();
    expect(patientsPanel().queryByText("Fictional Demo Patient")).toBeNull();
    expect(patientsPanel().getByText("1 of 2 patients")).toBeTruthy();
    // Recent consultations and the summary still show everything.
    const recent = within(screen.getByRole("region", { name: "Recent consultations" }));
    expect(recent.getByText("Completed · note signed")).toBeTruthy();
    const summary = within(screen.getByRole("region", { name: "Summary" }));
    expect(summary.getByText("Consultations").previousSibling.textContent).toBe("2");
  });

  it("combines the status filter with the search", async () => {
    api.listConsultations.mockResolvedValue([FIRST, OTHER]);
    render(<DashboardPage onOpenConsultation={vi.fn()} />);

    fireEvent.click(await screen.findByRole("button", { name: "Completed (1)" }));
    fireEvent.change(screen.getByRole("searchbox"), { target: { value: "Sample" } });

    expect(patientsPanel().getByText("No matching patients")).toBeTruthy();
  });

  it("shows an empty state when no patient matches the filter", async () => {
    api.listConsultations.mockResolvedValue([OTHER]);
    render(<DashboardPage onOpenConsultation={vi.fn()} />);

    fireEvent.click(await screen.findByRole("button", { name: "Completed (0)" }));

    expect(patientsPanel().getByText("No patients match this filter.")).toBeTruthy();
  });
});

describe("DashboardPage missing follow-ups", () => {
  const MISSING = { ...FIRST, latest_follow_up_status: null, pending_follow_up_count: 0, follow_up_missing: true };

  it("flags a missing follow-up, counts it, and filters to it from the summary card", async () => {
    api.listConsultations.mockResolvedValue([MISSING, OTHER]);
    render(<DashboardPage onOpenConsultation={vi.fn()} />);

    const summary = within(await screen.findByRole("region", { name: "Summary" }));
    expect(summary.getByText("Follow-ups missing").previousSibling.textContent).toBe("1");
    const recent = within(screen.getByRole("region", { name: "Recent consultations" }));
    expect(recent.getByText("Follow-up missing")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: /1 Follow-ups missing\. Show patients/ }));

    const filters = within(screen.getByRole("group", { name: "Filter patients by status" }));
    expect(filters.getByRole("button", { name: "Follow-up missing (1)" }).getAttribute("aria-pressed")).toBe("true");
    expect(patientsPanel().getByText("Fictional Demo Patient")).toBeTruthy();
    expect(patientsPanel().queryByText("Sample Demo Patient")).toBeNull();
  });
});

describe("mostRecent", () => {
  const row = (id, started, activity) => ({ consultation_id: id, started_at: started, last_activity_at: activity });

  it("orders by latest activity, not only the visit date, and keeps five", () => {
    const rows = [
      row("new-visit", "2026-02-20T09:00:00+00:00", "2026-02-20T09:00:00+00:00"),
      row("old-visit-just-signed", "2026-01-05T09:00:00+00:00", "2026-12-01T10:00:00+00:00"),
      ...["a", "b", "c", "d", "e"].map((id, i) => row(id, `2026-01-1${i}T09:00:00+00:00`, `2026-01-1${i}T09:00:00+00:00`)),
    ];

    expect(mostRecent(rows, 5).map((r) => r.consultation_id)).toEqual([
      "old-visit-just-signed", "new-visit", "e", "d", "c",
    ]);
  });
});
