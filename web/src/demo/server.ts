// SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
// SPDX-License-Identifier: MIT
/** Answers the app's API requests inside the browser for the public demo. Nothing leaves the browser,
 *  nothing is saved: every change is refused with a friendly message. */

import { BATTERY_WH, CAR_KWH, dayStart, energyOf, firstDayStart, KWP, stepsBetween, stepsOf, STEP_S, type Energy, type Step } from "./model";

export const DEMO_WRITE_MESSAGE = "Das ist nur die Demo, hier lässt sich nichts ändern. Für deine eigene Anlage installierst du OpenAmpere.";

const RATED_W = 10_000;
const PRICE_CT = 35;
const FEED_IN_CT = 8.11; // EEG rate of the demo plant (9.8 kWp, commissioned 05/2024)
const COMMISSIONED = "2024-05-15";
const BASE_FEE_EUR_MONTH = 13.7;
const INPUT_NAMES = ["Süddach", "Westdach"];
const QUARTER = 900;

const now = () => Date.now() / 1000;
const nextDay = (start: number) => dayStart(new Date((start + 86400 + 7200) * 1000));

function parseDay(value: string | null): Date {
  if (!value) return new Date();
  const [y, m, d] = value.split("-").map(Number);
  return new Date(y, m - 1, d || 1);
}

function bounds(period: string, date: string | null): [number, number] {
  const d = parseDay(date);
  if (period === "week") {
    const monday = new Date(d.getFullYear(), d.getMonth(), d.getDate() - ((d.getDay() + 6) % 7));
    return [monday.getTime() / 1000, new Date(monday.getFullYear(), monday.getMonth(), monday.getDate() + 7).getTime() / 1000];
  }
  if (period === "month") {
    return [new Date(d.getFullYear(), d.getMonth(), 1).getTime() / 1000, new Date(d.getFullYear(), d.getMonth() + 1, 1).getTime() / 1000];
  }
  if (period === "year") return [new Date(d.getFullYear(), 0, 1).getTime() / 1000, new Date(d.getFullYear() + 1, 0, 1).getTime() / 1000];
  if (period === "all") return [firstDayStart(), nextDay(dayStart(new Date()))];
  const start = dayStart(d);
  return [start, nextDay(start)];
}

function bucket(ts: number, resolution: string): number {
  const d = new Date(ts * 1000);
  if (resolution === "15m") return Math.floor(ts / QUARTER) * QUARTER;
  if (resolution === "60m") return new Date(d.getFullYear(), d.getMonth(), d.getDate(), d.getHours()).getTime() / 1000;
  if (resolution === "day") return dayStart(d);
  if (resolution === "year") return new Date(d.getFullYear(), 0, 1).getTime() / 1000;
  return new Date(d.getFullYear(), d.getMonth(), 1).getTime() / 1000;
}

function ratios(e: Energy) {
  return {
    autarky: e.load ? Math.max(0, 1 - e.grid_import / e.load) : null,
    self_consumption: e.pv ? Math.max(0, 1 - e.grid_export / e.pv) : null,
  };
}

const round2 = (v: number) => Math.round(v * 100) / 100;

function money(e: Energy, days = 0) {
  const feedIn = (e.grid_export * FEED_IN_CT) / 100_000, grid = (e.grid_import * PRICE_CT) / 100_000;
  const baseFee = (BASE_FEE_EUR_MONTH * 12) / 365 * days;
  return {
    savings_eur: round2((Math.max(0, e.load - e.grid_import) * PRICE_CT + e.grid_export * FEED_IN_CT) / 100_000),
    feed_in_eur: round2(feedIn), grid_cost_eur: round2(grid), base_fee_eur: round2(baseFee),
    net_cost_eur: round2(grid + baseFee - feedIn), incomplete: false,
  };
}

function current(): Step | null {
  const steps = stepsOf(dayStart(new Date()));
  return steps[steps.length - 1] ?? null;
}

function totals(): Energy {
  const e = energyOf(stepsBetween(firstDayStart(), now()));
  return { ...e, pv: e.pv + 18_400_000, load: e.load + 15_100_000, grid_import: e.grid_import + 6_200_000,
    grid_export: e.grid_export + 7_900_000 };
}

let totalsCache: { at: number; value: Energy } | null = null;
function cachedTotals(): Energy {
  if (!totalsCache || now() - totalsCache.at > 300) totalsCache = { at: now(), value: totals() };
  return totalsCache.value;
}

export function snapshot() {
  const s = current();
  if (!s) return null;
  const wobble = (v: number, f = 0.04) => Math.round(v * (1 + (Math.random() - 0.5) * f));
  const pv1 = wobble(s.pv1), pv2 = wobble(s.pv2), house = wobble(s.load, 0.06);
  const pv = pv1 + pv2;
  const battery = s.battery;
  const soc = Math.round(s.soc);
  const lifetime = cachedTotals();
  const today = energyOf(stepsOf(dayStart(new Date())));
  return {
    timestamp: now(),
    pv_power: pv,
    house_power: house,
    grid_power: house - pv - battery,
    battery_power: battery,
    battery_soc: soc,
    // two inverters, each with a battery of the same size (#619): the first one with the main roof, the garage with the
    // second array; the values above are their sum
    inverters: [
      { id: "main", name: "Haus", connected: true, pv_power: pv1, pv_external_power: null, battery_power: Math.round(battery / 2),
        battery_soc: Math.min(100, soc + 2), grid_power: house - pv - battery, alarms: [] },
      { id: "wr2", name: "Garage", connected: true, pv_power: pv2, pv_external_power: null,
        battery_power: battery - Math.round(battery / 2), battery_soc: Math.max(0, soc - 2), grid_power: house - pv - battery, alarms: [] },
    ],
    pv_inputs: [
      { power: pv1, voltage: pv1 ? 520 + Math.random() * 20 : 0, current: pv1 ? Math.round((pv1 / 530) * 100) / 100 : 0 },
      { power: pv2, voltage: pv2 ? 380 + Math.random() * 20 : 0, current: pv2 ? Math.round((pv2 / 390) * 100) / 100 : 0 },
    ],
    temperatures: { inverter: s.tInverter, ambient: Math.round((s.tInverter - 9) * 10) / 10, battery: s.tBattery,
      battery_cell_max: s.tBattery + 0.8, battery_cell_min: s.tBattery - 0.6 },
    battery_temperature: s.tBattery,
    battery_soh: 98,
    inverter_state: 2,
    off_grid: false,
    alarms: [0, 0, 0],
    totals: { ...lifetime, consumption: lifetime.load },
    today: { ...today, consumption: today.load },
  };
}

