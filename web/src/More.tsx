// SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
// SPDX-License-Identifier: MIT
import { Fragment } from "react";
import type { Settings, Snapshot, Status } from "./api";
import { activeInputs, useResource, useStale } from "./api";
import { energyKwh, percent, todayIso, updatedLabel, num } from "./format";
import { BatteryIcon, CheckCircle, InverterIcon, WarnCircle } from "./icons";
import { AboutPage, AppearancePage, ChangelogPage, ConnectionPage, ControlPage, DataPage, ExportLimitPage, LicensesPage, PvSystemPage, TariffPage } from "./SettingsPages";
import { SecurityPage } from "./AuthScreens";
import { AppsPage } from "./AppsPage";
import { RemotePage } from "./RemotePage";
import { NotifyPage } from "./NotifyPage";
import { DeviceReaderPage } from "./DeviceReaderPage";
import { DiagnosticsPage } from "./DiagnosticsPage";
import { MenuRow, Notice, SubPage } from "./ui";
import { t } from "./i18n";
import { deviceStatus } from "./DevicesPage";
import { PvInputsCard, TemperaturesCard } from "./Dashboard";
import { TemperatureSection } from "./Report";
import { goBack, navigate } from "./route";
import { DEVICE_DOCS_URL, inverterDocsUrl } from "./links";
import { ConsumersPage } from "./ConsumersPage";
import { SubMetersPage } from "./SubMetersPage";
import { WallboxPage } from "./WallboxPage";
import { BillingPage } from "./BillingPage";
import { GridMeterPage } from "./GridMeterPage";
import { CarsPage } from "./CarsPage";
import { BatteryHealthCard, FirmwareFacts } from "./BatteryHealth";

function StatusPill({ ok, text }: { ok: boolean; text: string }) {
  return (
    <div className={`status-pill ${ok ? "" : "warn"}`}>
      {ok ? <CheckCircle /> : <WarnCircle />}
      <span><strong>{t("settings.statusPill.label")}</strong> {text}</span>
    </div>
  );
}

const TOKEN_WARN_DAYS = 30;  // as the diagnostics (#538)

const RULES: Record<string, string> = { unknown: t("common.notSpecified"), limit_60: t("settings.rules.limit60Percent"),
  limit_70: t("settings.rules.limit70Percent"), operator: t("settings.rules.operator"), none: t("common.noLimitValue") };

