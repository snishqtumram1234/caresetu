import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import ShareUnlock from "./ShareUnlock";

const SHEETS = { en: "<p>TAB. CLOPIDOGREL 75 MG</p>", hi: "<p>गोली CLOPIDOGREL</p>" };

// The API: GET gate, then POST unlock (right PIN 4321).
function mockApi(pinRequired = true) {
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith("/api/share/bad")) {
      return Response.json({ detail: "This link is not valid." }, { status: 404 });
    }
    if (!init) return Response.json({ pin_required: pinRequired });
    const { pin } = JSON.parse(String(init.body));
    if (pinRequired && pin !== "4321") {
      return Response.json({ detail: "Wrong PIN." }, { status: 401 });
    }
    return Response.json({ plan_id: "plan-1", sheets: SHEETS });
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("ShareUnlock", () => {
  it("shows no patient data until the right PIN", async () => {
    mockApi();
    const { container } = render(<ShareUnlock token="tok" />);
    const pin = await screen.findByLabelText("PIN");
    expect(container.textContent).not.toMatch(/CLOPIDOGREL/);
    expect(screen.queryByTitle("Your sheet")).toBeNull();

    await userEvent.type(pin, "0000");
    await userEvent.click(screen.getByRole("button", { name: "Open" }));
    expect(await screen.findByText("Wrong PIN.")).toBeTruthy();
    expect(screen.queryByTitle("Your sheet")).toBeNull();

    await userEvent.clear(pin);
    await userEvent.type(pin, "4321");
    await userEvent.click(screen.getByRole("button", { name: "Open" }));
    const sheet = (await screen.findByTitle("Your sheet")) as HTMLIFrameElement;
    expect(sheet.getAttribute("srcdoc")).toContain("CLOPIDOGREL 75 MG");
    expect(sheet.getAttribute("sandbox")).toBe("");
    const player = screen.getByLabelText("Listen") as HTMLAudioElement;
    expect(player.src).toMatch(/\/api\/care-plans\/plan-1\/audio\?lang=en$/);
    expect(screen.getByText(/Voice: ElevenLabs \(elevenlabs\.io\)/)).toBeTruthy();

    await userEvent.click(screen.getByRole("button", { name: "हिन्दी" }));
    expect(sheet.getAttribute("srcdoc")).toContain("गोली");
    expect(player.src).toMatch(/\?lang=hi$/);
  });

  it("opens a link without a PIN with one tap", async () => {
    mockApi(false);
    render(<ShareUnlock token="tok" />);
    await userEvent.click(await screen.findByRole("button", { name: "Open my sheet" }));
    expect(await screen.findByTitle("Your sheet")).toBeTruthy();
    expect(screen.queryByLabelText("PIN")).toBeNull();
  });

  it("says when the link is not valid", async () => {
    mockApi();
    render(<ShareUnlock token="bad" />);
    expect(await screen.findByText("This link is not valid.")).toBeTruthy();
  });
});
