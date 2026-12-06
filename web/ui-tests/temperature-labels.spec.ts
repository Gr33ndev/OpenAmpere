// SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
// SPDX-License-Identifier: MIT
import type { Status } from "../src/api";
import { demoRequest } from "../src/demo/server";
import { expect, layoutProblems, open, test } from "./fixtures";

const tiles = (page: import("@playwright/test").Page) =>
  page.locator(".section-title", { hasText: "Temperaturen" }).locator("xpath=following-sibling::div[contains(@class, 'tiles')][1]");

// #704: SAJ's "inverter" sensor is the heat sink, its "ambient" one sits inside the housing; the battery's temperature
// has the same name under "Speicher" and under "Temperaturen"
test("a SAJ's temperatures say where they are measured", async ({ page, api }) => {
  const status = await demoRequest<Status>("GET", "/api/status");
  api.override("/api/status", { ...status, device: { ...status.device!, driver: "saj" } });
  api.live({ temperatures: { inverter: 28.3, ambient: 40, battery: 21 }, battery_temperature: 21 }); // no cell values
  // the demo's chart of today is empty just after midnight: fixed values, so the test does not depend on the hour
  const start = Math.floor(Date.now() / 1000) - 3600;
  api.override("/api/temperatures/timeline", { entries: [0, 900, 1800].map((s) => ({ ts: start + s, inverter: 28,
    battery: 21 })) });
  await open(page, "more/installation");
  const labels = tiles(page).locator(".tile-label");
  await expect(labels).toHaveText(["Kühlkörper", "Im Gehäuse", "Batterie"]);
  await expect(page.locator("dt", { hasText: "Batterietemperatur" })).toBeVisible();
  // the chart below the tiles uses the same names
  await expect(page.locator(".legend").filter({ hasText: "Kühlkörper" })).toBeVisible();
  expect(await layoutProblems(page)).toEqual([]);
});

test("other inverters keep their names for the sensors", async ({ page }) => {
  await open(page, "more/installation");
  await expect(tiles(page).locator(".tile-label")).toHaveText(["Wechselrichter", "Umgebung", "Batterie"]);
});
