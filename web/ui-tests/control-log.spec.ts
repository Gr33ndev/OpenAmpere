// SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
// SPDX-License-Identifier: MIT
import { readFile } from "node:fs/promises";
import { expect, layoutProblems, open, test } from "./fixtures";

const NOW = Date.now() / 1000;

/** One entry per kind, in the shapes the server writes now and wrote before #153 (some of them broke the page). */
const ENTRIES = [
  { action: "grid_charging_switch", details: { from: { enabled: true }, to: { enabled: false } }, dry_run: false, result: "ok" },
  { action: "update", details: { from: "0.13.2", to: "0.13.3" }, dry_run: false, result: "manual" },
  { action: "update", details: { from: { version: "0.13.3" }, to: { version: "0.14.0" }, by: "auto" }, dry_run: false, result: "ok" },
  { action: "token_created", details: { name: "Home Assistant", scope: "control" }, dry_run: false, result: "ok" },
  { action: "token_revoked", details: { name: "Home Assistant" }, dry_run: false, result: "ok" },
  { action: "grid_charging", details: { source: "Home Assistant (Zugang für Apps)", to: { enabled: true, target_soc: 80 } },
    dry_run: false, result: "ok" },
  { action: "device_mode", details: { source: "Home Assistant (Zugang für Apps)", device: "heizstab", to: { mode: "boost", hours: 2 } },
    dry_run: false, result: "ok" },
  { action: "export_limit", details: { from: { export_limit_w: 4000 }, to: { export_limit_w: 600 }, source: "Admin (Home Assistant)" },
    dry_run: false, result: "ok" },
  { action: "battery_settings_check", details: { from: { min_soc_on_grid: 20 }, to: { min_soc_on_grid: 15 } }, dry_run: false,
    result: "von einem anderen Gerät überschrieben" },
  { action: "consumer", details: { from: { consumer: "Heizstab", on: false }, to: { consumer: "Heizstab", on: true } }, dry_run: true,
    result: "nicht geschaltet (Testmodus): Überschuss 2600 W", note: "Überschuss 2600 W" },
  // written by 0.23.1 (#315), still in the logs after the rollback (#320)
  { action: "grid_charging_reserve", details: { from: { min_soc_on_grid: 20 }, to: { min_soc_on_grid: 61 } }, dry_run: false, result: "ok" },
  { action: "grid_charging_reserve", details: { from: { min_soc_on_grid: 61 }, to: { min_soc_on_grid: 20 } }, dry_run: false, result: "ok" },
  { action: "grid_charging_reserve", details: { from: { min_soc_on_grid: 61 }, to: { min_soc_on_grid: 35 }, kept: true }, dry_run: false,
    result: "nicht zurückgestellt: die Notstrom-Reserve wurde inzwischen auf 35 % geändert" },
  // #322: changes of the grid charging settings, with the state of charge at the time
  { action: "grid_charging_settings", details: { from: { target_soc: 45, mode: "cheapest", max_price_ct: null },
    to: { target_soc: 35, mode: "window", max_price_ct: 25.5 }, soc: 30 }, dry_run: false, result: "ok" },
  // #351: found at a new address by its serial number
  { action: "inverter_relocated", details: { from: { host: "192.0.2.10" }, to: { host: "192.0.2.20" } }, dry_run: false, result: "ok" },
  // #350: every restored backup, with the switches it changed
  { action: "control_switches", details: { from: {}, to: {} }, dry_run: false, result: "Datensicherung wiederhergestellt" },
  { action: "control_switches", details: { from: { "control.enabled": false }, to: { "control.enabled": true } }, dry_run: false,
    result: "Datensicherung wiederhergestellt" },
  // #509: a FoxESS charging with target AC instead of the battery, while charging goes on
  { action: "grid_charging", details: { from: {}, to: { target: "ac" } }, dry_run: false,
    result: "Lädt mit Ziel Wechselrichter-Ausgang statt Speicher: Der Wechselrichter hat das Ziel Speicher nicht übernommen. "
      + "Scheint die Sonne, regelt der Wechselrichter die Solaranlage ab, sobald der Speicher nichts mehr aufnimmt.",
    note: "Der Wechselrichter hat das Ziel Speicher nicht übernommen" },
  { action: "something_new", details: "not an object", dry_run: false, result: "Fehler: keine Antwort", note: "Fehler: keine Antwort" },
].map((e, i) => ({ ts: NOW - i * 600, ...e }));

