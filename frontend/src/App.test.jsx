import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import App from "./App.jsx";
import * as api from "./services/api.js";

vi.mock("./services/api.js", async (importOriginal) => ({
  ...(await importOriginal()),
  getCurrentUser: vi.fn(),
  logout: vi.fn(),
  getHealth: vi.fn(),
  listConsultations: vi.fn(),
}));

const USER = { id: "u1", name: "Dr Fictional Example", email: "doctor@example.invalid", role: "clinician" };

describe("App sign-in", () => {
  it("shows the login page when not signed in", async () => {
    api.getCurrentUser.mockRejectedValue(new api.ApiError("Please sign in.", { status: 401 }));
    render(<App />);

    expect(await screen.findByRole("heading", { name: "Welcome back" })).toBeTruthy();
    expect(screen.queryByText("Doctor dashboard")).toBeNull();
  });

  it("opens the dashboard with the clinician's name, and logs out back to the login page", async () => {
    api.getCurrentUser.mockResolvedValue(USER);
    api.getHealth.mockResolvedValue({ status: "ok" });
    api.listConsultations.mockResolvedValue([]);
    api.logout.mockResolvedValue(undefined);
    render(<App />);

    expect(await screen.findByText("Dr Fictional Example")).toBeTruthy();
    expect(screen.getAllByText("Doctor dashboard").length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("button", { name: "Log out" }));

    expect(await screen.findByRole("heading", { name: "Welcome back" })).toBeTruthy();
    expect(screen.getByText("You have signed out.")).toBeTruthy();
    expect(api.logout).toHaveBeenCalledTimes(1);
  });
});