/** Demo wallbox from the simulation (in the real app this comes from evcc). */
function wallbox() {
  const s = current();
  const charging = !!s && s.car > 0;
  const session = stepsOf(dayStart(new Date())).reduce((sum, x) => sum + (x.car * STEP_S) / 3600, 0);
  return {
    id: 1, title: "Carport", heating: false, mode: "pv", connected: !!s?.carConnected, charging, enabled: charging,
    power_w: s?.car ?? 0, session_wh: Math.round(session), session_solar_pct: 100, vehicle_name: "egolf",
    vehicle_title: "e-Golf", soc: s?.carSoc ?? null, range_km: s ? Math.round(s.carSoc * 2.6) : null, limit_soc: 80, phases: 1,
    pv_action: charging ? "inactive" : "enable", pv_remaining_s: null, remaining_s: charging ? 5400 : null,
    plan_active: false, plan_time: null, plan_soc: null, min_soc: 20, vehicle_capacity_kwh: CAR_KWH,
  };
}

/** Demo heating rod from the simulation. */
function heatingRod() {
  const s = current();
  const power = s?.rod ?? 0;
  return { on: power > 0, power, temperature: s?.water ?? null };
}

function deviceItems() {
  const rod = heatingRod();
  const car = wallbox();
  return [
    { key: "evcc:1", id: 1, source: "evcc", name: "Carport", kind: "wallbox", enabled: true, power_w: car.power_w,
      active: car.charging, on: car.charging, temperature_c: null, target_c: null, status: null, error: null, override: null,
      connected: car.connected, soc: car.connected ? car.soc : null, range_km: car.connected ? car.range_km : null },
    { key: "c:demo1", id: "demo1", source: "openampere", name: "Heizstab", kind: "heating_rod", enabled: true,
      power_w: rod.power, active: rod.on, on: rod.on, temperature_c: rod.temperature, target_c: 60,
      status: rod.on ? "heizt" : (rod.temperature ?? 0) >= 60 ? "Wasser hat Zieltemperatur" : "Bereitschaft",
      error: null, override: null, connected: null },
  ];
}

const DEVICE_LABELS = [{ key: "evcc:1", name: "Carport", kind: "wallbox" }, { key: "c:demo1", name: "Heizstab", kind: "heating_rod" }];

function devices() {
  const today = stepsOf(dayStart(new Date()));
  const h = STEP_S / 3600;
  return { devices: deviceItems(), evcc: { configured: true, error: null }, priority: "wallbox_first",
    today_wh: { "evcc:1": today.reduce((a, x) => a + x.car * h, 0), "c:demo1": today.reduce((a, x) => a + x.rod * h, 0) } };
}

function devicesEnergy(q: URLSearchParams) {
  const period = q.get("period") ?? "day";
  const resolution = q.get("resolution") ?? "60m";
  const [from, to] = bounds(period, q.get("date"));
  const h = STEP_S / 3600;
  const groups = new Map<number, [number, number]>();
  for (const s of stepsBetween(from, to)) {
    const key = bucket(s.ts, resolution);
    const v = groups.get(key) ?? [0, 0];
    groups.set(key, [v[0] + s.car * h, v[1] + s.rod * h]);
  }
  const entries = [...groups.entries()].map(([ts, values]) => ({ ts, values }));
  const totals_wh = [entries.reduce((a, e) => a + e.values[0], 0), entries.reduce((a, e) => a + e.values[1], 0)];
  return { period, resolution, from, to, devices: DEVICE_LABELS, totals_wh, entries };
}

function devicesPower(q: URLSearchParams) {
  const [from, to] = bounds("day", q.get("date"));
  return { from, to, step: STEP_S, devices: DEVICE_LABELS,
    entries: stepsBetween(from, to).map((s) => ({ ts: s.ts, values: [s.car, s.rod] })) };
}

const settings = {
  values: {
    "inverter.driver": "auto", "inverter.host": "wechselrichter.local", "inverter.port": 502, "inverter.unit": 0,
    "inverter.register_map": "auto", "inverter.read_function": "auto", "inverter.poll_interval": 10,
    "inverter.timeout": 3, "inverter.connection_mode": "persistent", "inverter.reclaim_slot": false, "storage.raw_retention_days": 30,
    "inverter.name": "Haus", "inverter.capacity_kwh": BATTERY_WH / 2000,
    inverters: [{ id: "wr2", name: "Garage", driver: "saj", host: "garage-speicher.local", port: 502, unit: 0, register_map: "auto",
      read_function: "auto", timeout: 3, connection_mode: "persistent", capacity_kwh: BATTERY_WH / 2000, own_grid: false,
      in_first: false, no_battery: false, rated_power_w: 0, rated_power_reported_w: 0 }],
    "control.enabled": true, "control.dry_run": true, "tariff.electricity_price_ct": PRICE_CT, "tariff.feed_in_ct": FEED_IN_CT,
    "tariff.feed_in_auto": true, "tariff.feed_in_full": false, "pv.commissioning_date": COMMISSIONED,
    timezone: "Europe/Berlin", "pv.input_names": INPUT_NAMES, "pv.hidden_inputs": [], "pv.external": false, "pv.external_name": "", "pv.installed_kwp": KWP, "grid.feed_in_rule": "limit_60",
    "grid.rated_power_w": 0, "grid.rated_power_reported_w": 0, "grid.energy_from_power": false, "grid.section_14a": false,
    "notify.ntfy_url": "https://ntfy.sh/openampere-demo4xk7qm2p",
    "notify.mail_host": "", "notify.mail_port": 587, "notify.mail_security": "starttls", "notify.mail_user": "",
    "notify.mail_from": "", "notify.mail_to": [], "notify.on_unreachable": true, "notify.on_alarm": true, "notify.on_overwritten": true,
    "notify.on_battery_full": false, "notify.on_cheap_power": false, "notify.on_firmware": true,
    "notify.on_battery_health": true, "notify.on_off_grid": true, "notify.on_storage": true, "notify.on_wallbox": false, "battery.capacity_kwh": BATTERY_WH / 1000, "battery.max_charge_kw": 8.5, "updates.check": false, "updates.auto": false,
    "co2.grid_g_per_kwh": 344, "co2.car_g_per_km": 165,
    "evcc.url": "http://evcc.local:7070", "evcc.priority": "wallbox_first",
    "meter.provider": "netze_bw", "meter.username": "demo@example.org", "meter.host": "", "meter.meter_ids": [],
    "log.level": "info", "server.allowed_hosts": [],
  },
  secrets: { "cloud.api_key": { set: false, hint: null }, "notify.ntfy_token": { set: false, hint: null },
    "notify.mail_password": { set: false, hint: null },
    "evcc.password": { set: false, hint: null }, "meter.password": { set: true, hint: null },
    "inverter.token": { set: false, hint: null }, "inverter.cert_sha256": { set: false, hint: null } },
  locked: [],
  hidden: [], // the demo is always logged in (see /api/auth/status)
  revision: 1,
};

