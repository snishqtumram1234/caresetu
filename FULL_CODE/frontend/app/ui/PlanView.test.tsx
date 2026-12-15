import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import PlanView from "./PlanView";
import { testPlan } from "./testPlan";

type Call = { url: string; method: string; body: unknown };
let calls: Call[];

function mockApi(published = false) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      const body = init?.body ? JSON.parse(String(init.body)) : null;
      calls.push({ url, method, body });
      if (method === "PATCH") {
        const line = testPlan().lines.find((l) => url.endsWith(`/clause/${l.line_id}`))!;
        line[body.lang as "en" | "hi"][body.field] = body.text;
        return Response.json(line);
      }
      if (method === "POST") return Response.json({ id: "plan-1", status: "published" });
      const plan = testPlan();
      if (published) plan.status = "published";
      return Response.json(plan);
    }),
  );
}

beforeEach(() => mockApi(true));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("PlanView", () => {
  it("shows flagged lines first, then general notes and checked lines", () => {
    render(<PlanView initial={testPlan()} />);
    const flagged = screen.getByRole("region", { name: /needs review/i });
    const checked = screen.getByRole("region", { name: /checked lines/i });
    expect(within(flagged).getByText("TAB. CLOPIDOGREL")).toBeTruthy();
    expect(within(flagged).getByText("DOSE_CHANGED: 75 vs 150")).toBeTruthy();
    expect(within(flagged).queryByText("TAB. ECOSPRIN AV")).toBeNull();
    expect(within(checked).getByText("TAB. ECOSPRIN AV")).toBeTruthy();
    expect(
      flagged.compareDocumentPosition(checked) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
    expect(screen.getByText(/not read \(no LLM\)/)).toBeTruthy();
  });

  it("shows a medicine's fields in reading order, whatever order the API sends", () => {
    const plan = testPlan();
    const en = plan.lines[0].en;
    plan.lines[0].en = { note: en.note, when: en.when, what: en.what, action: en.action, how_long: en.how_long, how_much: en.how_much };
    render(<PlanView initial={plan} />);
    const card = screen.getByRole("article", { name: "TAB. ECOSPRIN AV" });
    const labels = Array.from(card.querySelectorAll("dt")).map((dt) => dt.textContent);
    expect(labels).toEqual(["Action", "How much", "When", "How long", "Note"]);
  });

  it("highlights the source of the line you click", async () => {
    render(<PlanView initial={testPlan()} />);
    await userEvent.click(screen.getByRole("button", { name: "TAB. ECOSPRIN AV" }));
    const source = screen.getByLabelText("Source text");
    expect(source.querySelector("mark")?.textContent).toBe(
      testPlan().document.text.slice(0, 33),
    );
  });

  it("saves an edit with the reviewer's name and shows the new text", async () => {
    render(<PlanView initial={testPlan()} />);
    await userEvent.type(screen.getByLabelText("Reviewer name"), "Dr Rao");
    const card = screen.getByRole("article", { name: "TAB. CLOPIDOGREL" });
    await userEvent.click(within(card).getByRole("button", { name: "Edit How much" }));
    const box = within(card).getByLabelText("New text");
    await userEvent.clear(box);
    await userEvent.type(box, "Take 2 tablets");
    await userEvent.type(within(card).getByLabelText("Reason"), "checked with ward");
    await userEvent.click(within(card).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(within(card).getByText("Take 2 tablets")).toBeTruthy());
    const patch = calls.find((c) => c.method === "PATCH")!;
    expect(patch.url).toMatch(/\/api\/care-plans\/plan-1\/clause\/CL011$/);
    expect(patch.body).toEqual({
      lang: "en",
      field: "how_much",
      text: "Take 2 tablets",
      reviewer_name: "Dr Rao",
      reason: "checked with ward",
    });
  });

  it("will not save an edit without a reviewer name", async () => {
    render(<PlanView initial={testPlan()} />);
    const card = screen.getByRole("article", { name: "TAB. CLOPIDOGREL" });
    await userEvent.click(within(card).getByRole("button", { name: "Edit How much" }));
    expect(
      (within(card).getByRole("button", { name: "Save" }) as HTMLButtonElement).disabled,
    ).toBe(true);
  });

  it("switches every line to Hindi; unsimplified text says it is as written", async () => {
    render(<PlanView initial={testPlan()} />);
    await userEvent.click(screen.getByRole("button", { name: "हिन्दी" }));
    expect(screen.getByText("75/20 मिलीग्राम खाएं")).toBeTruthy();
    expect(screen.getByText(/as written/)).toBeTruthy();
  });

  it("warns at the top when the model did not read the paragraphs", () => {
    render(<PlanView initial={testPlan()} />);
    const alert = screen.getByRole("alert");
    expect(alert.textContent).toMatch(/stop or hold/i);
    expect(alert.textContent).toMatch(/upload again/i);
  });

  it("blocks publish when no medicine table was found, until confirmed", async () => {
    render(<PlanView initial={{ ...testPlan(), unread_text: false, no_table: true }} />);
    expect(screen.getByRole("alert").textContent).toMatch(/no medicine table/i);
    await userEvent.type(screen.getByLabelText("Reviewer name"), "Dr Rao");
    await userEvent.click(screen.getByLabelText("I checked every flag"));
    const button = screen.getByRole("button", { name: "Publish" }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    await userEvent.click(screen.getByLabelText(/has no medicines to take at home/));
    expect(button.disabled).toBe(false);
  });

  it("shows no such warning when the model read them", () => {
    render(<PlanView initial={{ ...testPlan(), unread_text: false }} />);
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByLabelText(/I read the paragraphs myself/)).toBeNull();
  });

  it("publishes only with a name and, for flagged plans, the tick", async () => {
    render(<PlanView initial={testPlan()} />);
    const button = () => screen.getByRole("button", { name: "Publish" }) as HTMLButtonElement;
    expect(button().disabled).toBe(true);
    await userEvent.type(screen.getByLabelText("Reviewer name"), "Dr Rao");
    expect(button().disabled).toBe(true);
    await userEvent.click(screen.getByLabelText("I checked every flag"));
    expect(button().disabled).toBe(true); // the paragraphs were not read
    await userEvent.click(screen.getByLabelText(/I read the paragraphs myself/));
    expect(button().disabled).toBe(false);
    await userEvent.click(button());
    await waitFor(() => expect(screen.getByText("Published")).toBeTruthy());
    const post = calls.find((c) => c.method === "POST")!;
    expect(post.body).toEqual({
      reviewer_name: "Dr Rao",
      acknowledge_flags: true,
      read_text: true,
      no_medicines: false,
    });
    const sheet = screen.getByRole("link", { name: /English sheet/ }) as HTMLAnchorElement;
    expect(sheet.href).toMatch(/\/api\/care-plans\/plan-1\/fridge-sheet\.pdf\?lang=en$/);
    expect(screen.queryByRole("button", { name: /^Edit / })).toBeNull();
    const open = screen.getByRole("link", { name: "Open patient sheet" }) as HTMLAnchorElement;
    expect(open.getAttribute("href")).toBe("/sheet/plan-1");
  });
});
