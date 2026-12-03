import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import * as api from "../services/api.js";
import { fieldLabel } from "../utils/workflowText.js";
import Header from "./Header.jsx";

vi.mock("../services/api.js", async (importOriginal) => ({
  ...(await importOriginal()),
  getHealth: vi.fn(),
}));

describe("Header backend status", () => {
  it("shows a connected backend", async () => {
    api.getHealth.mockResolvedValue({ status: "ok" });
    render(<Header title="Doctor dashboard" />);

    expect(await screen.findByText("Backend connected")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  });

  it("explains an unreachable backend and retries", async () => {
    api.getHealth.mockRejectedValueOnce(new api.ApiError("Could not reach the backend. Is it running?", { code: "network" }));
    api.getHealth.mockResolvedValueOnce({ status: "ok" });
    render(<Header title="Doctor dashboard" />);

    expect(await screen.findByText("Backend unreachable")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toMatch(/Expected at http:\/\/backend\.test/);

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Backend connected")).toBeTruthy();
  });

  it("explains a missing frontend configuration", async () => {
    api.getHealth.mockRejectedValue(new api.ApiError("not configured", { code: "not_configured" }));
    render(<Header title="Doctor dashboard" />);

    expect(await screen.findByText("Frontend not configured")).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toMatch(/VITE_API_BASE_URL/);
  });
});

describe("fieldLabel", () => {
  it("turns backend field paths into readable locations", () => {
    expect(fieldLabel("allergies.statements[0]")).toBe("Allergies · statement 1");
    expect(fieldLabel("current_medications.statements[2].dose")).toBe("Current medications · statement 3 · dose");
    expect(fieldLabel("follow_up.clinical_reason")).toBe("Follow-up request · clinical reason");
  });
});