const DEMO_DEVICE = { manufacturer: "FoxESS", model: "H3-10.0-Smart (Demo)", serial: "DEMO000001", firmware: "1.50 / 1.20",
  register_map: "foxess_h3_new", driver: "foxess", unit: 247, rated_power_w: RATED_W, supports_control: true, energy_step_wh: 10 };

function status() {
  const latest = current();
  return {
    version: "Demo", configured: true, connected: true, last_error: null, last_update: latest ? now() : null,
    stale: false, poll_interval: 10, relocated: null, database: { damaged: null, restored: null, rollback: null, ha_backup: null }, timezone: "Europe/Berlin", web_build: null, clock_wrong: false,
    devices: { grid_charging: false, items: deviceItems() },
    device: DEMO_DEVICE,
    inverters: [
      { id: "main", name: "Haus", connected: true, last_error: null, wrong_device: null, device: DEMO_DEVICE,
        capacity_kwh: BATTERY_WH / 2000, own_grid: false },
      { id: "wr2", name: "Garage", connected: true, last_error: null, wrong_device: null, stale: false,
        device: { manufacturer: "SAJ", model: "H2-8K-T2 (Demo)", serial: "DEMO000002", firmware: "1.05", register_map: null,
          driver: "saj", unit: 1, rated_power_w: 8000, supports_control: true, work_modes: ["self_use", "backup"],
          backup_reserve: true },
        capacity_kwh: BATTERY_WH / 2000, own_grid: false },
    ],
    energy_step_wh: 10,
    control: { enabled: true, dry_run: true },
    storage: { failing_since: null, error: null, free_bytes: 24e9, low_space: false }, overwritten: null,
    firmware: { serial: "DEMO000001", firmware: "1.50 / 1.20", since: dayStart(new Date()) - 41 * 86400,
      history: [{ ts: dayStart(new Date()) - 41 * 86400 + 52_000, old: "1.48 / 1.20", new: "1.50 / 1.20" }] },
  };
}

function energySummary(q: URLSearchParams) {
  const period = q.get("period") ?? "day";
  const [from, to] = bounds(period, q.get("date"));
  const steps = stepsBetween(from, to);
  const e = energyOf(steps);
  return { period, from, to, quarters: Math.ceil(steps.length / 3), partial_since: null, energy_wh: e, ...ratios(e),
    ...(period === "all" ? { inverter_pv_wh: cachedTotals().pv } : {}),
    money: money(e, Math.max(0, Math.min(to, now()) - from) / 86400) };
}

function co2() {
  const { "co2.grid_g_per_kwh": grid, "co2.car_g_per_km": car } = settings.values;
  const total = cachedTotals().pv;
  const kg = (wh: number) => wh * grid / 1e6;
  const [from, to] = bounds("year", null);
  const year = kg(energyOf(stepsBetween(from, to)).pv);
  return { pv_wh: total, since: new Date().getFullYear() - 3, co2_kg: kg(total), year_co2_kg: year, year: new Date().getFullYear(),
    year_from: null, beech_kg_per_year: 12.5, beeches: kg(total) / 12.5, year_km: year * 1000 / car, grid_g_per_kwh: grid, car_g_per_km: car };
}

function energyTimeline(q: URLSearchParams) {
  const period = q.get("period") ?? "day";
  const resolution = q.get("resolution") ?? "15m";
  const [from, to] = bounds(period, q.get("date"));
  const groups = new Map<number, Step[]>();
  for (const s of stepsBetween(from, to)) {
    const key = bucket(s.ts, resolution);
    const group = groups.get(key);
    if (group) group.push(s); // not a new list per step: a year has 100,000 of them (#791)
    else groups.set(key, [s]);
  }
  const entries = [...groups.entries()].map(([ts, steps]) => ({ ts, ...energyOf(steps), soc: steps[steps.length - 1].soc }));
  return { period, resolution, from, to, entries };
}

function powerTimeline(q: URLSearchParams) {
  const [from, to] = bounds("day", q.get("date"));
  return { from, to, step: STEP_S, entries: stepsBetween(from, to).map((s) => ({ ts: s.ts, pv: s.pv, house: s.load, grid: s.grid,
    battery: s.battery, soc: s.soc })) };
}

function pvInputs(q: URLSearchParams) {
  const period = q.get("period") ?? "day";
  const mode = q.get("mode") ?? "energy";
  const [from, to] = bounds(period, q.get("date"));
  const steps = stepsBetween(from, to);
  const h = STEP_S / 3600;
  const totals_wh = [steps.reduce((a, s) => a + s.pv1 * h, 0), steps.reduce((a, s) => a + s.pv2 * h, 0)];
  if (mode === "power") {
    return { mode, labels: INPUT_NAMES, totals_wh, entries: steps.map((s) => ({ ts: s.ts, values: [s.pv1, s.pv2] })) };
  }
  const groups = new Map<number, [number, number]>();
  for (const s of steps) {
    const key = bucket(s.ts, q.get("resolution") ?? "60m");
    const v = groups.get(key) ?? [0, 0];
    groups.set(key, [v[0] + s.pv1 * h, v[1] + s.pv2 * h]);
  }
  return { mode, labels: INPUT_NAMES, totals_wh, entries: [...groups.entries()].map(([ts, values]) => ({ ts, values })) };
}

function temperatures(q: URLSearchParams) {
  const [from, to] = bounds("day", q.get("date"));
  return { entries: stepsBetween(from, to).map((s) => ({ ts: s.ts, inverter: s.tInverter, battery: s.tBattery,
    cell_max: s.tBattery + 0.8, cell_min: s.tBattery - 0.6 })) };
}

