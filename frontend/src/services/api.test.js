import { afterEach, describe, expect, it, vi } from "vitest";

import {
  ApiError,
  listConsultations,
  listPendingFollowUps,
  login,
  logout,
  request,
  resumeWorkflow,
  setCsrfToken,
  setUnauthorizedHandler,
  startFollowUpWorkflow,
  startNoteWorkflow,
} from "./api.js";

function reply(status, body) {
  const text = typeof body === "string" ? body : JSON.stringify(body);
  return Promise.resolve(new Response(text, { status }));
}

function mockFetch(implementation) {
  const fetchMock = vi.fn(implementation);
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => vi.unstubAllGlobals());

describe("request", () => {
  it("returns parsed JSON from the configured base URL", async () => {
    const fetchMock = mockFetch(() => reply(200, { status: "ok" }));

    await expect(request("/api/health")).resolves.toEqual({ status: "ok" });
    expect(fetchMock.mock.calls[0][0]).toBe("http://backend.test/api/health");
  });

  it("uses the backend's error detail as the message", async () => {
    mockFetch(() => reply(403, { detail: "Patient record is not available." }));

    const error = await request("/x").catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(403);
    expect(error.message).toBe("Patient record is not available.");
  });

  it("reads structured and validation (422) error details", async () => {
    mockFetch(() => reply(409, { detail: { refusal_code: "X", message: "Refused." } }));
    await expect(request("/x")).rejects.toThrow("Refused.");

    mockFetch(() => reply(422, { detail: [{ msg: "Field required" }] }));
    await expect(request("/x")).rejects.toThrow("Field required");
  });

  it("falls back to a message per status code", async () => {
    mockFetch(() => reply(401, ""));
    await expect(request("/x")).rejects.toThrow(/Please sign in/);
  });

  it("reports network failures", async () => {
    mockFetch(() => Promise.reject(new TypeError("Failed to fetch")));

    const error = await request("/x").catch((e) => e);
    expect(error.code).toBe("network");
  });

  it("times out", async () => {
    mockFetch((_url, { signal }) => new Promise((_resolve, reject) => {
      signal.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
    }));

    const error = await request("/x", { timeoutMs: 10 }).catch((e) => e);
    expect(error.code).toBe("timeout");
  });

  it("rejects a response that is not JSON", async () => {
    mockFetch(() => reply(200, "<html>proxy error</html>"));

    const error = await request("/x").catch((e) => e);
    expect(error.code).toBe("unexpected_response");
  });
});

describe("workflow calls", () => {
  it("starts a note workflow with the backend's request fields", async () => {
    const fetchMock = mockFetch(() => reply(200, { thread_id: "t1", status: "awaiting_review" }));
    const segments = [{ id: "s1", text: "Synthetic line." }];

    await startNoteWorkflow("c1", { patientId: "p1", sourceSegments: segments });

    const [url, options] = fetchMock.mock.calls[0];
    expect(url).toBe("http://backend.test/api/consultations/c1/workflows/note");
    expect(options.method).toBe("POST");
    expect(JSON.parse(options.body)).toEqual({ patient_id: "p1", source_segments: segments });
  });

  it("starts a follow-up workflow on its own endpoint", async () => {
    const fetchMock = mockFetch(() => reply(200, { thread_id: "t2", status: "awaiting_review" }));

    await startFollowUpWorkflow("c1", { patientId: "p1", sourceSegments: [], followUp: { a: 1 } });

    expect(fetchMock.mock.calls[0][0]).toBe("http://backend.test/api/consultations/c1/workflows/follow-up");
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).follow_up).toEqual({ a: 1 });
  });

  it("resumes the same thread with the doctor's decision", async () => {
    const fetchMock = mockFetch(() => reply(200, { thread_id: "t1", status: "rejected" }));

    await resumeWorkflow("t1", { action: "reject" });

    expect(fetchMock.mock.calls[0][0]).toBe("http://backend.test/api/workflows/t1/resume");
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ action: "reject" });
  });

  it("rejects a workflow response without a thread id or status", async () => {
    mockFetch(() => reply(200, { status: "saved" }));

    const error = await resumeWorkflow("t1", { action: "reject" }).catch((e) => e);
    expect(error.code).toBe("unexpected_response");
  });

  it("rejects a consultation list that is not a list", async () => {
    mockFetch(() => reply(200, { rows: [] }));
    await expect(listConsultations()).rejects.toThrow(/unexpected consultation list/);
  });
});

describe("listPendingFollowUps", () => {
  it("asks the backend only for requests pending scheduling", async () => {
    const fetchMock = mockFetch(() => reply(200, []));

    await expect(listPendingFollowUps()).resolves.toEqual([]);
    expect(fetchMock.mock.calls[0][0]).toBe(
      "http://backend.test/api/follow-up-requests?status=pending_scheduling",
    );
  });

  it("rejects a response that is not a list", async () => {
    mockFetch(() => reply(200, { items: [] }));

    const error = await listPendingFollowUps().catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.code).toBe("unexpected_response");
  });
});

describe("sign-in session", () => {
  afterEach(() => {
    setCsrfToken(null);
    setUnauthorizedHandler(null);
  });

  it("sends the session cookie, and the CSRF token only on changes", async () => {
    const fetchMock = mockFetch((url) =>
      reply(200, url.endsWith("/api/auth/login") ? { user: { name: "Dr Test" }, csrf_token: "csrf-1" } : []),
    );

    await login("doctor@example.invalid", "secret-password");
    await listConsultations();
    await request("/api/x", { method: "POST", body: {} });

    const [loginCall, getCall, postCall] = fetchMock.mock.calls.map(([, init]) => init);
    expect(loginCall.credentials).toBe("include");
    expect(getCall.credentials).toBe("include");
    expect(getCall.headers["X-CSRF-Token"]).toBeUndefined();
    expect(postCall.headers["X-CSRF-Token"]).toBe("csrf-1");
  });

  it("tells the app when a request comes back 401, but not for the sign-in calls", async () => {
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);
    mockFetch(() => reply(401, { detail: "Your session has expired. Please sign in again." }));

    await listConsultations().catch(() => {});
    await login("doctor@example.invalid", "wrong").catch(() => {});

    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it("forgets the CSRF token on logout", async () => {
    setCsrfToken("csrf-1");
    const fetchMock = mockFetch(() => Promise.resolve(new Response(null, { status: 204 })));

    await logout();
    await request("/api/x", { method: "POST", body: {} }).catch(() => {});

    expect(fetchMock.mock.calls[0][1].headers["X-CSRF-Token"]).toBe("csrf-1");
    expect(fetchMock.mock.calls[1][1].headers["X-CSRF-Token"]).toBeUndefined();
  });
});
