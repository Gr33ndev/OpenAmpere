// SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
// SPDX-License-Identifier: MIT
import { useState } from "react";
import type { CloudImportState, Device, DevicesView, Settings, Snapshot, Status, Summary } from "./api";
import { activeInputs, inverterName, postJson, PV_INPUT_COLORS, refreshAll, useResource, useStale } from "./api";
import { EnergyFlow } from "./EnergyFlow";
import { HousePicture } from "./HousePicture";
import { InverterHints, inverterQuery, ReconnectButton, waitingToReconnect } from "./Inverters";
import { navigate } from "./route";
import { Button, Dialog, Notice, toast } from "./ui";
import { DeviceIcon, deviceStatus } from "./DevicesPage";
import { energyKwh, kw, kwh, percent, time, updatedLabel, num } from "./format";
import { t, tx } from "./i18n";
import { REVERSE_PROXY_GUIDE } from "./links";

/** Readings that cannot be stored are lost for the history: say so and what to do (#170). */
function StorageNotice({ storage }: { storage: Status["storage"] }) {
  if (!storage) return null;
  const place = `${t("common.more")} → ${t("common.dataBackup")}`;
  if (storage.failing_since != null) {
    const what = storage.error === "full" ? t("overview.storageNotice.full", { place })
      : storage.error === "read_only" ? t("overview.storageNotice.readOnly") : t("overview.storageNotice.unknown");
    return (
      <Notice kind="error">
        <strong>{t("overview.storageNotice.failing", { time: updatedLabel(storage.failing_since) })}</strong> {what}
      </Notice>
    );
  }
  if (storage.low_space && storage.free_bytes != null) {
    return <Notice kind="warn">{t("overview.storageNotice.lowSpace", { free: `${num(storage.free_bytes / 1e6, 0)} MB`, place })}</Notice>;
  }
  return null;
}

/** Another device answers at the inverter's address (#567): nothing is read or controlled until the owner's inverter
 *  answers again, or the owner says the other one is their new inverter. */
function WrongDeviceNotice({ wrong, inverter }: {
  wrong: Status["wrong_device"];
  /** a further inverter (#619): its id and name; none for the first one */
  inverter?: { id: string; name: string };
}) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  if (!wrong) return null;
  const accept = async () => {
    setAsking(false);
    setBusy(true);
    try {
      await postJson(`/api/setup/accept-device${inverterQuery(inverter?.id ?? "")}`, {});
      refreshAll();
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Notice kind="error">
      <strong>{inverter ? t("overview.wrongDevice.titleNamed", { name: inverter.name, time: updatedLabel(wrong.since) })
        : t("overview.wrongDevice.title", { time: updatedLabel(wrong.since) })}</strong>{" "}
      {t("overview.wrongDevice.text", { found: wrong.found ?? t("overview.wrongDevice.noSerial"), expected: wrong.expected })}
      <div className="notice-actions">
        <Button variant="secondary" busy={busy} onClick={() => setAsking(true)}>{t("overview.wrongDevice.accept")}</Button>
      </div>
      {asking && (
        <Dialog title={t("overview.wrongDevice.acceptTitle")} confirm={t("overview.wrongDevice.acceptConfirm")} danger
          onCancel={() => setAsking(false)} onConfirm={() => void accept()}>
          <p>{t("overview.wrongDevice.acceptHint")}</p>
          {!wrong.found && <p>{t("overview.wrongDevice.noSerialHint")}</p>}
        </Dialog>
      )}
    </Notice>
  );
}

function Tile({ label, value, color }: { label: string; value: string; color: string }) {
  return (
    <div className="tile">
      <div className="tile-label"><span className="dot" style={{ background: color }} />{label}</div>
      <div className="tile-value">{value}</div>
    </div>
  );
}

export function Ratio({ label, value }: { label: string; value: number | null }) {
  return (
    <div className="ratio">
      <div className="ratio-head">
        <span>{label}</span>
        <strong>{percent(value, true)}</strong>
      </div>
      <div className="bar">
        <div className="bar-fill" style={{ width: `${(value ?? 0) * 100}%` }} />
      </div>
    </div>
  );
}

export function inputName(names: string[] | undefined, index: number) {
  return names?.[index]?.trim() || t("overview.inputName.stringNumber", { number: index + 1 });
}

