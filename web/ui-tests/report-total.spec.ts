// SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
// SPDX-License-Identifier: MIT
import { expect, layoutProblems, open, test } from "./fixtures";

test("the whole running time has one bar per year and no dates to page through (#791)", async ({ page }) => {
  await open(page, "report");
  await page.locator(".toolbar").getByRole("button", { name: "Gesamt", exact: true }).click();
  await expect(page.getByText(/^Seit \d+\. \S+ \d{4}$/)).toBeVisible();
  await expect(page.getByText(/Der Zähler des Wechselrichters zeigt insgesamt/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Zeitraum zurück" })).toHaveCount(0);
  await expect(page.locator(".uplot").first()).toBeVisible();
  expect(await layoutProblems(page)).toEqual([]);
  await page.getByRole("button", { name: "Jahr", exact: true }).click();
  await expect(page.getByRole("button", { name: "Zeitraum zurück" })).toBeVisible();
});