test("control log entries read as sentences and can be exported", async ({ page, api }) => {
  api.override("/api/control/log", { entries: ENTRIES });
  await open(page, "more/control");
  const log = page.locator(".log-row");
  await expect(log).toHaveCount(ENTRIES.length);

  for (const text of [
    "Laden aus dem Netz ausgeschaltet.",
    "Update auf Version 0.13.3 gestartet (bisher 0.13.2).",
    "Update auf Version 0.14.0 gestartet (bisher 0.13.3).",
    "Zugang für Apps „Home Assistant“ angelegt. Er darf auch steuern.",
    "Zugang für Apps „Home Assistant“ entfernt.",
    "Laden aus dem Netz eingestellt: eingeschaltet und Ladeziel 80 %.",
    "heizstab für 2 Stunden eingeschaltet.",
    "Einspeisebegrenzung von 4.000 W auf 600 W geändert.",
    "Ein anderes Gerät hat die Speicher-Einstellung geändert: Notstrom-Reserve jetzt 15 % statt 20 %.",
    "Heizstab eingeschaltet.",
    "Notstrom-Reserve für das Laden aus dem Netz vorübergehend von 20 % auf 61 % angehoben.",
    "Notstrom-Reserve nach dem Laden aus dem Netz wieder auf 20 % gestellt (vorübergehend 61 %).",
    "Notstrom-Reserve nach dem Laden aus dem Netz nicht zurückgestellt: Sie wurde inzwischen auf 35 % geändert, dieser Wert bleibt.",
    "Laden aus dem Netz geändert: Laden bis von 45 % auf 35 %, Lade-Art von Günstigste Zeit auf Festes Zeitfenster und Höchstpreis von keiner auf 25,50 ct/kWh. (Ladestand 30 %)",
    "Wechselrichter unter einer neuen Adresse im Heimnetz gefunden: 192.0.2.20 statt 192.0.2.10. OpenAmpere verbindet sich jetzt mit dieser Adresse.",
    "Datensicherung wiederhergestellt.",
    "Datensicherung wiederhergestellt. OpenAmpere darf den Wechselrichter jetzt steuern.",
    "Laden aus dem Netz mit Ziel Wechselrichter-Ausgang statt Speicher: Scheint die Sonne, regelt der Wechselrichter die "
      + "Solaranlage ab, sobald der Speicher nichts mehr aufnimmt.",
    "Sonstige Änderung (something_new).",
  ]) await expect(page.getByText(text, { exact: true })).toBeVisible();
  await expect(page.getByText("automatisch in der Nacht", { exact: false })).toBeVisible();
  await expect(page.getByText("Testmodus – nichts geändert", { exact: false })).toBeVisible();
  await expect(page.getByText("Home Assistant (Zugang für Apps)", { exact: false }).first()).toBeVisible();
  await expect(page.getByText("Admin (Home Assistant)", { exact: false })).toBeVisible(); // through its sidebar (#305)
  // the reason from the server, without repeating what the sentence says
  await expect(page.getByText("Überschuss 2600 W", { exact: true })).toBeVisible();
  await expect(page.getByText("Fehler: keine Antwort", { exact: true })).toBeVisible();
  // the update used to be listed character by character, the trigger as a raw word
  const visible = await page.locator(".log-row > div").allInnerTexts();
  expect(visible.join("\n")).not.toMatch(/\b0: 0|\bmanual\b|→/);
  expect(await layoutProblems(page)).toEqual([]);

  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Protokoll exportieren (CSV)" }).click();
  const file = await download;
  expect(file.suggestedFilename()).toMatch(/^openampere-protokoll-\d{4}-\d{2}-\d{2}\.csv$/);
  const csv = await readFile((await file.path())!, "utf8");
  expect(csv.split("\r\n")[0]).toBe('﻿"Datum";"Uhrzeit";"Ereignis";"Ausgelöst";"Ergebnis";"Hinweis";"Technische Details"');
  expect(csv).toContain('"Laden aus dem Netz ausgeschaltet.";"in der App";"Erledigt"');
  expect(csv.trim().split("\r\n")).toHaveLength(ENTRIES.length + 1);
});

