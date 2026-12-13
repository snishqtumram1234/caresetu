import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import Lab from "./Lab";

const SCORES = {
  note: "Our own scorer on 35 synthetic dev summaries. Not the official evaluate.py.",
  runs: [
    {
      name: "Baseline: LLM reads everything",
      date: "2026-12-13",
      commit: "c285cee",
      correct: 132,
      total: 163,
      errors: { missing_medicine: 14, wrong_dose: 2 },
    },
    {
      name: "Python rules only (no LLM)",
      date: "2026-12-13",
      commit: "a9b0220",
      correct: 151,
      total: 163,
      errors: { missing_medicine: 11, wrong_dose: 1 },
    },
  ],
};

const DOSE = {
  name: "alter_dose",
  before: "TAB. CLOPIDOGREL 75MG",
  after: "TAB. CLOPIDOGREL 150MG",
  next_step: "Blocked: the plan goes to a human.",
  clean_issues: [],
  issues: [{ kind: "DOSE_CHANGED", clause_id: "CL062", detail: "dose_quantity '150MG', table says '75MG'" }],
};

function mockApi() {
  const fetch = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith("/api/scores")) return Response.json(SCORES);
    if (url.endsWith("/api/demo/mutate/alter_dose") && init?.method === "POST") return Response.json(DOSE);
    return Response.json({ detail: "Not found." }, { status: 404 });
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Lab", () => {
  it("shows each run's score and error counts, labelled as our own scorer", async () => {
    mockApi();
    render(<Lab />);
    const table = await screen.findByRole("table", { name: "Scores" });
    expect(within(table).getByText("132/163 (81.0%)")).toBeTruthy();
    expect(within(table).getByText("151/163 (92.6%)")).toBeTruthy();
    expect(within(table).getByText("Missing medicine")).toBeTruthy();
    expect(screen.getByText(/Not the official evaluate\.py/)).toBeTruthy();
  });

  it("has the six buttons, and a click shows what was broken and what caught it", async () => {
    const fetch = mockApi();
    render(<Lab />);
    const buttons = screen.getAllByRole("button");
    expect(buttons.map((b) => b.textContent)).toEqual([
      "Drop a medicine",
      "Alter dose (75 mg → 150 mg)",
      "Frequency shift (1 tab BD → 2 tab OD)",
      'Inject "morning with food"',
      "Flip English negation",
      "Flip Hindi negation",
    ]);
    await userEvent.click(screen.getByRole("button", { name: /Alter dose/ }));
    const result = await screen.findByRole("region", { name: "Result" });
    expect(within(result).getByText("Caught: DOSE_CHANGED")).toBeTruthy();
    expect(within(result).getByText("TAB. CLOPIDOGREL 75MG")).toBeTruthy();
    expect(within(result).getByText("TAB. CLOPIDOGREL 150MG")).toBeTruthy();
    expect(within(result).getByText(/clean case: no problems/i)).toBeTruthy();
    expect(within(result).getByText(DOSE.next_step)).toBeTruthy();
    expect(fetch).toHaveBeenCalledWith(expect.stringMatching(/\/api\/demo\/mutate\/alter_dose$/), { method: "POST" });
  });
});
