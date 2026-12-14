import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import Sheet from "./Sheet";
import { testPlan } from "./testPlan";

function mockPlan(status: "needs_review" | "published" | null) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      status === null
        ? Response.json({ detail: "Not found." }, { status: 404 })
        : Response.json({ ...testPlan(), status }),
    ),
  );
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("Sheet", () => {
  it("previews the English sheet, then the Hindi one, and downloads the one shown", async () => {
    mockPlan("published");
    render(<Sheet planId="plan-1" />);
    expect(await screen.findByText(/FAKE01\.txt · version 1/)).toBeTruthy();
    const preview = () => screen.getByTitle("Sheet preview") as HTMLIFrameElement;
    const download = () => screen.getByRole("link", { name: "Download PDF" }) as HTMLAnchorElement;
    expect(preview().src).toMatch(/\/api\/care-plans\/plan-1\/fridge-sheet\.pdf\?lang=en$/);
    expect(download().href).toMatch(/fridge-sheet\.pdf\?lang=en&download=1$/);
    await userEvent.click(screen.getByRole("button", { name: "हिन्दी" }));
    expect(preview().src).toMatch(/\?lang=hi$/);
    expect(download().href).toMatch(/\?lang=hi&download=1$/);
    expect(screen.queryByText(/Draft/)).toBeNull();
  });

  it("switches to the 7-day timetable in the chosen language", async () => {
    mockPlan("published");
    render(<Sheet planId="plan-1" />);
    await screen.findByText(/FAKE01\.txt/);
    await userEvent.click(screen.getByRole("button", { name: "हिन्दी" }));
    await userEvent.click(screen.getByRole("button", { name: "7-day timetable" }));
    const preview = screen.getByTitle("Sheet preview") as HTMLIFrameElement;
    const download = screen.getByRole("link", { name: "Download PDF" }) as HTMLAnchorElement;
    expect(preview.src).toMatch(/\/api\/care-plans\/plan-1\/timetable\.pdf\?lang=hi$/);
    expect(download.href).toMatch(/timetable\.pdf\?lang=hi&download=1$/);
    await userEvent.click(screen.getByRole("button", { name: "Fridge sheet" }));
    expect(preview.src).toMatch(/fridge-sheet\.pdf\?lang=hi$/);
  });

  it("says when the plan is still a draft, with no audio", async () => {
    mockPlan("needs_review");
    render(<Sheet planId="plan-1" />);
    expect(await screen.findByText(/Draft: not published yet/)).toBeTruthy();
    expect(screen.queryByLabelText("Listen")).toBeNull();
    expect(screen.getByText(/Audio is made only after a doctor publishes/)).toBeTruthy();
  });

  it("plays the published plan aloud in the chosen language", async () => {
    mockPlan("published");
    render(<Sheet planId="plan-1" />);
    const player = (await screen.findByLabelText("Listen")) as HTMLAudioElement;
    expect(player.src).toMatch(/\/api\/care-plans\/plan-1\/audio\?lang=en$/);
    await userEvent.click(screen.getByRole("button", { name: "हिन्दी" }));
    expect(player.src).toMatch(/\/audio\?lang=hi$/);
    expect(screen.getByText(/Voice: ElevenLabs \(elevenlabs\.io\)/)).toBeTruthy();
  });

  it("makes a share link with a PIN for a published plan", async () => {
    mockPlan("published");
    const fetchMock = vi.mocked(fetch);
    render(<Sheet planId="plan-1" />);
    await screen.findByText(/FAKE01\.txt/);
    fetchMock.mockImplementationOnce(async () =>
      Response.json({ token: "tok", url: "http://localhost:3000/s/tok", pin: "4321" }),
    );
    expect((screen.getByLabelText("Ask for a PIN") as HTMLInputElement).checked).toBe(true);
    await userEvent.click(screen.getByRole("button", { name: "Create share link" }));
    expect(await screen.findByText("http://localhost:3000/s/tok")).toBeTruthy();
    expect(screen.getByText("4321")).toBeTruthy();
    const [url, init] = fetchMock.mock.calls.at(-1)!;
    expect(String(url)).toMatch(/\/api\/care-plans\/plan-1\/share$/);
    expect(JSON.parse(String(init?.body))).toEqual({ pin: true });
  });

  it("offers no share link for a draft", async () => {
    mockPlan("needs_review");
    render(<Sheet planId="plan-1" />);
    await screen.findByText(/Draft: not published yet/);
    expect(screen.queryByRole("button", { name: "Create share link" })).toBeNull();
  });

  it("says when there is no such plan", async () => {
    mockPlan(null);
    render(<Sheet planId="nope" />);
    expect(await screen.findByText("Care plan not found.")).toBeTruthy();
    expect(screen.queryByTitle("Sheet preview")).toBeNull();
  });
});
