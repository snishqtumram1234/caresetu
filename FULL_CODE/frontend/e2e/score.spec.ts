import { expect, test } from "@playwright/test";

// Page 3 against the real API: each of the six buttons must show its own catch.
const CATCH: [RegExp, string][] = [
  [/Drop a medicine/, "MISSING"],
  [/Alter dose/, "DOSE_CHANGED"],
  [/Frequency shift/, "FREQUENCY_CHANGED"],
  [/Inject/, "INVENTED"],
  [/Flip English/, "NEGATION_EN"],
  [/Flip Hindi/, "NEGATION_HI"],
];

test("scorecard loads and every button is caught", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("link", { name: /Score & demo/ }).click();
  const scores = page.getByRole("table", { name: "Scores" });
  await expect(scores).toContainText("132/163 (81.0%)");
  await expect(page.getByText(/Not the official evaluate\.py/)).toBeVisible();
  const result = page.getByRole("region", { name: "Result" });
  for (const [button, kind] of CATCH) {
    await page.getByRole("button", { name: button }).click();
    await expect(result.getByText(/^Caught: /)).toContainText(kind);
    await expect(result).toContainText("Clean case: no problems found before the change.");
  }
});
