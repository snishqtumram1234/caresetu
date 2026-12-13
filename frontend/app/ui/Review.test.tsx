import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";

import Review from "./Review";
import { testPlan } from "./testPlan";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("uploads, shows progress, then the plan", async () => {
  const stages = [
    { stage: "verifying", progress_pct: 70, care_plan_id: null },
    { stage: "ready", progress_pct: 100, care_plan_id: "plan-1" },
  ];
  const fetch = vi.fn(async (url: string, init?: RequestInit) => {
    if (init?.method === "POST") return Response.json({ job_id: "job-1", document_id: "doc-1" });
    if (url.includes("/api/jobs/")) {
      const next = stages.length > 1 ? stages.shift()! : stages[0];
      return Response.json({ job_id: "job-1", error_msg: null, ...next });
    }
    return Response.json(testPlan());
  });
  vi.stubGlobal("fetch", fetch);
  render(<Review pollMs={300} />);
  const file = new File(["1 TAB. ECOSPRIN AV"], "FAKE01.txt", { type: "text/plain" });
  await userEvent.upload(screen.getByLabelText("Discharge summary"), file);
  await userEvent.click(screen.getByRole("button", { name: "Process" }));
  expect(await screen.findByText(/Verifying/)).toBeTruthy();
  expect(await screen.findByRole("button", { name: "TAB. CLOPIDOGREL" })).toBeTruthy();
  const [url, init] = fetch.mock.calls[0];
  expect(url).toMatch(/\/api\/documents\/process$/);
  expect((init?.body as FormData).get("file")).toBeInstanceOf(File);
});

it("shows the job's message when processing fails", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (_url: string, init?: RequestInit) =>
      init?.method === "POST"
        ? Response.json({ job_id: "job-1", document_id: "doc-1" })
        : Response.json({
            job_id: "job-1",
            stage: "failed",
            progress_pct: 30,
            error_msg: "Processing failed. Try again or check the file.",
            care_plan_id: null,
          }),
    ),
  );
  render(<Review pollMs={5} />);
  await userEvent.upload(
    screen.getByLabelText("Discharge summary"),
    new File(["x"], "a.txt", { type: "text/plain" }),
  );
  await userEvent.click(screen.getByRole("button", { name: "Process" }));
  expect(await screen.findByText("Processing failed. Try again or check the file.")).toBeTruthy();
});