function InstallationPage({ snap, onBack, onNavigate }: { snap: Snapshot | null; onBack: () => void; onNavigate: (p: string) => void }) {
  const { data: status } = useResource<Status>("/api/status", 10_000);
  const settings = useResource<Settings>("/api/settings").data?.values;
  const device = status?.device;
  const codes = (snap?.alarms ?? []).map((a, i) => ({ word: i + 1, value: a })).filter((a) => a.value !== 0);
  const alarms = codes.length > 0;
  const stale = useStale(snap, true, status);
  const docsUrl = inverterDocsUrl(device?.driver);
  const tokenDays = status?.token_days_left;

  return (
    <SubPage title={t("common.mySystem")} onBack={onBack}>
      <div className="section-title">{t("settings.installationPage.infoStatus")}</div>
      <div className="card">
        <div className="device-row"><BatteryIcon size={44} soc={snap?.battery_soc ?? null} />{t("common.battery")}</div>
        <StatusPill ok={!alarms && !stale && snap?.battery_soc != null}
          text={alarms ? t("common.faultReported") : !snap ? t("settings.installationPage.noData") : stale ? t("settings.installationPage.noCurrentValues") : t("settings.installationPage.ok")} />
        {alarms && (
          <Notice kind="error">
            {t("settings.installationPage.faultCodes", { codes: codes.map((c) => t("settings.installationPage.faultCode",
              { word: c.word, code: `0x${c.value.toString(16).toUpperCase().padStart(4, "0")}` })).join(", ") })}{" "}
            {t("settings.installationPage.faultHint")}
          </Notice>
        )}
        <dl className="facts">
          <dt>{t("common.stateOfCharge")}</dt><dd>{percent(snap?.battery_soc)}</dd>
          <dt>{t("settings.installationPage.health")}</dt><dd>{percent(snap?.battery_soh)}</dd>
          {snap?.temperatures.battery_cell_max != null && snap.temperatures.battery_cell_min != null ? <>
            <dt>{t("settings.installationPage.cells")}</dt><dd>{num(snap.temperatures.battery_cell_min, 1)} – {num(snap.temperatures.battery_cell_max, 1)} °C</dd>
            <dt>{t("settings.installationPage.bms")}</dt><dd>{snap.battery_temperature != null ? `${num(snap.battery_temperature, 1)} °C` : "–"}</dd>
          </> : <><dt>{t("settings.installationPage.temperature")}</dt><dd>{snap?.battery_temperature != null ? `${num(snap.battery_temperature, 1)} °C` : "–"}</dd></>}
          <dt>{t("settings.installationPage.totalCharged")}</dt><dd>{energyKwh(snap?.totals.battery_charge)}</dd>
          <dt>{t("settings.installationPage.totalDischarged")}</dt><dd>{energyKwh(snap?.totals.battery_discharge)}</dd>
        </dl>
      </div>
      <BatteryHealthCard />

      <div className="card">
        <div className="device-row"><InverterIcon size={44} />{t("common.inverter")}</div>
        <StatusPill ok={!!status?.connected} text={status?.connected ? t("settings.installationPage.connected") : status?.last_error ?? t("settings.installationPage.disconnected")} />
        <dl className="facts">
          <dt>{t("settings.installationPage.model")}</dt><dd>{device ? `${device.manufacturer} ${device.model}` : "–"}</dd>
          <dt>{t("settings.installationPage.serialNumber")}</dt><dd>{device?.serial ?? "–"}</dd>
          <dt>Firmware</dt><dd>{device?.firmware ?? "–"}</dd>
          <dt>{t("settings.installationPage.lastReading")}</dt><dd>{status?.last_update ? updatedLabel(status.last_update) : "–"}</dd>
          {tokenDays != null && <>
            <dt>{t("settings.installationPage.token")}</dt>
            <dd>{tokenDays < 0 ? t("settings.installationPage.tokenExpired") : tokenDays === 0 ? t("settings.installationPage.tokenToday")
              : t("settings.installationPage.tokenDaysLeft", { count: tokenDays })}</dd>
          </>}
        </dl>
        {tokenDays != null && tokenDays < TOKEN_WARN_DAYS && (
          <Notice kind={tokenDays < 0 ? "error" : "warn"}>
            {tokenDays < 0 ? t("settings.installationPage.tokenExpiredHint") : t("settings.installationPage.tokenSoonHint")}{" "}
            <button type="button" className="link" onClick={() => onNavigate("connection")}>{t("settings.installationPage.tokenEnter")}</button>
          </Notice>
        )}
        <FirmwareFacts firmware={status?.firmware} />
        {docsUrl && (
          <p className="hint">
            <a href={docsUrl} target="_blank" rel="noopener noreferrer">{t("settings.installationPage.deviceDocs")}</a> <span aria-hidden>↗</span>
          </p>
        )}
      </div>

      <div className="section-title">{t("common.pvSystem")}</div>
      <div className="card">
        <dl className="facts">
          <dt>{t("settings.installationPage.pvCapacity")}</dt><dd>{settings?.["pv.installed_kwp"] ? `${num(settings["pv.installed_kwp"], 1)} kWp` : t("common.notSpecified")}</dd>
          <dt>{t("settings.installationPage.pvStrings")}</dt><dd>{activeInputs(snap, settings?.["pv.hidden_inputs"]).length || "–"}</dd>
          <dt>{t("common.feedInRule")}</dt><dd>{RULES[settings?.["grid.feed_in_rule"] ?? "unknown"]}</dd>
        </dl>
      </div>
      <PvInputsCard snap={snap} />
      <div className="card menu">
        <MenuRow label={t("settings.installationPage.nameStrings")} onClick={() => onNavigate("pv")}
          hint={status?.external_pv_w != null ? t("settings.installationPage.stringNamesAndSecondHint") : t("settings.installationPage.stringNamesHint")} />
        <MenuRow label={t("common.exportLimit")} hint={t("settings.installationPage.pvCapacityAndRule")} onClick={() => onNavigate("export-limit")} />
      </div>

      {!!status?.devices.items.length && (
        <>
          <div className="section-title">{t("common.otherDevices")}</div>
          <div className="card">
            <dl className="facts">
              {status.devices.items.map((d) => (
                <Fragment key={d.key}><dt>{d.name}</dt><dd>{deviceStatus(d)}{d.source === "evcc" ? " (evcc)" : ""}</dd></Fragment>
              ))}
            </dl>
          </div>
        </>
      )}

      <TemperaturesCard snap={snap} driver={device?.driver} />
      <TemperatureSection day={todayIso()} refresh={60_000} heading={null} /* the tiles above have the heading */
        driver={device?.driver} />

      <div className="section-title">{t("settings.installationPage.meterTotals")}</div>
      <div className="card">
        <dl className="facts">
          <dt>{t("settings.installationPage.pvGeneration")}</dt><dd>{energyKwh(snap?.totals.pv)}</dd>
          {snap?.totals.pv_external != null && <>
            <dt>{settings?.["pv.external_name"] || t("overview.energyFlow.secondInverter")}</dt>
            <dd>{energyKwh(snap.totals.pv_external)}</dd>
          </>}
          <dt>{t("common.consumption")}</dt><dd>{energyKwh(snap?.totals.consumption)}</dd>
          <dt>{t("common.gridImport")}</dt><dd>{energyKwh(snap?.totals.grid_import)}</dd>
          <dt>{t("common.feedIn")}</dt><dd>{energyKwh(snap?.totals.grid_export)}</dd>
        </dl>
      </div>
    </SubPage>
  );
}