/** Battery health from the simulation: the same numbers the real app derives from the inverter counters. */
function batteryHealth() {
  const totals = cachedTotals();
  const month = stepsBetween(now() - 30 * 86400, now());
  const hottest = month.reduce((a, s) => (s.tBattery > a.tBattery ? s : a), month[0]);
  const coldest = month.reduce((a, s) => (s.tBattery < a.tBattery ? s : a), month[0]);
  const inverter = month.reduce((a, s) => (s.tInverter > a.tInverter ? s : a), month[0]);
  const s = current();
  return {
    capacity_kwh: BATTERY_WH / 1000, charged_kwh: totals.battery_charge / 1000, discharged_kwh: totals.battery_discharge / 1000,
    cycles: totals.battery_discharge / BATTERY_WH, efficiency_pct: (totals.battery_discharge / totals.battery_charge) * 100,
    soh_pct: 98, cell_max_now_c: s ? s.tBattery + 0.8 : null, cell_min_now_c: s ? s.tBattery - 0.6 : null,
    spread_now_c: s ? 1.4 : null, days: 30, warning: null,
    extremes: {
      cell_max: { value: hottest.tBattery + 0.8, ts: hottest.ts }, cell_min: { value: coldest.tBattery - 0.6, ts: coldest.ts },
      spread: { value: 1.9, ts: hottest.ts }, inverter: { value: inverter.tInverter, ts: inverter.ts },
      battery: { value: hottest.tBattery, ts: hottest.ts },
    },
  };
}

// typical share of a year's energy per month (%), as in the real app (billing.py)
const TYPICAL = { export: [2, 4, 8, 11, 13, 14, 14, 12, 9, 6, 4, 3], import: [13, 11, 9, 7, 6, 5, 5, 6, 7, 9, 10, 12] };
const PREPAYMENTS = { import: [{ from: "2026-01", eur: 58 }], export: [{ from: "2025-07", eur: 9 }, { from: "2026-03", eur: 10 }] };

/** Annual bill forecast for the calendar year, simplified from the real app (billing.py). */
/** Local date (YYYY-MM-DD) a number of days from today. */
const isoDay = (offset: number) => { const d = new Date(Date.now() + offset * 86_400_000);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };

function billing() {
  const today = new Date();
  const start = new Date(today.getFullYear(), 0, 1);
  const days = (Date.now() - start.getTime()) / 86_400_000;
  const e = energyOf(stepsBetween(start.getTime() / 1000, now()));
  const passed = (kind: "import" | "export") => TYPICAL[kind].slice(0, today.getMonth()).reduce((a, v) => a + v, 0)
    + TYPICAL[kind][today.getMonth()] * (today.getDate() - 0.5) / 31;
  const year = (kind: "import" | "export") => {
    const kwh = (kind === "import" ? e.grid_import : e.grid_export) / 1000;
    const price = (kind === "import" ? PRICE_CT : FEED_IN_CT) / 100;
    const fee = kind === "import" ? (BASE_FEE_EUR_MONTH * 12) / 365 : 0;
    const soFar = kwh * price + fee * days;
    const restKwh = kwh * (100 - passed(kind)) / passed(kind);
    const projected = soFar + restKwh * price + fee * (365 - days);
    const amount = (m: number) => {
      const key = `${today.getFullYear()}-${String(m + 1).padStart(2, "0")}`;
      return PREPAYMENTS[kind].filter((p) => p.from <= key).slice(-1)[0]?.eur ?? 0;
    };
    const paid = Array.from({ length: today.getMonth() + 1 }, (_, m) => amount(m)).reduce((a, v) => a + v, 0);
    const yearly = Array.from({ length: 12 }, (_, m) => amount(m)).reduce((a, v) => a + v, 0);
    const sign = kind === "import" ? 1 : -1;
    const monthDays = new Date(today.getFullYear(), today.getMonth() + 1, 0).getDate();
    const paidToDate = paid - amount(today.getMonth()) * (1 - (today.getDate() - 0.5) / monthDays);
    // the grid operator's meter until two days ago (#60)
    const meter = { source: "Netze BW", from: `${today.getFullYear()}-01-01`, until: isoDay(-2), kwh: Math.round(kwh * 0.99),
      deviation_percent: kind === "import" ? -1.8 : -2.4 };
    return { paid_to_date_eur: round2(paidToDate), balance_today_eur: round2(sign * (paidToDate - soFar)), missing_days: 0, meter, from: `${today.getFullYear()}-01-01`, to: `${today.getFullYear() + 1}-01-01`, months_paid: today.getMonth() + 1,
      paid_eur: paid, yearly_payments_eur: yearly, so_far_kwh: Math.round(kwh), so_far_eur: round2(soFar),
      estimated_before: null, projected_kwh: Math.round(kwh + restKwh), projected_eur: round2(projected), method: "last_year",
      balance_now_eur: round2(sign * (paid - soFar)), balance_end_eur: round2(sign * (yearly - projected)),
      fitting_payment_eur: Math.round(projected / 12), incomplete: false };
  };
  return { settings: { import: { start_month: 1, payments: PREPAYMENTS.import }, export: { start_month: 1, payments: PREPAYMENTS.export } },
    status: { import: year("import"), export: year("export") } };
}

/** Exchange price model: cheap at noon and at night, expensive in the evening (ct/kWh incl. surcharge). */
function priceAt(ts: number): number {
  const d = new Date(ts * 1000);
  const hour = d.getHours() + d.getMinutes() / 60;
  return Math.round((26 + 7 * Math.sin(((hour - 13) / 24) * 2 * Math.PI) * -1 + (hour > 17 && hour < 21 ? 6 : 0)
    - (hour > 11 && hour < 15 ? 6 : 0)) * 100) / 100;
}

function prices(q: URLSearchParams) {
  const [from, to] = bounds("day", q.get("date"));
  const entries = [];
  for (let ts = from; ts < to; ts += QUARTER) entries.push({ ts, ct: priceAt(ts), exchange_eur_mwh: null });
  // the next day's prices are known in the demo, fetched at the start of the current hour (#654)
  const fetched = Math.floor(now() / 3600) * 3600;
  return { kind: "dynamic", feed_in_ct: FEED_IN_CT, fixed_ct: null, entries, next_day: true,
    fetch: { last_ok: fetched, last_error: null, failing_since: null, error: null } };
}

