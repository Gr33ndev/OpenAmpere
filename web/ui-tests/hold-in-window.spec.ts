// SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
// SPDX-License-Identifier: MIT
import { demoRequest } from "../src/demo/server";
import type { ChargingView } from "../src/SettingsPages";
import { expect, layoutProblems, open, test } from "./fixtures";

// #702: in the time window the battery can be held after the target until the window ends, where the inverter can
test("holding the battery is offered for the time window where the inverter can do it", async ({ page, api }) => {
  const view = await demoRequest<ChargingView>("GET", "/api/charging");
  const window = { ...view, settings: { ...view.settings, mode: "window" as const } };
  api.override("/api/charging", window);
  await open(page, "devices/charging");
  const hold = page.locator(".switch-row", { hasText: "Speicher bis zum Ende des Fensters halten" });
  await expect(hold).toContainText("Das Haus bezieht den Strom dann aus dem Netz");
  expect(await layoutProblems(page)).toEqual([]);
  await hold.getByRole("switch").click();
  await expect(page.locator(".unsaved")).toBeVisible();

  // not in the mode "cheapest", and not on an inverter that cannot hold the battery
  api.override("/api/charging", view);
  await page.reload();
  await expect(page.locator(".switch-row", { hasText: "bis zum Ende des Fensters" })).toHaveCount(0);
  api.override("/api/charging", { ...window, hold_possible: false });
  await page.reload();
  await expect(page.locator(".switch-row", { hasText: "bis zum Ende des Fensters" })).toHaveCount(0);
  // switched on before, e.g. with another inverter: shown with what to do
  api.override("/api/charging", { ...window, hold_possible: false,
    settings: { ...window.settings, hold_in_window: true } });
  await page.reload();
  await expect(page.locator(".switch-row", { hasText: "bis zum Ende des Fensters" })).toContainText("bisher nur ein FoxESS, dessen Firmware");
});

// #725: with a dynamic tariff the battery can be kept from discharging up to a price, where the inverter can do it
test("holding the battery up to a price is offered for the cheapest quarter hours", async ({ page, api }) => {
  const view = await demoRequest<ChargingView>("GET", "/api/charging");
  await open(page, "devices/charging");
  const field = page.locator(".field", { hasText: "Speicher nicht entladen bis zu einem Preis" });
  await expect(field).toContainText("der Speicher bleibt für die teuren Stunden voll");
  expect(await layoutProblems(page)).toEqual([]);
  await field.getByRole("textbox").fill("12,5");
  await expect(page.locator(".unsaved")).toBeVisible();

  // not in the time window, and not on an inverter that cannot hold the battery
  api.override("/api/charging", { ...view, settings: { ...view.settings, mode: "window" as const } });
  await page.reload();
  await expect(page.locator(".field", { hasText: "bis zu einem Preis" })).toHaveCount(0);
  api.override("/api/charging", { ...view, hold_possible: false });
  await page.reload();
  await expect(page.locator(".field", { hasText: "bis zu einem Preis" })).toHaveCount(0);
  // set before, e.g. with another inverter: shown with what to do
  api.override("/api/charging", { ...view, hold_possible: false, settings: { ...view.settings, hold_below_ct: 10 } });
  await page.reload();
  await expect(page.locator(".field", { hasText: "bis zu einem Preis" })).toContainText("Lösche den Preis");
});
