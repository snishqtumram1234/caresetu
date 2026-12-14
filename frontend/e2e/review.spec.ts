import path from "node:path";

import { expect, test } from "@playwright/test";

const FIXTURE = path.join(
  __dirname,
  "..",
  "..",
  "backend",
  "tests",
  "fixtures",
  "FAKE01_cardiac_diabetes.txt",
);

test("upload, review, edit and publish a discharge summary", async ({ page, request }) => {
  await page.goto("/");
  await page.getByLabel("Discharge summary").setInputFiles(FIXTURE);
  await page.getByRole("button", { name: "Process" }).click();

  // Rules only: the plan is always flagged for review.
  await expect(page.getByRole("heading", { name: /Needs review/ })).toBeVisible({
    timeout: 90_000,
  });
  await page.getByLabel("Reviewer name").fill("Dr E2E");

  const card = page.getByRole("article").first();
  await card.getByRole("button").first().click(); // select: highlights the source
  await expect(page.getByLabel("Source text").locator("mark")).toBeVisible();

  const edit = `Take 1 tablet (checked ${Date.now()})`;
  await card.getByRole("button", { name: "Edit How much" }).click();
  await card.getByLabel("New text").fill(edit);
  await card.getByLabel("Reason").fill("e2e test");
  await card.getByRole("button", { name: "Save" }).click();
  await expect(card.getByText(edit)).toBeVisible();

  await page.getByLabel("I checked every flag").check();
  await page.getByRole("button", { name: "Publish" }).click();
  await expect(page.getByText("Published")).toBeVisible();

  const sheet = await page.getByRole("link", { name: /English sheet/ }).getAttribute("href");
  const pdf = await request.get(sheet!);
  expect(pdf.status()).toBe(200);
  expect(pdf.headers()["content-type"]).toBe("application/pdf");

  // Page 2: the patient sheet, in Hindi, downloaded as a file.
  await page.getByRole("link", { name: "Open patient sheet" }).click();
  await expect(page.getByRole("heading", { name: /Patient sheet/ })).toBeVisible();
  await expect(page.getByText(/· Published/)).toBeVisible();
  await page.getByRole("button", { name: "हिन्दी" }).click();
  await expect(page.getByTitle("Sheet preview")).toHaveAttribute("src", /lang=hi$/);
  const [file] = await Promise.all([
    page.waitForEvent("download", (d) => d.suggestedFilename().startsWith("caresetu-")),
    page.getByRole("link", { name: "Download PDF" }).click(),
  ]);
  expect(file.suggestedFilename()).toMatch(/^caresetu-.+-hi\.pdf$/);

  // The 7-day timetable, in Hindi.
  await page.getByRole("button", { name: "7-day timetable" }).click();
  await expect(page.getByTitle("Sheet preview")).toHaveAttribute("src", /timetable\.pdf\?lang=hi$/);
  const [table] = await Promise.all([
    page.waitForEvent("download", (d) => d.suggestedFilename().startsWith("caresetu-")),
    page.getByRole("link", { name: "Download PDF" }).click(),
  ]);
  expect(table.suggestedFilename()).toMatch(/^caresetu-.+-timetable-hi\.pdf$/);

  // The published plan read aloud in Hindi (Piper here: no ElevenLabs credits).
  const src = await page.getByLabel("Listen").getAttribute("src");
  expect(src).toMatch(/\/audio\?lang=hi$/);
  const audio = await page.request.get(src!, { timeout: 120_000 });
  expect(audio.status()).toBe(200);
  expect(audio.headers()["content-type"]).toBe("audio/wav");
  expect((await audio.body()).length).toBeGreaterThan(100_000);
});