// #440: the simulated control of the FoxESS charger, never written: its own sentences and status
test("simulated wallbox entries say what OpenAmpere would have done", async ({ page, api }) => {
  const simulated = (to: unknown, result: string, note: string) => ({ action: "wallbox", dry_run: true, result, note,
    details: { from: { loadpoint: "Garage" }, to, simulation: true } });
  const entries = [
    simulated({ action: "start", value: { current_a: 8, phases: 3 } }, "Simulation, nicht gesendet: Überschuss 6000 W",
      "Überschuss 6000 W"),
    simulated({ action: "current", value: { current_a: 13, phases: 1 } }, "Simulation, nicht gesendet: Überschuss 3000 W",
      "Überschuss 3000 W"),
    simulated({ action: "stop", value: false }, "Simulation, nicht gesendet: zu wenig Überschuss (500 W)",
      "zu wenig Überschuss (500 W)"),
    // changes of the current at most every 5 minutes, with the range since the entry before (review of #443)
    simulated({ action: "current", value: { current_a: 10, phases: 3, low_a: 8, high_a: 13, minutes: 5 } },
      "Simulation, nicht gesendet: Überschuss 7000 W", "Überschuss 7000 W"),
    simulated({ action: "current", value: { current_a: 6, phases: 1, low_a: 6, high_a: 16, minutes: 1 } },
      "Simulation, nicht gesendet: Überschuss 1400 W", "Überschuss 1400 W"),
    simulated({ action: "current", value: { current_a: 16, phases: 3, low_a: 16, high_a: 16, minutes: 2 } },
      "Simulation, nicht gesendet: Lademodus „Schnell“", "Lademodus „Schnell“"),
  ].map((e, i) => ({ ts: NOW - i * 600, ...e }));
  api.override("/api/control/log", { entries });
  await open(page, "more/control");
  for (const text of [
    "Garage: Simulation – OpenAmpere würde das Laden mit 8 A auf 3 Phasen starten.",
    "Garage: Simulation – OpenAmpere würde mit 13 A auf 1 Phase weiterladen.",
    "Garage: Simulation – OpenAmpere würde das Laden stoppen.",
    "zu wenig Überschuss (500 W)",
    "Garage: Simulation – OpenAmpere würde mit 10 A auf 3 Phasen weiterladen (in den letzten 5 Minuten zwischen 8 und 13 A).",
    "Garage: Simulation – OpenAmpere würde mit 6 A auf 1 Phase weiterladen (in der letzten Minute zwischen 6 und 16 A).",
    "Garage: Simulation – OpenAmpere würde mit 16 A auf 3 Phasen weiterladen.",  // one value: no range
  ]) await expect(page.getByText(text, { exact: true })).toBeVisible();
  await expect(page.getByText("Simulation – nichts an die Wallbox geschrieben", { exact: false })).toHaveCount(6);
  await expect(page.getByText("Testmodus – nichts geändert", { exact: false })).toHaveCount(0);
  expect(await layoutProblems(page)).toEqual([]);
});