function charging() {
  return {
    settings: { enabled: false, mode: "cheapest", target_soc: 80, ready_by: 6, window_start: 22, window_end: 6,
      max_price_ct: null, power_w: 3000, battery_kwh: BATTERY_WH / 1000, legal_confirmed: false, hold_in_window: false,
      hold_below_ct: null, every_below_max: false },
    holding: false, hold_possible: true,
    active: false, last_error: null, plan: { quarters: [], reason: "Laden aus dem Netz ist aus" },
  };
}

function consumers() {
  const rod = heatingRod();
  return { consumers: [{ id: "demo1", name: "Heizstab", kind: "mypv", host: "heizstab.local", port: 502, unit: 1, channel: 0,
    url_on: "", url_off: "", power_w: 3000, min_power_w: 500, min_on_min: 0, min_off_min: 0, battery_min_soc: 50,
    price_limit_ct: null, enabled: true, addresses_lost: false,
    state: { on: rod.on, power_w: rod.power, since: now() - 1800, error: null, temperature_c: rod.temperature, target_c: 60,
      status: rod.on ? "heizt" : (rod.temperature ?? 0) >= 60 ? "Wasser hat Zieltemperatur" : "Bereitschaft", actual_w: rod.power } }] };
}

const FOX_MODES = ["manual", "off", "pv", "minpv", "now"] as const;
type FoxMode = (typeof FOX_MODES)[number];
/** The demo's FoxESS charger: its charging mode can be chosen, the control is only simulated anyway (#440). */
const fox: { mode: FoxMode; currents: Partial<Record<FoxMode, number>> } = { mode: "manual", currents: {} };

/** What the simulated control of the FoxESS charger would do with the demo's solar surplus, like native.py: the
 *  lowest step on one phase up to below 6 A on three phases (about 4.1 kW), then three phases, at most the chosen
 *  current; in solar mode only from 6 A on one phase plus a margin. */
function foxPlan() {
  if (fox.mode === "manual") return null;
  const off = (state: string) => ({ state, current_a: null, phases: null, power_w: 0 });
  if (fox.mode === "off") return off("off");
  const limit = Math.min(16, fox.currents[fox.mode] ?? 16);
  const s = snapshot();
  const surplus = s ? Math.max(0, s.pv_power - s.house_power) : 0;
  if (fox.mode === "pv" && surplus < 6 * 230 + 200) return off("no_surplus");
  const phases = fox.mode === "now" || surplus >= 6 * 230 * 3 ? 3 : 1;
  const current = fox.mode === "now" ? limit : Math.max(6, Math.min(limit, Math.floor(surplus / (230 * phases))));
  return { state: "charging", current_a: current, phases, power_w: current * phases * 230 };
}

function setFoxMode(body: unknown) {
  const { mode, current_a } = (body ?? {}) as { mode?: FoxMode; current_a?: number };
  if (!mode || !FOX_MODES.includes(mode)) throw new Error("Unbekannter Lademodus.");
  fox.mode = mode;
  if (typeof current_a === "number") fox.currents = { ...fox.currents, [mode]: current_a };
  return nativeWallboxes();
}

/** The work mode of the FoxESS charger (#464): the demo answers as an installation in test mode, which logs the change
 *  and keeps the charger's mode. */
const foxWorkMode = "controlled";
function setFoxWorkMode(body: unknown) {
  const { mode } = (body ?? {}) as { mode?: string };
  if (!mode || !["controlled", "plug_and_charge", "locked"].includes(mode)) throw new Error("Unbekannter Betriebsmodus.");
  return { dry_run: true, work_mode: foxWorkMode, ...nativeWallboxes() };
}

/** The few changes the demo takes: the simulated charging mode of the FoxESS charger (#440), which writes nothing in
 *  a real installation either, and its work mode (#464), answered as in test mode. */
const CHANGES: Record<string, (body: unknown) => unknown> = { "/api/wallboxes/demo0003/mode": setFoxMode,
  "/api/wallboxes/demo0003/work-mode": setFoxWorkMode };

/** A portable wallbox OpenAmpere controls itself: unplugged, as it is most of the time. And a FoxESS charger
 *  OpenAmpere only shows (#439), with a car plugged in that waits for the charger's app; its charging modes are a
 *  simulation (#440). */
function nativeWallboxes() {
  const away = Math.floor(Date.now() / 1000) - 3 * 3600;
  const updated = Math.floor(Date.now() / 1000) - 5;
  return { max: 4, search: true, models: [
    { key: "de_tuya", label: "dé Mobile Wallbox 11 kW (Tuya)", protocol: "tuya", read_only: false,
      modes: ["manual", "off", "pv", "minpv", "now"], sold_by: [] },
    { key: "foxess_ac", label: "FoxESS AC EV Charger", protocol: "modbus", read_only: true, controllable: true, simulated: true,
      modes: [...FOX_MODES], sold_by: ["EKD"], port: 502, unit: 1 },
    { key: "weidmueller_ac_smart", label: "Weidmüller AC SMART", protocol: "modbus", read_only: true, controllable: false,
      simulated: false, modes: ["manual"], sold_by: ["EKD"], port: 502, unit: 255 },
    { key: "goe", label: "go-e Charger", protocol: "http", read_only: true, controllable: false, simulated: false,
      modes: ["manual"], sold_by: [] }],
    wallboxes: [{ id: "demo0001", name: "Mobile Wallbox", model: "de_tuya", label: "dé Mobile Wallbox 11 kW (Tuya)",
      host: "192.168.178.60", device_id: null, local_key_set: true, max_current_a: 16, mode: "pv", enabled: true,
      mode_current_a: { now: 8 }, stop_after_min: 10, port: null, unit: null, read_only: false,
      modes: ["manual", "off", "pv", "minpv", "now"],
      online: false, offline_since: away, updated: away, error: "Das Gerät ist unter 192.168.178.60 nicht erreichbar.",
      reading: null, controlled: false },
    { id: "demo0003", name: "Garage", model: "foxess_ac", label: "FoxESS AC EV Charger", host: "192.168.178.61",
      device_id: "", local_key_set: true, max_current_a: 16, mode: fox.mode, enabled: true, mode_current_a: fox.currents,
      stop_after_min: 10, port: 502, unit: 1, read_only: true, simulated: true, simulation: foxPlan(), modes: [...FOX_MODES],
      work_modes: ["controlled", "plug_and_charge", "locked"], controllable: true, control: false,
      online: true, offline_since: null, updated, error: null, controlled: false,
      reading: { state: "plugged_in", connected: true, charging: false, power_w: 0, voltage_v: [230.1, 230.2, 230.3],
        current_a: [0, 0, 0], installed_phases: 3, active_phases: 0, session_kwh: null, session_s: null,
        temperature_c: null, set_current_a: null, max_current_a: 32, steps_a: Array.from({ length: 27 }, (_, i) => 6 + i),
        firmware: null, cp_v: null, work_mode: foxWorkMode, phase_switching: true, phase_switch_min: 12 } }] };
}

