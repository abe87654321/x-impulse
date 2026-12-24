import { describe, expect, it } from "vitest";

import { ApiError, apiFetch, errorMessage } from "./client";

describe("apiFetch", () => {
  it("returns parsed JSON for successful responses", async () => {
    const fetchImpl = (async () =>
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "content-type": "application/json" },
      })) as typeof fetch;
    const data = await apiFetch<{ ok: boolean }>("/v1/me", { fetchImpl });
    expect(data).toEqual({ ok: true });
  });

  it("maps JSON error responses to ApiError with status and code", async () => {
    const fetchImpl = (async () =>
      new Response(JSON.stringify({ error: "forbidden" }), {
        status: 403,
        headers: { "content-type": "application/json" },
      })) as typeof fetch;
    await expect(apiFetch("/admin/sources", { fetchImpl })).rejects.toMatchObject({
      status: 403,
      code: "forbidden",
    });
  });

  it("captures Retry-After on 429 responses", async () => {
    const fetchImpl = (async () =>
      new Response(JSON.stringify({ error: "rate_limited" }), {
        status: 429,
        headers: { "content-type": "application/json", "retry-after": "7" },
      })) as typeof fetch;
    try {
      await apiFetch("/v1/ask", { fetchImpl });
      expect.unreachable();
    } catch (error) {
      expect(error).toBeInstanceOf(ApiError);
      expect((error as ApiError).retryAfter).toBe(7);
      expect(errorMessage(error)).toContain("7");
    }
  });

  it("maps network failures to status 0", async () => {
    const fetchImpl = (async () => {
      throw new TypeError("failed");
    }) as typeof fetch;
    await expect(apiFetch("/v1/me", { fetchImpl })).rejects.toMatchObject({
      status: 0,
      code: "network_error",
    });
  });
});
