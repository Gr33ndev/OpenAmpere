// SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
// SPDX-License-Identifier: MIT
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
