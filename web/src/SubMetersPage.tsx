// SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
// SPDX-License-Identifier: MIT
import { type ReactNode, useEffect, useState } from "react";
import { postJson, putJson, useResource } from "./api";
import { DeviceIcon } from "./DevicesPage";
import { kw } from "./format";
import { t } from "./i18n";
import type { PageProps } from "./SettingsPages";
import { Button, Dialog, Field, HOST_INPUT, hostText, LoadState, Notice, SubPage, toast } from "./ui";

/** A meter in the supply of one device (#751): OpenAmpere only reads it, it never switches anything. */
export type SubMeterData = {
  id?: string; name: string; host: string; kind: "shelly_em" | "shelly_em1" | "shelly_3em_gen1" | "shelly_emeter_gen1";
  channel: number; heat_pump: boolean; enabled: boolean; consumer: string;
  reading?: { power_w: number | null; error: string | null; at: number };
};

const template = (): SubMeterData => ({ name: t("devices.subMeters.heatPumpName"), host: "", kind: "shelly_em", channel: 0,
  heat_pump: true, enabled: true, consumer: "" });

function Editor({ value, switched, onSave, onCancel, onRemove, busy }: {
  value: SubMeterData; switched: { id: string; name: string }[]; onSave: (m: SubMeterData) => void; onCancel: () => void;
  onRemove?: () => void; busy: boolean;
}) {
  const [m, setM] = useState(value);
  const [removing, setRemoving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const set = (patch: Partial<SubMeterData>) => { setM((x) => ({ ...x, ...patch })); setResult(null); };
  const valid = !!(m.name.trim() && m.host.trim());
  const test = async () => {
    setTesting(true);
    try {
      const { reading: _r, ...body } = m;
      const { power_w } = await postJson<{ power_w: number }>("/api/submeters/test", body);
      setResult({ ok: true, text: t("devices.subMeters.testOk", { power: kw(power_w) }) });
    } catch (e) {
      setResult({ ok: false, text: (e as Error).message });
    } finally {
      setTesting(false);
    }
  };
  return (
    <div className="card form">
      <div className="device-card-head">
        <DeviceIcon kind={m.heat_pump ? "heat_pump" : "switch"} size={36} />
        <strong className="grow">{t("devices.subMeters.kindLabel")}</strong>
      </div>
      <Field label={t("common.name")}><input className="input" value={m.name} maxLength={40} onChange={(e) => set({ name: e.target.value })} /></Field>
      <Field label={t("devices.subMeters.measures")}>
        <select className="input" value={m.heat_pump ? "heat_pump" : "other"} onChange={(e) => set({ heat_pump: e.target.value === "heat_pump" })}>
          <option value="heat_pump">{t("devices.subMeters.heatPump")}</option>
          <option value="other">{t("devices.subMeters.otherDevice")}</option>
        </select>
      </Field>
      {(!!switched.length || !!m.consumer) && (
        <Field label={t("devices.subMeters.linked")} hint={t("devices.subMeters.linkedHint")}>
          <select className="input" value={m.consumer} onChange={(e) => set({ consumer: e.target.value })}>
            <option value="">{t("devices.subMeters.notLinked")}</option>
            {switched.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </Field>
      )}
      <Field label={t("devices.subMeters.ip")}>
        <input className="input" value={m.host} {...HOST_INPUT} placeholder={t("devices.editor.example", { example: "192.168.178.41" })}
          onChange={(e) => set({ host: hostText(e.target.value) })} />
      </Field>
      <details className="advanced">
        <summary>{t("common.advanced")}</summary>
        <Field label={t("devices.subMeters.profile")} hint={t("devices.subMeters.profileHint")}>
          <select className="input" value={m.kind} onChange={(e) => set({ kind: e.target.value as SubMeterData["kind"] })}>
            <option value="shelly_em">{t("devices.subMeters.threePhase")}</option>
            <option value="shelly_em1">{t("devices.subMeters.onePhase")}</option>
            <option value="shelly_3em_gen1">{t("devices.subMeters.gen1Total")}</option>
            <option value="shelly_emeter_gen1">{t("devices.subMeters.gen1Channel")}</option>
          </select>
        </Field>
        {m.kind !== "shelly_3em_gen1" && (
          <Field label={t("devices.editor.channel")} hint={t("devices.subMeters.channelHint")}>
            <select className="input" value={m.channel} onChange={(e) => set({ channel: Number(e.target.value) })}>
              {[0, 1, 2].map((c) => <option key={c} value={c}>{c}</option>)}
            </select>
          </Field>
        )}
      </details>
      <Button variant="secondary" busy={testing} disabled={!valid} onClick={() => void test()}>{t("devices.subMeters.test")}</Button>
      {result && <Notice kind={result.ok ? "ok" : "warn"}>{result.text}</Notice>}
      <p className="hint">{t("devices.subMeters.readOnlyHint")}</p>
      <div className="button-row">
        <Button busy={busy} disabled={!valid} onClick={() => onSave(m)}>{t("common.save")}</Button>
        <Button variant="secondary" onClick={onCancel}>{t("common.cancel")}</Button>
        {onRemove && <button type="button" className="link danger-link" onClick={() => setRemoving(true)}>{t("devices.subMeters.remove")}</button>}
      </div>
      {removing && onRemove && (
        <Dialog title={t("devices.editor.removeQuestion", { name: value.name })} confirm={t("common.remove")} danger
          onCancel={() => setRemoving(false)} onConfirm={() => { setRemoving(false); onRemove(); }}>
          <p>{t("devices.subMeters.removeHint")}</p>
        </Dialog>
      )}
    </div>
  );
}

/** Mehr → Verbindung → Strommessung: meters that show a device on its own (#751). */
export function SubMetersPage({ onBack }: PageProps) {
  const { data, error, reload, setData } = useResource<{ meters: SubMeterData[] }>("/api/submeters");
  const { data: consumers } = useResource<{ consumers: { id?: string; name: string }[] }>("/api/consumers");
  const switched = (consumers?.consumers ?? []).flatMap((c) => (c.id ? [{ id: c.id, name: c.name }] : []));
  const [list, setList] = useState<SubMeterData[] | null>(null);
  const [editing, setEditing] = useState<number | SubMeterData | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (data) setList(data.meters); }, [data]);

  const persist = async (next: SubMeterData[]) => {
    setBusy(true);
    try {
      const saved = await putJson<{ meters: SubMeterData[] }>("/api/submeters", { meters: next.map(({ reading: _r, ...m }) => m) });
      setData(saved);
      setEditing(null);
      toast(t("common.saved"));
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setBusy(false);
    }
  };

  let body: ReactNode;
  if (!list) {
    body = <LoadState error={error} onRetry={reload} />;
  } else if (typeof editing === "number") {
    body = <Editor value={list[editing]} switched={switched} busy={busy} onCancel={() => setEditing(null)}
      onSave={(m) => void persist(list.map((x, i) => (i === editing ? m : x)))}
      onRemove={() => void persist(list.filter((_, i) => i !== editing))} />;
  } else if (editing) {
    body = <Editor value={editing} switched={switched} busy={busy} onCancel={() => setEditing(null)} onSave={(m) => void persist([...list, m])} />;
  } else {
    body = (
      <>
        <p className="hint">{t("devices.subMeters.intro")}</p>
        {list.length ? (
          <div className="card menu">
            {list.map((m, i) => (
              <button type="button" key={m.id ?? i} className="device-row-compact" onClick={() => setEditing(i)}>
                <DeviceIcon kind={m.heat_pump ? "heat_pump" : "switch"} size={36} />
                <span className="grow"><strong>{m.name}</strong><span className="menu-hint">{m.reading?.error
                  ?? (m.reading?.power_w != null ? kw(m.reading.power_w) : m.host)}</span></span>
                <span className="link">{t("devices.consumersPage.edit")}</span>
              </button>
            ))}
          </div>
        ) : <p className="hint">{t("devices.subMeters.empty")}</p>}
        {list.length < 8 && <Button onClick={() => setEditing(template())}>{t("devices.subMeters.add")}</Button>}
      </>
    );
  }
  return <SubPage title={t("devices.subMeters.title")} onBack={editing !== null ? () => setEditing(null) : onBack}>{body}</SubPage>;
}
