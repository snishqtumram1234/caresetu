import { afterEach, describe, expect, it, vi } from "vitest";

import { getJob, OFFLINE, SERVER_ERROR } from "./api";

afterEach(() => vi.unstubAllGlobals());

describe("API errors in plain words", () => {
  it("says the server cannot be reached instead of 'Failed to fetch'", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Promise.reject(new TypeError("Failed to fetch"))),
    );
    await expect(getJob("j1")).rejects.toThrow(OFFLINE);
  });

  it("says the server had a problem when it answers 5xx without a message", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () => new Response("<html>Bad gateway</html>", { status: 502 }),
      ),
    );
    await expect(getJob("j1")).rejects.toThrow(SERVER_ERROR);
  });

  it("keeps the API's own message", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        Response.json({ detail: "Not found." }, { status: 404 }),
      ),
    );
    await expect(getJob("j1")).rejects.toThrow("Not found.");
  });
});