/** A car whose data OpenAmpere reads from its manufacturer (#401), linked to the portable wallbox. The portal's values
 *  are some 15 minutes old; the car was charged yesterday and driven a bit since. */
function cars() {
  const t = now();
  const yesterday = t - 86_400 - 5 * 3600;
  const values = { soc: 64, soc_ts: t - 1260, range_km: 281, range_km_ts: t - 1260, odometer_km: 18_437,
    odometer_km_ts: t - 1260, plugged: false, plugged_ts: t - 1260, charging: false, charging_ts: t - 1260,
    target_soc: 80, target_soc_ts: t - 1260, ts: t - 1260 };
  return { max: 3, sources: [{ key: "vw_euda", label: "EU-Data-Act-Portal (Volkswagen-Konzern)", login: "password", brands: [
    { key: "volkswagen", label: "Volkswagen" }, { key: "audi", label: "Audi" }, { key: "skoda", label: "Škoda" },
    { key: "seat", label: "SEAT" }, { key: "cupra", label: "CUPRA" }] },
  { key: "bmw_cardata", label: "BMW CarData (BMW, MINI)", login: "device", brands: [
    { key: "bmw", label: "BMW", portal: "https://www.bmw.de/de-de/mybmw/vehicle-overview" },
    { key: "mini", label: "MINI", portal: "https://www.mini.de/de-de/mymini/vehicle-overview" }] }],
  cars: [{ id: "democar1", name: "CUPRA Born", source: "vw_euda", brand: "cupra", enabled: true, wallbox_id: "demo0001",
    wallbox: "Mobile Wallbox", password_set: true, vin_set: true, username: "demo@example.org", vin_end: "0001",
    status: "ok", error: null, checked: t - 300, values,
    charge: { start: yesterday, end: yesterday + 4 * 3600, kwh: 26.4, soc_start: 31, soc_end: 80, odometer_km: 18_399,
      km_before: 152, km_since: 38 } }] };
}

/** The charges of the demo car: one every few days, with the state of charge and odometer from the portal. */
function carSessions(params: URLSearchParams) {
  const limit = Number(params.get("limit") ?? 50);
  const t = now();
  const found = [];
  let odometer = 18_399, soc = 31;
  for (let n = 0; n < 40 && found.length < limit; n++) {
    const start = t - 86_400 - 5 * 3600 - n * 3 * 86_400;
    const kwh = Math.round((80 - soc) * 0.58 * 10) / 10; // a battery of about 58 kWh, charged to 80 %
    found.push({ created: new Date(start * 1000).toISOString(), finished: new Date((start + 4 * 3600) * 1000).toISOString(),
      loadpoint: "Mobile Wallbox", vehicle: "CUPRA Born", car_id: "democar1", energy_kwh: kwh, duration_s: 4 * 3600,
      solar_pct: null, price: null, odometer_km: odometer, soc_start: soc, soc_end: 80, added_range_km: null, cost_eur: null,
      grid_cost_eur: null });
    const driven = Math.round(kwh / 0.168);  // what this charge put back was driven before it
    odometer -= driven;
    soc = 25 + ((n * 7) % 20);
  }
  return { sessions: found };
}

function evcc() {
  return { configured: true, url: "http://evcc.local:7070", error: null, error_code: null, updated: now(), priority: "wallbox_first",
    state: { version: "0.316.1", site_title: "Zuhause", loadpoints: [wallbox()],
      // a paid sponsor token far from expiring: no warning in the demo (#317)
      sponsor: { active: true, trial: false, expires_at: new Date(now() * 1000 + 300 * 86_400_000).toISOString(), expires_soon: false } } };
}

/** Charging sessions of the last months, taken from the simulation. The odometer follows from the energy, as if
 * the car used 16.9 kWh per 100 km (its range in the demo). */
function evccSessions(params: URLSearchParams) {
  const limit = Number(params.get("limit") ?? 50);
  const found = [];
  let day = dayStart(new Date());
  for (let n = 0; n < 120 && found.length < limit; n++) {
    day = dayStart(new Date((day - 86400 + 7200) * 1000));
    const charging = stepsOf(day).filter((s) => s.car > 0);
    if (!charging.length) continue;
    const energy = Math.round(charging.reduce((a, s) => a + (s.car * STEP_S) / 3600, 0) / 100) / 10;
    if (energy < 0.5) continue;
    const first = charging[0], last = charging[charging.length - 1];
    found.push({ created: new Date(first.ts * 1000).toISOString(),
      finished: new Date((last.ts + STEP_S) * 1000).toISOString(),
      loadpoint: "Carport", vehicle: "e-Golf", energy_kwh: energy, duration_s: charging.length * STEP_S,
      solar_pct: 100, price: null, soc_start: first.carSoc, soc_end: last.carSoc, added_range_km: Math.round(energy / 0.169),
      cost_eur: Math.round(energy * FEED_IN_CT) / 100, grid_cost_eur: Math.round(energy * PRICE_CT) / 100,
      odometer_km: 0 });
  }
  let odometer = 23_000; // oldest first: the energy charged replaces what was driven since the last session
  for (const s of [...found].reverse()) {
    odometer += Math.round(s.energy_kwh / 0.169);
    s.odometer_km = odometer;
  }
  return { sessions: found };
}

