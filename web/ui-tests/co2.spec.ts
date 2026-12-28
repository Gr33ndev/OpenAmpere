// SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
// SPDX-License-Identifier: MIT
import type { Settings } from "../src/api";
import { demoRequest } from "../src/demo/server";
import { expect, layoutProblems, open, test } from "./fixtures";

test("the CO₂ card shows trees and kilometres, and the car can be changed (#792)", async ({ page }) => {
  const bodies: Record<string, number>[] = [];
  page.on("request", (request) => {
    if (request.method() === "PUT" && request.url().endsWith("/api/settings")) bodies.push(request.postDataJSON());
  });
  await open(page, "report");
  const card = page.locator(".co2-card");
  await expect(card.getByText(/CO₂ vermieden aus .* kWh PV-Strom/)).toBeVisible();
  await expect(card.getByText(/Buchen bräuchten ein Jahr/)).toBeVisible();
  await expect(card.getByText(/geteilt durch 165 g CO₂\/km/)).toBeVisible();
  await expect(card.getByText(/deutschen Strommix 2025/)).toBeVisible();
  await card.scrollIntoViewIfNeeded();
  expect(await layoutProblems(page)).toEqual([]);
  await card.getByRole("button", { name: "Werte für die CO₂-Ersparnis ändern" }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel(/CO₂ deines Autos/).fill("0");
  await expect(dialog.getByRole("button", { name: "Speichern" })).toBeDisabled();
  await dialog.getByLabel(/CO₂ deines Autos/).fill("225");
  await dialog.getByRole("button", { name: "Speichern" }).click();
  await expect(dialog).toHaveCount(0);
  expect(bodies[0]).toMatchObject({ "co2.car_g_per_km": 225, "co2.grid_g_per_kwh": 344 });
});

test("a CO₂ value set outside the app is not sent along (#792)", async ({ page, api }) => {
  const settings = await demoRequest<Settings>("GET", "/api/settings");
  api.override("/api/settings", { ...settings, locked: ["co2.grid_g_per_kwh"] });
  await open(page, "report");
  await page.getByRole("button", { name: "Werte für die CO₂-Ersparnis ändern" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByLabel(/CO₂ des Netzstroms/)).toBeDisabled();
  await dialog.getByLabel(/CO₂ deines Autos/).fill("120");
  const sent = page.waitForRequest((r) => r.method() === "PUT" && r.url().endsWith("/api/settings"));
  await dialog.getByRole("button", { name: "Speichern" }).click();
  const body = (await sent).postDataJSON();
  expect(body["co2.car_g_per_km"]).toBe(120);
  expect(body).not.toHaveProperty("co2.grid_g_per_kwh");
});
