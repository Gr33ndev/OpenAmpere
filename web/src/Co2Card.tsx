// SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
// SPDX-License-Identifier: MIT
import { useState } from "react";
import { useResource } from "./api";
import { parseDecimal as toNumber } from "./decimal";
import { num } from "./format";
import { LOCALE, t } from "./i18n";
import { LeafIcon, PencilIcon } from "./icons";
import { useSettings } from "./SettingsPages";
import { Dialog, Field } from "./ui";

type Co2 = { pv_wh: number; since: number | null; co2_kg: number; year_co2_kg: number; year: number; year_from: number | null;
  beech_kg_per_year: number; beeches: number; year_km: number | null; grid_g_per_kwh: number; car_g_per_km: number };

const DEFAULT_MIX = 344; // g CO₂/kWh, as in config.py: only this value may be called the German mix
const mass = (kg: number) => (kg >= 1000 ? `${num(kg / 1000, 1)} t` : `${num(kg, 0)} kg`);
const factor = (v: number) => v.toLocaleString(LOCALE, { maximumFractionDigits: 1 });
const day = (ts: number) => new Date(ts * 1000).toLocaleDateString(LOCALE, { day: "numeric", month: "long" });

/** What the solar power saved in CO₂, as trees and as kilometres (#792). Independent of the period shown above it. */
export function Co2Card() {
  const { data, reload } = useResource<Co2>("/api/energy/co2", 10 * 60_000);
  const [editing, setEditing] = useState(false);
  if (!data || data.pv_wh <= 0) return null;
  const from = data.year_from == null ? null : day(data.year_from);
  return (
    <section className="card co2-card">
      <div className="co2-head">
        <h2><LeafIcon />{t("report.co2Card.title")}</h2>
        {data.since && <span className="hint">{t("report.co2Card.since", { year: String(data.since) })}</span>}
      </div>
      <div className="co2-tiles">
        <div><strong>{mass(data.co2_kg)}</strong><span>{t("report.co2Card.avoided", { energy: `${num(data.pv_wh / 1000, 0)} kWh` })}</span></div>
        <div><strong>{mass(data.year_co2_kg)}</strong>
          <span>{from ? t("report.co2Card.sinceDate", { date: from }) : t("report.co2Card.thisYear", { year: String(data.year) })}</span></div>
        <div><strong>{num(data.beeches, 0)}</strong><span>{t("report.co2Card.beeches")}</span></div>
        <div>
          <strong>{num(data.year_km, 0)} km
            <button type="button" className="co2-edit" aria-label={t("report.co2Card.edit")} onClick={() => setEditing(true)}><PencilIcon /></button>
          </strong>
          <span>{from ? t("report.co2Card.kmSince", { date: from }) : t("report.co2Card.km")}</span>
        </div>
      </div>
      <p className="hint">
        {t("report.co2Card.note", { grid: factor(data.grid_g_per_kwh), beech: factor(data.beech_kg_per_year), car: factor(data.car_g_per_km) })}
        {data.grid_g_per_kwh === DEFAULT_MIX && <> {t("report.co2Card.defaultMix", { grid: factor(DEFAULT_MIX) })}</>}
      </p>
      {editing && <FactorsDialog data={data} onClose={() => setEditing(false)} onSaved={() => { setEditing(false); reload(); }} />}
    </section>
  );
}

function FactorsDialog({ data, onClose, onSaved }: { data: Co2; onClose: () => void; onSaved: () => void }) {
  const { settings, save, locked } = useSettings();
  const plain = (v: number) => v.toLocaleString(LOCALE, { maximumFractionDigits: 1, useGrouping: false });
  const [car, setCar] = useState(plain(data.car_g_per_km));
  const [mix, setMix] = useState(plain(data.grid_g_per_kwh));
  const values = { car: toNumber(car), mix: toNumber(mix) };
  const within = (key: "co2.car_g_per_km" | "co2.grid_g_per_kwh", ok: boolean) => ok || locked(key);
  const valid = within("co2.car_g_per_km", car.trim() !== "" && values.car >= 1 && values.car <= 1000)
    && within("co2.grid_g_per_kwh", mix.trim() !== "" && values.mix >= 0 && values.mix <= 2000);
  const submit = async () => {
    // one set outside the app would make the server refuse both
    if (await save({ ...(locked("co2.car_g_per_km") ? {} : { "co2.car_g_per_km": values.car }),
      ...(locked("co2.grid_g_per_kwh") ? {} : { "co2.grid_g_per_kwh": values.mix }) })) onSaved();
  };
  return (
    <Dialog title={t("report.co2Card.title")} confirm={t("common.save")} disabled={!valid || !settings || (locked("co2.car_g_per_km") && locked("co2.grid_g_per_kwh"))} onConfirm={() => void submit()} onCancel={onClose}>
      <Field label={t("report.co2Card.car")} hint={t("report.co2Card.carHint")} locked={locked("co2.car_g_per_km")}>
        <div className="input-unit"><input className="input" inputMode="decimal" value={car} disabled={locked("co2.car_g_per_km")}
          onChange={(e) => setCar(e.target.value)} /><span>g/km</span></div>
      </Field>
      <Field label={t("report.co2Card.mix")} hint={t("report.co2Card.mixHint")} locked={locked("co2.grid_g_per_kwh")}>
        <div className="input-unit"><input className="input" inputMode="decimal" value={mix} disabled={locked("co2.grid_g_per_kwh")}
          onChange={(e) => setMix(e.target.value)} /><span>g/kWh</span></div>
      </Field>
    </Dialog>
  );
}