export function PvInputsCard({ snap }: { snap: Snapshot | null }) {
  const { data: settings } = useResource<Settings>("/api/settings");
  const inputs = activeInputs(snap, settings?.values["pv.hidden_inputs"]);
  const external = snap?.pv_external_power ?? null; // a second PV inverter (#419): one more row without V and A
  if (inputs.length + (external != null ? 1 : 0) < 2) return null; // a single input is already the PV total
  const max = Math.max(...inputs.map((i) => i.power ?? 0), external ?? 0, 1);
  return (
    <>
      <div className="section-title">{t("overview.pvInputsCard.title")}</div>
      <div className="card inputs">
        {inputs.map((i) => (
          <div className="input-row" key={i.index}>
            <div className="input-head">
              <span><span className="dot" style={{ background: PV_INPUT_COLORS[i.index % 4] }} />{inputName(settings?.values["pv.input_names"], i.index)}</span>
              <strong>{kw(i.power)}</strong>
            </div>
            <div className="bar"><div className="bar-fill" style={{ width: `${((i.power ?? 0) / max) * 100}%`, background: PV_INPUT_COLORS[i.index % 4] }} /></div>
            <div className="meta">{i.voltage != null ? `${num(i.voltage, 0)} V` : "–"} · {i.current != null ? `${num(i.current, 1)} A` : "–"}</div>
          </div>
        ))}
        {external != null && (
          <div className="input-row">
            <div className="input-head">
              <span><span className="dot" style={{ background: "var(--pv-external)" }} />{settings?.values["pv.external_name"] || t("overview.energyFlow.secondInverter")}</span>
              <strong>{kw(external)}</strong>
            </div>
            <div className="bar"><div className="bar-fill" style={{ width: `${(external / max) * 100}%`, background: "var(--pv-external)" }} /></div>
            <div className="meta">{t("overview.pvInputsCard.measuredByMeter")}</div>
          </div>
        )}
      </div>
    </>
  );
}

/** What each sensor is called. SAJ's "inverter" value is the heat sink and its "ambient" one is measured inside the
 *  housing, well above the room (SAJ protocol, an owner's observation, #704); RCT's inverter value is the heat sink. */
export const inverterTemperatureLabel = (driver: string | null | undefined) =>
  driver === "saj" || driver === "rct" ? t("overview.temperatureLabels.heatSink") : t("common.inverter");

function temperatureLabels(driver: string | null | undefined): [keyof Snapshot["temperatures"], string][] {
  return [
    ["inverter", inverterTemperatureLabel(driver)],
    ["ambient", driver === "saj" ? t("overview.temperatureLabels.insideHousing") : t("overview.temperatureLabels.ambient")],
    ["battery", t("overview.temperatureLabels.battery")], ["battery2", t("overview.temperatureLabels.battery2")],
  ];
}

export function TemperaturesCard({ snap, driver }: { snap: Snapshot | null; driver?: string | null }) {
  const temps = snap?.temperatures ?? {};
  const rows = temperatureLabels(driver).filter(([key]) => temps[key] != null);
  if (!rows.length) return null;
  // with cell temperatures, the battery's own sensor is the electronics (BMS), not the cells (#16)
  const cells = (prefix: "battery" | "battery2") => {
    const lo = temps[`${prefix}_cell_min`], hi = temps[`${prefix}_cell_max`];
    return lo != null && hi != null ? `${num(lo, 1)}–${num(hi, 1)}\u00a0°C` : null;
  };
  return (
    <>
      <div className="section-title">{t("common.temperatures")}</div>
      <div className="tiles">
        {rows.map(([key, label]) => (
          <div className="tile" key={key}>
            <div className="tile-label">{label}</div>
            {(key === "battery" || key === "battery2") && cells(key) ? <>
              <div className="tile-value">{cells(key)}</div>
              <div className="meta">{t("overview.temperaturesCard.cellsElectronics", { temperature: num(temps[key]!, 1) })}&nbsp;°C</div>
            </> : <div className="tile-value">{num(temps[key]!, 1)} °C</div>}
          </div>
        ))}
      </div>
    </>
  );
}

/** Power cut: the inverter runs the house as an island from battery and solar (#48). */
function OffGridNotice({ snap }: { snap: Snapshot }) {
  const { data: settings } = useResource<Settings>("/api/settings");
  const capacity = settings?.values["battery.capacity_kwh"] ?? 0;
  const draw = snap.battery_power ?? 0; // + = discharging
  const hours = capacity > 0 && snap.battery_soc != null && draw > 50 ? (capacity * snap.battery_soc / 100 * 1000) / draw : null;
  const soc = percent(snap.battery_soc);
  return (
    <div className="off-grid" role="alert">
      <strong>{t("overview.offGridNotice.title")}</strong>
      <span>{t("overview.offGridNotice.gridDown")}{" "}
        {hours != null ? t("overview.offGridNotice.batteryLastsAbout", { soc, duration: hours >= 24
          ? t("overview.offGridNotice.days", { days: num(hours / 24, 0) }) : t("overview.offGridNotice.hours", { hours: num(Math.max(hours, 0.1), hours < 10 ? 1 : 0) }) })
          : draw <= 50 ? t("overview.offGridNotice.batterySunCovering", { soc }) : t("overview.offGridNotice.batterySoc", { soc })}
        {" "}{t("overview.offGridNotice.switchOffLargeLoads")}</span>
    </div>
  );
}

