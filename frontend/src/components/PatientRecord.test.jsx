import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import * as api from "../services/api.js";
import { CONSULTATION, RECORD } from "../test/fixtures.js";
import PatientRecord from "./PatientRecord.jsx";

vi.mock("../services/api.js", async (importOriginal) => ({
  ...(await importOriginal()),
  getPatientRecord: vi.fn(),
}));

function withRecord(changes) {
  api.getPatientRecord.mockResolvedValue({ ...RECORD, ...changes });
  render(<PatientRecord consultation={CONSULTATION} />);
}

const empty = (status) => ({ information_status: status, items: [] });

describe("PatientRecord", () => {
  it("shows recorded allergies, medications, and history", async () => {
    withRecord({});

    expect(await screen.findByText("Penicillin")).toBeTruthy();
    expect(screen.getByText(/Reaction: Rash · Severity: moderate/)).toBeTruthy();
    expect(screen.getByText("100 micrograms · inhaled · as required")).toBeTruthy();
    expect(screen.getByText("Asthma")).toBeTruthy();
  });

  it("never turns an empty record into a negative finding", async () => {
    withRecord({
      allergies: empty("no_records"),
      current_medications: empty("no_current_records"),
      medical_conditions: empty("no_records"),
    });

    expect(await screen.findByText(/No allergy information recorded. Status is unknown./)).toBeTruthy();
    expect(screen.queryByText(/No known allergies/)).toBeNull();
    expect(screen.getByText("No current medications recorded.")).toBeTruthy();
    expect(screen.getByText("No medical history recorded.")).toBeTruthy();
  });

  it("shows recorded no-known-allergies, unknown status, and missing medication details", async () => {
    withRecord({
      allergies: { information_status: "available", items: [{ status: "unknown", substance: null, reaction: null, severity: null }] },
      current_medications: {
        information_status: "available",
        items: [{ name: "Omeprazole", dose: null, route: null, frequency: null, status: "current" }],
      },
    });

    expect(await screen.findByText("Allergy status recorded as unknown")).toBeTruthy();
    expect(screen.getByText(/Dose, route, and frequency/)).toBeTruthy();
  });

  it("flags conflicting allergy entries", async () => {
    withRecord({
      allergies: {
        information_status: "available",
        items: [
          { status: "known_allergy", substance: "Codeine", reaction: "Nausea", severity: null },
          { status: "no_known_allergies", substance: null, reaction: null, severity: null },
        ],
      },
    });

    expect(await screen.findByText(/Conflicting entries/)).toBeTruthy();
    expect(screen.getByText("No known allergies (recorded)")).toBeTruthy();
  });

  it("shows access errors with a retry", async () => {
    api.getPatientRecord.mockRejectedValueOnce(new api.ApiError("Patient record is not available."));
    api.getPatientRecord.mockResolvedValueOnce(RECORD);
    render(<PatientRecord consultation={CONSULTATION} />);

    expect(await screen.findByText("Patient record is not available.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Penicillin")).toBeTruthy();
  });
});
