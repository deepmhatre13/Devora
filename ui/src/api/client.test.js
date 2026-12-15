import { describe, expect, it, vi } from "vitest";
import { apiRequest, normalizeFastApiDetail } from "./client.js";

describe("normalizeFastApiDetail", () => {
  it("strips Value error prefix from 422 arrays", () => {
    const res = normalizeFastApiDetail([
      { loc: ["body", "password"], msg: "Value error, Password must contain at least one letter", type: "value_error" },
    ]);
    expect(res.message).toBe("Password must contain at least one letter");
    expect(res.fieldErrors.password).toBe("Password must contain at least one letter");
  });
});

describe("apiRequest", () => {
  it("attaches X-CSRF-Token on POST only", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({ ok: true }),
    });
    vi.stubGlobal("fetch", fetchMock);

    await apiRequest("/v1/runs", { method: "GET" }, { csrfToken: "tok" });
    expect(fetchMock.mock.calls[0][1].headers["X-CSRF-Token"]).toBeUndefined();

    await apiRequest("/v1/runs", { method: "POST", body: "{}" }, { csrfToken: "tok" });
    expect(fetchMock.mock.calls[1][1].headers["X-CSRF-Token"]).toBe("tok");

    vi.unstubAllGlobals();
  });
});