// #464: the work mode with the one before; a write that may not have reached the charger is a warning
test("work mode entries say the old and the new mode", async ({ page, api }) => {
  const entry = (result: string, before?: string) => ({ action: "wallbox", dry_run: false, result,
    details: { from: { loadpoint: "Garage", id: "abcd1234", ...(before ? { value: before } : {}) },
      to: { action: "work_mode", value: "controlled" } } });
  api.override("/api/control/log", { entries: [
    { ts: NOW, ...entry("ok", "locked") },
    { ts: NOW - 600, ...entry("unbestätigt: Die Wallbox hat auf die Einstellung nicht geantwortet.") },
  ] });
  await open(page, "more/control");
  await expect(page.getByText("Garage: Betriebsmodus von „Gesperrt“ auf „Gesteuert“ gestellt.", { exact: true })).toBeVisible();
  await expect(page.getByText("Garage: Betriebsmodus „Gesteuert“ eingestellt.", { exact: true })).toBeVisible();
  await expect(page.getByText("Einstellung geändert")).toHaveCount(0);
});

// #671: the current limit of a Weidmüller wallbox with the one before, and its restart
test("current limit and restart entries of a wallbox say what changed", async ({ page, api }) => {
  const entry = (action: string, value: unknown, before?: number) => ({ action: "wallbox", dry_run: false, result: "ok",
    details: { from: { loadpoint: "Einfahrt", id: "abcd1234", ...(before ? { value: before } : {}) }, to: { action, value } } });
  api.override("/api/control/log", { entries: [
    { ts: NOW, ...entry("user_limit", 10, 16) }, { ts: NOW - 60, ...entry("user_limit", 13) },
    { ts: NOW - 120, ...entry("restart", true) }, { ts: NOW - 180, ...entry("user_limit", 0, 16) },
    { ts: NOW - 240, ...entry("user_limit", 0) },
  ] });
  await open(page, "more/control");
  await expect(page.getByText("Einfahrt: Ladestrom der Wallbox von 16 A auf 10 A gestellt.", { exact: true })).toBeVisible();
  await expect(page.getByText("Einfahrt: Ladepause an der Wallbox eingestellt (Ladestrom vorher 16 A).", { exact: true })).toBeVisible();
  await expect(page.getByText("Einfahrt: Ladepause an der Wallbox eingestellt (Ladestrom 0 A).", { exact: true })).toBeVisible();
  await expect(page.getByText("Einfahrt: Ladestrom der Wallbox auf 13 A gestellt.", { exact: true })).toBeVisible();
  await expect(page.getByText("Einfahrt: Wallbox neu gestartet.", { exact: true })).toBeVisible();
  await expect(page.getByText("Einstellung geändert")).toHaveCount(0);
});

// #465: real control switched on and the fallback current set, as sentences
test("real control entries say what changed", async ({ page, api }) => {
  const entry = (action: string, value: unknown) => ({ action: "wallbox", dry_run: false, result: "ok",
    details: { from: { loadpoint: "Garage", id: "abcd1234" }, to: { action, value } } });
  api.override("/api/control/log", { entries: [
    { ts: NOW, ...entry("control", true) }, { ts: NOW - 60, ...entry("prepare", { 12293: 60, 12294: 60 }) },
    { ts: NOW - 120, ...entry("control", false) },
  ] });
  await open(page, "more/control");
  await expect(page.getByText("Garage: Echte Steuerung eingeschaltet.", { exact: false })).toBeVisible();
  await expect(page.getByText("Garage: Ersatzstrom eingestellt.", { exact: false })).toBeVisible();
  await expect(page.getByText("Garage: Echte Steuerung ausgeschaltet.", { exact: false })).toBeVisible();
  await expect(page.getByText("Einstellung geändert")).toHaveCount(0);
});

// #478: a phase switch of real control
test("a phase switch says the phases and the current", async ({ page, api }) => {
  const entry = (phases: number, current: number) => ({ action: "wallbox", dry_run: false, result: "Überschuss 2000 W",
    details: { from: { loadpoint: "Garage", id: "abcd1234" }, to: { action: "phases", value: { phases, current_a: current } } } });
  api.override("/api/control/log", { entries: [{ ts: NOW, ...entry(1, 8) }, { ts: NOW - 60, ...entry(3, 16) }] });
  await open(page, "more/control");
  await expect(page.getByText("Garage: auf 1 Phase mit 8 A gestellt.", { exact: true })).toBeVisible();
  await expect(page.getByText("Garage: auf 3 Phasen mit 16 A gestellt.", { exact: true })).toBeVisible();
});