const HIDE_IMPORT_KEY = "openampere.hideImportHint";

/** Until a history import has run, remind people that the old cloud may switch off at any time. */
function ImportHint() {
  const { data: job } = useResource<CloudImportState & { key_set: boolean }>("/api/import/cloud");
  const [hidden, setHidden] = useState(() => {
    try { return localStorage.getItem(HIDE_IMPORT_KEY) === "1"; } catch { return false; }
  });
  if (hidden || !job || job.status !== "idle") return null;
  const hide = () => {
    try { localStorage.setItem(HIDE_IMPORT_KEY, "1"); } catch { /* private mode */ }
    setHidden(true);
  };
  return (
    <div className="notice info import-hint">
      <div><strong>{t("overview.importHint.title")}</strong>{" "}
        {t("overview.importHint.hint")}</div>
      <div className="actions">
        <button type="button" className="link" onClick={() => navigate("more/data")}>{t("common.setUp")}</button>
        <button type="button" className="link" onClick={hide}>{t("overview.importHint.hide")}</button>
      </div>
    </div>
  );
}

const HIDE_SECOND_INVERTER_KEY = "openampere.hideSecondInverter";

/** The inverter's meter for a second PV inverter (SAJ Meter B) reads power, but it is not counted yet (#419). */
function SecondInverterHint({ status, external }: { status: Status | null; external: boolean | undefined }) {
  const [hidden, setHidden] = useState(() => {
    try { return localStorage.getItem(HIDE_SECOND_INVERTER_KEY) === "1"; } catch { return false; }
  });
  const meter = status?.external_pv_w;
  if (hidden || external !== false || meter == null || meter <= 50) return null;
  const hide = () => {
    try { localStorage.setItem(HIDE_SECOND_INVERTER_KEY, "1"); } catch { /* private mode */ }
    setHidden(true);
  };
  return (
    <div className="notice info import-hint">
      <div><strong>{t("overview.secondInverterHint.title")}</strong>{" "}
        {t("overview.secondInverterHint.hint", { power: kw(meter) })}</div>
      <div className="actions">
        <button type="button" className="link" onClick={() => navigate("more/pv")}>{t("common.setUp")}</button>
        <button type="button" className="link" onClick={hide}>{t("overview.importHint.hide")}</button>
      </div>
    </div>
  );
}

/** The inverter's grid counters do not fit the live power (#812): the day values are wrong until the owner switches. */
function GridCountersHint({ status, fromPower }: { status: Status | null; fromPower: boolean | undefined }) {
  if (fromPower !== false || !status?.grid_counters_differ) return null;
  return (
    <div className="notice info import-hint">
      <div><strong>{t("overview.gridCountersHint.title")}</strong>{" "}{t("overview.gridCountersHint.hint")}</div>
      <div className="actions">
        <button type="button" className="link" onClick={() => navigate("more/pv")}>{t("common.setUp")}</button>
      </div>
    </div>
  );
}

const HIDE_TIPS_KEY = "openampere.hideTips";

/** Short introduction for the first visits. */
function Tips() {
  const [hidden, setHidden] = useState(() => {
    try { return localStorage.getItem(HIDE_TIPS_KEY) === "1"; } catch { return false; }
  });
  if (hidden) return null;
  const hide = () => {
    try { localStorage.setItem(HIDE_TIPS_KEY, "1"); } catch { /* private mode */ }
    setHidden(true);
  };
  return (
    <div className="card tips">
      <strong>{t("overview.tips.title")}</strong>
      <ul>
        <li>{t("overview.tips.flowLines")}</li>
        <li>{t("overview.tips.importAndFeedIn")}</li>
        <li>{t("overview.tips.report")}</li>
        <li>{t("overview.tips.devicesAndMore")}</li>
      </ul>
      <button type="button" className="link" onClick={hide}>{t("overview.tips.dismiss")}</button>
    </div>
  );
}

/** Compact list of the extra devices; tap to control them under "Geräte". */
function DevicesCard({ devices, todayWh, gridCharging }: { devices: Device[]; todayWh: Record<string, number>; gridCharging: boolean }) {
  if (!devices.length && !gridCharging) return null;
  return (
    <>
      <div className="section-title">{t("common.devices")}</div>
      <div className="card menu">
        {gridCharging && <div className="device-row-compact"><span className="grow">{t("overview.devicesCard.batteryChargingFromGrid")}</span></div>}
        {devices.map((d) => (
          <button type="button" key={d.key} className="device-row-compact" onClick={() => navigate("devices")}>
            <DeviceIcon kind={d.kind} size={36} />
            <span className="grow"><strong>{d.name}</strong><span className="menu-hint">{deviceStatus(d)}
              {d.temperature_c != null && d.kind === "heating_rod" ? ` · ${num(d.temperature_c, 0)} °C` : ""}</span></span>
            <span className="device-today">{todayWh[d.key] != null ? kwh(todayWh[d.key]) : ""}<small>{t("overview.devicesCard.today")}</small></span>
          </button>
        ))}
      </div>
    </>
  );
}