function controlLog() {
  const t = now();
  // "note": made by the server from "result" in the language of the app
  return { entries: [
    { ts: t - 3600 * 5, action: "consumer", details: { from: { consumer: "Heizstab", on: false }, to: { consumer: "Heizstab", on: true } },
      dry_run: true, result: "nicht geschaltet (Testmodus): Überschuss 2600 W", note: "Überschuss 2600 W" },
    { ts: t - 3600 * 9, action: "grid_charging", details: { from: { soc: 22 }, to: { soc: 80 } },
      dry_run: false, result: "Laden beendet: Ladeziel 80 % erreicht", note: "Ladeziel 80 % erreicht" },
    { ts: t - 3600 * 12, action: "grid_charging", details: { from: {}, to: { power_w: 3000, target_soc: 80 } },
      dry_run: false, result: "Laden gestartet (günstigste Viertelstunden)", note: "günstigste Viertelstunden" },
    { ts: t - 86400 - 3600 * 3, action: "grid_charging_switch", details: { from: { enabled: false }, to: { enabled: true } },
      dry_run: false, result: "ok" },
    { ts: t - 86400 * 2, action: "battery_settings", details: { from: { min_soc_on_grid: 10 }, to: { min_soc_on_grid: 20 } },
      dry_run: false, result: "ok" },
    { ts: t - 86400 * 2 - 600, action: "token_created", details: { name: "Home Assistant", scope: "read" }, dry_run: false, result: "ok" },
    { ts: t - 86400 * 3, action: "control_switches", details: { from: { "control.enabled": false }, to: { "control.enabled": true } },
      dry_run: false, result: "ok" },
    { ts: t - 86400 * 3 - 300, action: "update", details: { from: { version: "0.13.2" }, to: { version: "0.13.3" }, by: "manual" },
      dry_run: false, result: "ok" },
  ] };
}

function diagnostics() {
  const checks = [
    ["blocks", "Registerkarte und Funktionscode", "ok", "Alle Blöcke mit dem erkannten Funktionscode lesbar."],
    ["optional_38309", "Zweites Batteriemodul (38309)", "ok", "liefert nur Nullen (vermutlich nicht vorhanden)"],
    ["optional_39327", "MPPT-Details (39327)", "ok", "liefert Werte"],
    ["meter2", "Zähler 2 / externe PV (38901)", "info", "nicht eingerichtet"],
    ["block_37609", "Blocklesen (37609–37632)", "ok", "Block und Einzelwerte stimmen überein."],
    ["temp_scale", "Wechselrichtertemperatur (39141)", "ok", "31,4 °C (Rohwert 314, Faktor 0,1)"],
    ["export_limit", "Einspeisebegrenzung (46616)", "ok", "etwa 5900 W"],
    ["remote", "Fernsteuerung (46001)", "ok", "aus – kein Gerät steuert den Speicher gerade von außen"],
    ["connections", "Gleichzeitige Verbindungen", "skipped", "Nicht ausgeführt (kann andere Geräte kurz stören)."],
    ["daily_reset", "Tageszähler-Rücksetzung", "ok", "Beobachtet um 00:00 Uhr"],
    ["night", "Verbindungsabbrüche und Zähler", "ok", "0 Abbrüche, 0 Zählerauffälligkeiten gespeichert"],
  ].map(([id, title, s, summary]) => ({ id, title, status: s, summary, details: {} }));
  return { running: false, report: { created: now() - 3600, checks, full_serial: false }, markdown: "Beispielbericht aus der Demo" };
}