// #702: holding the battery until the end of the window is not a charge with 0 kW
test("holding the battery reads as such, and so does switching it on", async ({ page, api }) => {
  api.override("/api/control/log", { entries: [
    { ts: NOW, action: "grid_charging", dry_run: false, details: { from: {}, to: { power_w: 0, hold: true }, soc: 80 },
      result: "Speicher wird bis zum Ende des Ladefensters gehalten (Ladeziel 80 % erreicht)" },
    { ts: NOW - 60, action: "grid_charging", dry_run: false, details: { from: {}, to: { soc: 76, held: true } },
      result: "Halten des Speichers beendet: Ladefenster 2–5 Uhr zu Ende" },
    { ts: NOW - 120, action: "grid_charging", dry_run: false, details: { from: {}, to: { power_w: 0, hold: true } },
      result: "Halten abgelehnt: Der Wechselrichter antwortet nicht." },
    { ts: NOW - 240, action: "grid_charging", dry_run: false,
      details: { from: {}, to: { power_w: 0, hold: true, below_ct: 12.5 } },
      result: "Speicher wird gehalten, solange der Strom höchstens 12,5 ct kostet (jetzt 9 ct)" },
    { ts: NOW - 900, action: "grid_charging_settings", dry_run: false, result: "ok",
      details: { from: { hold_below_ct: null }, to: { hold_below_ct: 12.5 } } },
    { ts: NOW - 300, action: "grid_charging", dry_run: false, details: { from: {}, to: { power_w: 0, hold: true } },
      result: "Halten verschoben: Der Wechselrichter hat nicht bestätigt, dass er das Ziel Speicher übernommen hat." },
    { ts: NOW - 600, action: "grid_charging_settings", dry_run: false, result: "ok",
      details: { from: { hold_in_window: false }, to: { hold_in_window: true } } },
  ] });
  await open(page, "more/control");
  await expect(page.getByText("Speicher bis zum Ende des Ladefensters gehalten (0 W).", { exact: false })).toBeVisible();
  await expect(page.getByText("Speicher bis zum Ende des Ladefensters halten eingeschaltet", { exact: false })).toBeVisible();
  await expect(page.getByText("Halten des Speichers beendet (Ladestand 76 %).", { exact: false })).toBeVisible();
  await expect(page.getByText("Speicher halten abgelehnt, Fernsteuerung abgeschaltet.", { exact: false })).toBeVisible();
  await expect(page.getByText("Speicher halten verschoben, der Wechselrichter hat nicht geantwortet.", { exact: false })).toBeVisible();
  await expect(page.getByText("Speicher gehalten, solange der Strom höchstens 12,50 ct/kWh kostet (0 W).", { exact: false })).toBeVisible();
  await expect(page.getByText("Preis zum Halten des Speichers von keiner auf 12,50 ct/kWh", { exact: false })).toBeVisible();
  await expect(page.getByText("0 kW")).toHaveCount(0);
  await expect(page.getByText("geladen", { exact: false })).toHaveCount(0); // a hold charged nothing
});

// #732: the charging window in quarter hours; whole hours read as before
test("charging window times in quarter hours", async ({ page, api }) => {
  api.override("/api/control/log", { entries: [
    { ts: NOW, action: "grid_charging_settings", dry_run: false, result: "ok",
      details: { from: { window_start: 22, window_end: 6 }, to: { window_start: 22.25, window_end: 5.75 } } },
  ] });
  await open(page, "more/control");
  await expect(page.getByText("Ladefenster ab von 22 Uhr auf 22:15 Uhr", { exact: false })).toBeVisible();
  await expect(page.getByText("Ladefenster bis von 6 Uhr auf 5:45 Uhr", { exact: false })).toBeVisible();
});
