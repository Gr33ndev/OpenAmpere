// SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
// SPDX-License-Identifier: MIT
import type { Device } from "../src/api";
import { demoRequest } from "../src/demo/server";
import { expect, layoutProblems, open, test } from "./fixtures";

// #751: a Shelly energy meter in front of the heat pump is set up, checked and saved; OpenAmpere only reads it
test("a Shelly energy meter is set up, checked and saved", async ({ page, api }) => {
  await open(page, "more/submeters");
  await expect(page.getByText("Noch kein Messgerät eingerichtet.")).toBeVisible();
  await page.getByRole("button", { name: "Messgerät hinzufügen" }).click();
  await expect(page.getByLabel("Name")).toHaveValue("Wärmepumpe");
  await expect(page.getByText("schaltet hier nichts")).toBeVisible();
  const check = page.getByRole("button", { name: "Messwert abfragen" });
  await expect(check).toBeDisabled(); // no address yet
  await page.getByLabel("IP-Adresse des Shelly").fill("192.168.178.41");
  api.override("/api/submeters/test", { power_w: 2000 });
  const tested = page.waitForRequest((r) => r.url().endsWith("/api/submeters/test"));
  await check.click();
  expect((await tested).postDataJSON()).toEqual({ name: "Wärmepumpe", host: "192.168.178.41", kind: "shelly_em", channel: 0,
    heat_pump: true, enabled: true, consumer: "" });
  await expect(page.getByText("Der Shelly antwortet: gerade 2,00 kW.")).toBeVisible();
  expect(await layoutProblems(page)).toEqual([]);

  const saved = { id: "wp", name: "Wärmepumpe", host: "192.168.178.41", kind: "shelly_em", channel: 0, heat_pump: true, enabled: true,
    consumer: "", reading: { power_w: null, error: null, at: 0 } };
  api.override("/api/submeters", { meters: [saved] });
  const sent = page.waitForRequest((r) => r.url().endsWith("/api/submeters") && r.method() === "PUT");
  await page.getByRole("button", { name: "Speichern" }).click();
  expect((await sent).postDataJSON()).toEqual({ meters: [{ name: "Wärmepumpe", host: "192.168.178.41", kind: "shelly_em",
    channel: 0, heat_pump: true, enabled: true, consumer: "" }] });
  await expect(page.getByRole("button", { name: /Wärmepumpe.*192\.168\.178\.41/ })).toBeVisible();
});

// #778: a Shelly 3EM of the first generation is chosen under "Erweitert"; the sum of its phases needs no channel
test("a first-generation Shelly 3EM is read as a whole or by channel", async ({ page, api }) => {
  await open(page, "more/submeters");
  await page.getByRole("button", { name: "Messgerät hinzufügen" }).click();
  await page.getByLabel("IP-Adresse des Shelly").fill("192.168.178.41");
  await page.getByText("Erweitert").click();
  await expect(page.getByLabel(/^Kanal/)).toBeVisible();
  await page.getByLabel("Messart des Shelly").selectOption({ label: "Shelly 3EM, 1. Generation (alle drei Phasen)" });
  await expect(page.getByLabel(/^Kanal/)).toHaveCount(0);
  api.override("/api/submeters/test", { power_w: 2000 });
  const tested = page.waitForRequest((r) => r.url().endsWith("/api/submeters/test"));
  await page.getByRole("button", { name: "Messwert abfragen" }).click();
  expect((await tested).postDataJSON()).toMatchObject({ kind: "shelly_3em_gen1", channel: 0 });
  await expect(page.getByText("Der Shelly antwortet: gerade 2,00 kW.")).toBeVisible();
  await page.getByLabel("Messart des Shelly").selectOption({ label: "Shelly 3EM oder EM, 1. Generation (ein Kanal)" });
  await expect(page.getByLabel(/^Kanal/)).toBeVisible();
  expect(await layoutProblems(page)).toEqual([]);
});

// #751: the measured heat pump has a card of its own on the devices tab, without anything to switch
test("a measured heat pump shows its power on the devices tab", async ({ page, api }) => {
  const base = await demoRequest<{ devices: Device[]; today_wh: Record<string, number> }>("GET", "/api/devices");
  const pump = { key: "m:wp", id: "wp", source: "meter", name: "Wärmepumpe", kind: "heat_pump", enabled: true, power_w: 1850,
    active: true, on: null, temperature_c: null, target_c: null, status: null, error: null, override: null, connected: null,
    soc: null, range_km: null } as Device;
  const failing = { ...pump, key: "m:sauna", id: "sauna", name: "Sauna", kind: "switch", power_w: 0, active: false,
    error: "Messgerät nicht erreichbar: keine Antwort vom Gerät." } as Device;
  api.override("/api/devices", { ...base, devices: [...base.devices, pump, failing], today_wh: { ...base.today_wh, "m:wp": 12_400 } });
  await open(page, "devices");
  await expect(page.getByText("Gemessene Geräte")).toBeVisible();
  const card = page.locator(".card.device-card", { hasText: "Wärmepumpe" });
  await expect(card).toContainText("1,85 kW");
  await expect(card).toContainText("Heute: 12,40 kWh");
  await expect(card.getByRole("radio")).toHaveCount(0); // nothing to switch
  await expect(page.locator(".card.device-card", { hasText: "Sauna" })).toContainText("keine Antwort vom Gerät");
  expect(await layoutProblems(page)).toEqual([]);

  // an idle heat pump reads as measured and off on the overview, not as waiting for surplus
  const status = await demoRequest<{ devices: Record<string, unknown> }>("GET", "/api/status");
  api.override("/api/status", { ...status, devices: { ...status.devices, items: [{ ...pump, power_w: 0, active: false }] } });
  await open(page, "");
  await page.reload();
  await expect(page.getByText("gemessen, gerade aus")).toBeVisible();
  await expect(page.getByText("wartet auf Überschuss")).toHaveCount(0);
  expect(await layoutProblems(page)).toEqual([]);

  // a meter that does not answer shows its error on "My system", never "off" (#752)
  api.override("/api/status", { ...status, devices: { ...status.devices, items: [failing] } });
  await open(page, "installation");
  await page.reload();
  await expect(page.getByText("keine Antwort vom Gerät")).toBeVisible();
  await expect(page.getByText("gemessen, gerade aus")).toHaveCount(0);
});
