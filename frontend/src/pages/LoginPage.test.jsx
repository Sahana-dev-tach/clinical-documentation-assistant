import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import * as api from "../services/api.js";
import LoginPage from "./LoginPage.jsx";

vi.mock("../services/api.js", async (importOriginal) => ({
  ...(await importOriginal()),
  login: vi.fn(),
}));

function fill(email = "doctor@example.invalid", password = "secret-password") {
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: email } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: password } });
}

describe("LoginPage", () => {
  it("shows the app name, demo label, welcome heading and synthetic-data note", () => {
    render(<LoginPage onSignedIn={vi.fn()} />);

    expect(screen.getByText("AI Clinical Documentation Assistant")).toBeTruthy();
    expect(screen.getByText("Demo environment")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Welcome back" })).toBeTruthy();
    expect(screen.getByText(/synthetic \(fictional\) patient data only/)).toBeTruthy();
  });

  it("shows and hides the password", () => {
    render(<LoginPage onSignedIn={vi.fn()} />);
    const password = screen.getByLabelText("Password");
    expect(password.type).toBe("password");

    fireEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(password.type).toBe("text");
    fireEvent.click(screen.getByRole("button", { name: "Hide password" }));
    expect(password.type).toBe("password");
  });

  it("asks for both fields before calling the backend", () => {
    render(<LoginPage onSignedIn={vi.fn()} />);

    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(screen.getByRole("alert").textContent).toBe("Enter your email and password.");
    expect(api.login).not.toHaveBeenCalled();
  });

  it("shows a loading state, then signs in", async () => {
    let finish;
    api.login.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    const onSignedIn = vi.fn();
    render(<LoginPage onSignedIn={onSignedIn} />);
    fill();

    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(screen.getByRole("button", { name: "Signing in..." }).disabled).toBe(true);
    finish({ name: "Dr Fictional" });
    await vi.waitFor(() => expect(onSignedIn).toHaveBeenCalledWith({ name: "Dr Fictional" }));
    expect(api.login).toHaveBeenCalledWith("doctor@example.invalid", "secret-password");
  });

  it("shows the backend's error message", async () => {
    api.login.mockRejectedValue(new api.ApiError("Email or password is incorrect.", { status: 401 }));
    render(<LoginPage onSignedIn={vi.fn()} />);
    fill();

    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect((await screen.findByRole("alert")).textContent).toBe("Email or password is incorrect.");
  });
});
