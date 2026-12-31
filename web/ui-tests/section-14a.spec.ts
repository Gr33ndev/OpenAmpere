// SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
// SPDX-License-Identifier: MIT
import { demoRequest } from "../src/demo/server";
import type { Settings } from "../src/api";
import type { ChargingView } from "../src/SettingsPages";
import { expect, layoutProblems, open, test } from "./fixtures";

// #834: grid charging never above 4.2 kW on a connection the grid operator controls
const SWITCH = "Mein Anschluss wird nach § 14a EnWG gesteuert";
const CAPPED = "lädt OpenAmpere trotzdem mit höchstens 4,2 kW";

test("the switch for § 14a is off by default and saved at once", async ({ page }) => {
  let sent: unknown = null;
  await page.route("**/api/settings", async (route) => {
    if (route.request().method() === "PUT") sent = route.request().postDataJSON();
    await route.fallback();
  });
  await open(page, "devices/charging");
  const toggle = page.locator(".switch-row", { hasText: SWITCH }).getByRole("switch");
  await expect(toggle).not.toBeChecked();
  expect(await layoutProblems(page)).toEqual([]);
  await toggle.click();
  await expect.poll(() => sent).toMatchObject({ "grid.section_14a": true });
});

test("a higher charging power says that it is limited", async ({ page, api }) => {
  const view = await demoRequest<ChargingView>("GET", "/api/charging");
  const current = await demoRequest<Settings>("GET", "/api/settings");
  api.override("/api/charging", { ...view, settings: { ...view.settings, power_w: 6000 } });
  api.override("/api/settings", { ...current, values: { ...current.values, "grid.section_14a": true } });
  await open(page, "devices/charging");
  await expect(page.getByText(CAPPED)).toBeVisible();
  expect(await layoutProblems(page)).toEqual([]);
});