export function More({ snap, page }: { snap: Snapshot | null; page: string | null }) {
  const setPage = (p: string) => navigate(`more/${p}`);
  const { data: status } = useResource<Status>("/api/status", 10_000);
  const back = () => goBack("more");
  const nav = { onBack: back, onNavigate: setPage };

  switch (page) {
    case "installation": return <InstallationPage snap={snap} onBack={back} onNavigate={setPage} />;
    case "notify": return <NotifyPage {...nav} />;
    case "diagnostics": return <DiagnosticsPage {...nav} />;
    case "device-reader": return <DeviceReaderPage onBack={() => goBack("more/diagnostics")} onNavigate={setPage} />;
    case "tariff": return <TariffPage {...nav} />;
    case "billing": return <BillingPage {...nav} />;
    case "gridmeter": return <GridMeterPage onBack={() => goBack("more/connection")} />;
    // parts of "Meine Anlage"
    case "pv": return <PvSystemPage onBack={() => goBack("more/installation")} snap={snap} />;
    case "export-limit": return <ExportLimitPage onBack={() => goBack("more/installation")} onNavigate={setPage} />;
    // devices are set up under "Verbindung"
    case "device-setup": return <ConsumersPage onBack={() => goBack("more/connection")} />;
    case "submeters": return <SubMetersPage onBack={() => goBack("more/connection")} />;
    case "wallbox": return <WallboxPage onBack={() => goBack("more/connection")} />;
    case "cars": return <CarsPage onBack={() => goBack("more/connection")} />;
    // moved to "Geräte"; old links still work
    case "battery": navigate("devices/battery"); return null;
    case "charging": navigate("devices/charging"); return null;
    case "connection": return <ConnectionPage {...nav} />;
    case "control": return <ControlPage {...nav} />;
    case "appearance": return <AppearancePage {...nav} />;
    case "data": return <DataPage {...nav} />;
    case "about": return <AboutPage {...nav} />;
    case "security": return <SecurityPage onBack={back} />;
    case "apps": return <AppsPage onBack={back} />;
    case "remote": return <RemotePage onBack={back} />;
    case "licenses": return <LicensesPage onBack={() => goBack("more/about")} />;
    case "changelog": return <ChangelogPage onBack={() => goBack("more/about")} />;
  }

  const control = status?.control;
  return (
    <div className="page">
      <div className="page-head"><h1>{t("common.more")}</h1></div>

      <div className="section-title">{t("settings.more.systemTitle")}</div>
      <div className="card menu">
        <MenuRow label={t("common.mySystem")} hint={t("settings.more.mySystemHint")} onClick={() => setPage("installation")} />
        <MenuRow label={t("common.electricityTariff")} hint={t("settings.more.tariffHint")} onClick={() => setPage("tariff")} />
        <MenuRow label={t("common.advancePayments")} hint={t("settings.more.billingHint")} onClick={() => setPage("billing")} />
      </div>

      <div className="section-title">{t("settings.more.settingsTitle")}</div>
      <div className="card menu">
        <MenuRow label={t("common.connection")} hint={t("settings.more.connectionHint")} onClick={() => setPage("connection")} />
        <MenuRow label={t("common.controlLog")}
          hint={control?.enabled ? (control.dry_run ? t("common.testing") : t("common.active")) : t("common.viewOnly")} onClick={() => setPage("control")} />
        <MenuRow label={t("common.notifications")} hint={t("settings.more.notificationsHint")} onClick={() => setPage("notify")} />
        <MenuRow label={t("common.accessProtection")} hint={t("common.password")} onClick={() => setPage("security")} />
        <MenuRow label={t("common.connectedApps")} hint={t("settings.more.appsHint")} onClick={() => setPage("apps")} />
        <MenuRow label={t("common.remoteAccess")} hint={t("settings.more.remoteHint")} onClick={() => setPage("remote")} />
        <MenuRow label={t("common.appearance")} hint={t("settings.more.appearanceHint")} onClick={() => setPage("appearance")} />
      </div>

      <div className="section-title">{t("settings.more.dataTitle")}</div>
      <div className="card menu">
        <MenuRow label={t("common.dataBackup")} hint={t("settings.more.dataHint")} onClick={() => setPage("data")} />
        <MenuRow label={t("common.diagnostics")} hint={t("settings.more.diagnosticsHint")} onClick={() => setPage("diagnostics")} />
        <a className="menu-row" href={DEVICE_DOCS_URL()} target="_blank" rel="noopener noreferrer">
          <span>{t("settings.more.deviceDocs")}<span className="menu-hint">{t("settings.more.deviceDocsHint")}</span></span><span aria-hidden>↗</span>
        </a>
        <MenuRow label={t("common.aboutOpenampere")} onClick={() => setPage("about")} />
      </div>
    </div>
  );
}
