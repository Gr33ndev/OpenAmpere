// SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
// SPDX-License-Identifier: MIT
import { demoRequest } from "../src/demo/server";
import type { Settings, Status } from "../src/api";
import { expect, layoutProblems, open, test } from "./fixtures";

// #812: the grid counters of an SAJ that do not measure the grid connection
const SWITCH = "Netzstrom aus der Live-Leistung zählen";

test("counters that do not fit are pointed out, and the owner can switch over", async ({ page, api }) => {
  await open(page, "more/pv");
  await expect(page.getByText(SWITCH)).toHaveCount(0); // nothing wrong: no switch
  api.override("/api/status", { ...await demoRequest<Status>("GET", "/api/status"), grid_counters_differ: true });
  await open(page, "");
  await page.reload(); // only the hash changed: the status is not read again at once
  const hint = page.locator(".notice", { hasText: "Tageswerte für das Netz stimmen nicht?" });
  await expect(hint).toBeVisible();
  expect(await layoutProblems(page)).toEqual([]);
  let sent: unknown = null;
  await page.route("**/api/settings", async (route) => {
    if (route.request().method() === "PUT") sent = route.request().postDataJSON();
    await route.fallback();
  });
  await hint.getByRole("button", { name: "Einrichten" }).click();
  await page.locator(".switch-row", { hasText: SWITCH }).getByRole("switch").click();
  await expect.poll(() => sent).toMatchObject({ "grid.energy_from_power": true });
  expect(await layoutProblems(page)).toEqual([]);
});

test("switched on, the hint is gone and the switch stays", async ({ page, api }) => {
  const current = await demoRequest<Settings>("GET", "/api/settings");
  api.override("/api/settings", { ...current, values: { ...current.values, "grid.energy_from_power": true } });
  api.override("/api/status", { ...await demoRequest<Status>("GET", "/api/status"), grid_counters_differ: null });
  await open(page, "");
  await expect(page.locator(".flow")).toBeVisible();
  await expect(page.getByText("Tageswerte für das Netz stimmen nicht?")).toHaveCount(0);
  await open(page, "more/pv");
  await expect(page.locator(".switch-row", { hasText: SWITCH }).getByRole("switch")).toHaveAttribute("aria-checked", "true");
});