const ROUTES: Record<string, (q: URLSearchParams) => unknown> = {
  "/api/status": status,
  "/api/auth/status": () => ({ configured: true, authenticated: true }),
  "/api/settings": () => settings,
  "/api/notify/status": () => ({ mail: { error: null, since: null, queued: 0, paused: false } }),
  "/api/energy/summary": energySummary,
  "/api/energy/co2": co2,
  "/api/energy/timeline": energyTimeline,
  "/api/power/timeline": powerTimeline,
  "/api/pv/inputs": pvInputs,
  "/api/temperatures/timeline": temperatures,
  "/api/battery/health": batteryHealth,
  // two invented power cuts: a short one in the evening and one at night that emptied the battery
  "/api/outages": () => {
    const d = dayStart(new Date());
    const outages = [
      { start: d - 9 * 86400 + 19.5 * 3600, end: d - 9 * 86400 + 20.2 * 3600, duration_s: 2520, soc_start: 78, soc_end: 66,
        soc_min: 66, load_kwh: 1.4, solar_kwh: 0.2, battery_kwh: 1.2, dark_since: null },
      { start: d - 23 * 86400 + 1 * 3600, end: d - 23 * 86400 + 7.5 * 3600, duration_s: 23400, soc_start: 31, soc_end: 12,
        soc_min: 10, load_kwh: 2.6, solar_kwh: 0.4, battery_kwh: 2.2, dark_since: d - 23 * 86400 + 5.2 * 3600 },
    ];
    return { current: null, outages, count: 2, total_s: 25920 };
  },
  "/api/house-picture": () => ({ picture: null }),
  "/api/storage": () => ({ db_bytes: 84_000_000, free_bytes: 21_500_000_000, samples: 259_200, first_sample: now() - 30 * 86400,
    bytes_per_year: 410_000_000, retention_days: 30 }),
  // the demo is the website: it is updated with every release and has nothing to install
  "/api/update": () => ({ current: "Demo", available: false, updater: false, requested: false, check: false, auto: false,
    latest: null, status: null, checked: null, error: null }),
  // shows how it looks once set up; setting it up needs a real installation
  "/api/remote": () => ({ available: true, state: "connected", port: 8080, mode: "kernel", login_url: null,
    address: "https://openampere.tail-demo.ts.net", name: "openampere.tail-demo.ts.net", ip: "100.64.0.7",
    account: "demo@example.org", https: { state: "on", url: "https://openampere.tail-demo.ts.net" } }),
  "/api/billing": billing,
  "/api/gridmeter": () => ({ providers: [{ key: "netze_bw", label: "Netze BW", portal: "meine.netze-bw.de", region: "Baden-Württemberg", login: "account" },
    { key: "iometer", label: "IOmeter", portal: "", region: "", login: "host" }],
    configured: true, meters: [{ id: "demo-bezug", name: "Smart Meter · Bezug", kinds: ["import"] },
      { id: "demo-einspeisung", name: "Smart Meter · Einspeisung", kinds: ["export"] }], active: ["demo-bezug", "demo-einspeisung"],
    synced: now() - 2 * 3600, until: isoDay(-2), error: null, busy: false }),
  // the second inverter (#619) has settings of its own
  "/api/battery/settings": (q) => (q.get("inverter") === "wr2"
    ? { work_mode: "self_use", min_soc: 5, max_soc: 100, min_soc_on_grid: 25, backup_soc: 30, unreadable: [], external_change: null }
    : { work_mode: "self_use", min_soc: 10, max_soc: 100, min_soc_on_grid: 20, unreadable: [], external_change: null }),
  "/api/grid/export-limit": () => ({ supported: true, limit_w: 5880, rated_power_w: RATED_W, rule: "limit_60", installed_kwp: KWP,
    legal_max_w: 5880, rated_power_reported_w: null, rated_power_confirmed: false, external_change: null }),
  "/api/control/log": controlLog,
  // the demo has no personal data: the same entries, with how long ago instead of the time (#329)
  "/api/control/log/report": () => ({ entries: controlLog().entries.map(({ ts, ...e }) => ({ ...e, ago_s: Math.round(now() - ts) })) }),
  "/api/import/cloud": () => ({ status: "done", phase: "soc", days_total: 487, work_done: 487, soc_done: 487, imported: 46752, key_set: true }),
  "/api/tokens": () => {
    const now = Date.now() / 1000;
    return { tokens: [{ id: "demo", name: "Home Assistant", scope: "read", created: now - 86400 * 12, last_used: now - 40, live_since: now - 3 * 3600 }], pairing: [],
      tls: { port: 8443, fingerprint: "3f9a0c6be1d24857a6c0f1e93b7d5a2c84e6f0b19d3c7a5e2f8b4d6c0a1e9f37", error: null } };
  },
  "/api/tariffs": () => ({ tariffs: [
    { valid_from: "2025-01-01", kind: "fixed", price_ct: PRICE_CT, surcharge_ct: 20, vat_percent: 19, feed_in_ct: FEED_IN_CT, area: "DE",
      base_fee_eur_month: BASE_FEE_EUR_MONTH },
    { valid_from: "2026-04-01", kind: "dynamic", price_ct: PRICE_CT, surcharge_ct: 20, vat_percent: 19, feed_in_ct: FEED_IN_CT, area: "DE",
      base_fee_eur_month: BASE_FEE_EUR_MONTH },
  ], eeg: { auto: true, full: false, commissioning_date: COMMISSIONED, installed_kwp: KWP, error: null,
    rate: { ct: FEED_IN_CT, period_from: "2024-02-01", period_to: "2024-07-31", full: false, funding_until: "2044-12-31",
      zones: [{ from_kw: 0, to_kw: 10, kw: KWP, share: 1, ct: FEED_IN_CT }] } } }),
  "/api/prices": prices,
  "/api/charging": charging,
  "/api/consumers": consumers,
  "/api/submeters": () => ({ meters: [] }),
  "/api/diagnostics": diagnostics,
  "/api/evcc": evcc,
  "/api/wallbox/ocpp": () => ({ active: false, remaining_s: 0, connected: false, path: "/ocpp", charge_point: null, vendor: null,
    model: null, firmware: null, configuration_keys: 0, status: null, messages: 0 }),
  "/api/wallbox/models": () => ({ models: [{ key: "foxess_ac", label: "FoxESS AC EV Charger", sold_by: ["EKD"] },
    { key: "weidmueller_ac_smart", label: "Weidmüller AC SMART", sold_by: ["EKD"] }] }),
  "/api/wallboxes": nativeWallboxes,
  "/api/cars": cars,
  "/api/cars/sessions": carSessions,
  "/api/devices": devices,
  "/api/surplus-order": () => ({ order: ["battery", "wallbox", "c:demo1"], battery_soc: 50, items: [
    { key: "battery", name: "Speicher", kind: "battery" }, { key: "wallbox", name: "Carport", kind: "wallbox" },
    { key: "c:demo1", name: "Heizstab", kind: "heating_rod" }] }),
  "/api/devices/energy": devicesEnergy,
  "/api/devices/power": devicesPower,
  "/api/evcc/sessions": evccSessions,
  "/api/live": () => snapshot(),
};

/** Endpoints that only change something: the demo refuses them with DEMO_WRITE_MESSAGE. */
export const DEMO_WRITE_ONLY = [
  "/api/auth/login", "/api/auth/logout", "/api/auth/password", "/api/auth/setup", "/api/backup/restore", "/api/consumers/",
  "/api/database/damaged", "/api/database/ha-backup", "/api/database/rollback", "/api/diagnostics/identify", "/api/diagnostics/read",
  "/api/diagnostics/search", "/api/evcc/loadpoints/", "/api/wallbox/check", "/api/wallboxes/", "/api/wallboxes/search", "/api/wallboxes/test",
  "/api/cars/", "/api/cars/login", "/api/cars/login/", "/api/cars/vehicles", "/api/wallbox/ocpp/start", "/api/wallbox/ocpp/stop",
  "/api/gridmeter/sync", "/api/import/cloud/file", "/api/inverter/reconnect", "/api/import/cloud/start", "/api/import/cloud/stop", "/api/notify/test", "/api/notify/mail/test", "/api/submeters/test", "/api/outages/",
  "/api/setup/accept-device", "/api/setup/scan", "/api/setup/test", "/api/tokens/", "/api/tokens/pairing/",
];

/** Endpoints the demo never reaches: setup (the demo is already set up), downloads (hidden in the demo), the live
 *  WebSocket (the demo takes live data from its simulation) and what evcc reads. */
export const DEMO_NOT_NEEDED = ["/api/backup", "/api/backup/link", "/api/export/csv", "/api/setup/drivers", "/api/setup/networks",
  "/api/live/ws", "/api/evcc/site"];

/** Every endpoint the app reads needs an answer here. `npm run check:demo` (CI) fails otherwise. */
export const DEMO_ROUTES = Object.keys(ROUTES);

export async function demoRequest<T>(method: string, path: string, body?: unknown): Promise<T> {
  await new Promise((r) => setTimeout(r, 120)); // feels like a real server
  const url = new URL(path, "http://demo");
  if (method !== "GET") {
    const change = method === "POST" ? CHANGES[url.pathname] : undefined;
    if (!change) throw new Error(DEMO_WRITE_MESSAGE);
    return change(body) as T;
  }
  const handler = ROUTES[url.pathname];
  if (!handler) throw new Error("In der Demo nicht verfügbar.");
  return handler(url.searchParams) as T;
}