export function Dashboard({ snap, online, blocked, status }: {
  snap: Snapshot | null; online: boolean; blocked?: boolean; status: Status | null;
}) {
  const { data: today } = useResource<Summary>("/api/energy/summary?period=day", 60_000);
  const { data: devicesView } = useResource<DevicesView>("/api/devices", 30_000);
  const { data: settings } = useResource<Settings>("/api/settings");
  const e = today?.energy_wh;
  const stale = useStale(snap, online, status);
  const devices = status?.devices.items ?? [];
  // the energy flow takes the powers from the live values, the status is read only every 15 s: otherwise a car that
  // starts charging is counted in the house until the next status (#563). The device list keeps the status, whose
  // power goes with its state
  const power = snap?.device_power;
  const flowDevices = power ? devices.map((d) => (d.key in power ? { ...d, power_w: power[d.key] } : d)) : devices;

  return (
    <div className="page">
      <div className="page-head">
        <h1>{t("common.overview")}</h1>
        <div className={`sub ${snap && !stale ? "" : "off"}`} role="status">
          {!snap ? t("overview.dashboard.connecting")
            : stale ? t("overview.dashboard.inverterUnreachable", { time: updatedLabel(snap.timestamp) })
            : t("overview.dashboard.lastUpdated", { time: updatedLabel(snap.timestamp) })}
        </div>
      </div>
      {blocked && (
        <Notice kind="warn">
          {tx("overview.dashboard.liveBlocked", {
            link: <a href={REVERSE_PROXY_GUIDE()} target="_blank" rel="noreferrer">{t("overview.dashboard.liveBlockedLink")}</a> })}
        </Notice>
      )}
      {snap?.off_grid && !stale && <OffGridNotice snap={snap} />}
      {waitingToReconnect(status) && (
        <Notice kind="warn">
          {t("settings.inverters.reconnectHint")}
          <ReconnectButton />
        </Notice>
      )}

      <WrongDeviceNotice wrong={status?.wrong_device} />
      {(status?.inverters ?? []).slice(1).map((item, index) => (
        <WrongDeviceNotice key={item.id} wrong={item.wrong_device} inverter={{ id: item.id, name: inverterName(item.name, index + 1) }} />
      ))}
      {status?.clock_wrong && (
        <Notice kind="error">{t("overview.dashboard.clockWrong")}</Notice>
      )}
      <StorageNotice storage={status?.storage} />
      <ImportHint />
      <SecondInverterHint status={status} external={settings?.values["pv.external"]} />
      <GridCountersHint status={status} fromPower={settings?.values["grid.energy_from_power"]} />
      <HousePicture />
      <EnergyFlow snap={snap} stale={stale} devices={flowDevices} gridCharging={!!status?.devices.grid_charging}
        externalName={settings?.values["pv.external_name"]} />
      <InverterHints snap={snap} />

      <div className="section-title">{t("overview.dashboard.todayTitle")}</div>
      {today?.partial_since && <p className="hint">{t("overview.dashboard.recordedSince", { time: time(today.partial_since) })}</p>}
      <div className="tiles">
        <Tile label={t("common.generated")} value={energyKwh(e?.pv)} color="var(--pv)" />
        <Tile label={t("common.consumed")} value={energyKwh(e?.load)} color="var(--house)" />
        <Tile label={t("overview.dashboard.toGrid")} value={energyKwh(e?.grid_export)} color="var(--grid)" />
        <Tile label={t("overview.dashboard.fromGrid")} value={energyKwh(e?.grid_import)} color="var(--grid)" />
        <Tile label={t("overview.dashboard.batteryStored")} value={energyKwh(e?.battery_charge)} color="var(--battery)" />
        <Tile label={t("overview.dashboard.batteryUsed")} value={energyKwh(e?.battery_discharge)} color="var(--battery)" />
      </div>
      <div className="card">
        <Ratio label={t("common.selfSufficient")} value={today?.autarky ?? null} />
      </div>

      <DevicesCard devices={devices} todayWh={devicesView?.today_wh ?? {}} gridCharging={!!status?.devices.grid_charging} />
      <Tips />
      <p className="hint center">{t("overview.dashboard.stringsAndTemperaturesHint", { place: `${t("common.more")} → ${t("common.mySystem")}` })}</p>
    </div>
  );
}
