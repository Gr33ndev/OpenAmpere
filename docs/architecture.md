# Architecture

OpenAmpere is a locally running, open-source app for solar systems with battery storage. It talks directly to the inverter on the home network, without any cloud.

## Principles

- **Local:** All data stays on your own server. The app works without internet.
- **For end users:** Everything can be configured in the web app. A setup wizard detects the device automatically; no configuration files are needed.
- **Safe when writing:**
  - Control functions are off by default and additionally have a test mode.
  - Values are checked before writing and read back afterwards.
  - Every change is recorded in the log.
- **Robust:** The app copes with Modbus proxies, connection drops and restarts. It keeps running in the background even when no browser is open.

## Components

```
┌──────────── Docker container (Proxmox LXC/VM, Raspberry Pi, NAS) ────────────┐
│                                                                              │
│  drivers/              collector           storage (SQLite)       api        │
│  ├ registry (auto)  ─▶ polls every     ─▶  raw data (days)     ─▶ REST       │
│  ├ foxess/ (H3)        5–60 s, one         15-min energy          WebSocket  │
│  ├ saj/ (H2/HS2)       TCP connection      energy per PV string   cloud-compat.│
│  └ modbus.py (base)                        settings, log          web app    │
│                                                                    (PWA)     │
│  control.py: battery, backup power, export limit (switches, test mode)       │
│  cloud_import.py: history from the previous cloud (1 request/min, resumable) │
└──────────────────────────────────────────────────────────────────────────────┘
        ▲ Modbus TCP (direct or via a Modbus proxy)                 ▲ browser/smartphone
     inverter / battery
```

| Component | Purpose |
|---|---|
| `drivers/modbus.py` | Base for all drivers: one persistent, serialized connection. Transient errors such as timeouts or proxy dropouts are retried. Rejections by the device (illegal address) lead to reading registers individually; registers are only blocked if the device really rejects them. On every new connection the serial number is read again before anything else; another device at the address is neither read nor written (`WrongDevice`, #567). |
| `drivers/registry.py` | List of drivers and automatic detection, read-only: FoxESS at device address 247, then SAJ at 1 and 2, then Solarmax at 1, then M-TEC at 252, 255 and 247 (plain Modbus TCP, then RTU frames over TCP); Senec (HTTP, `drivers/senec/`) Enphase (HTTPS with a token, `drivers/enphase/`) and RCT Power (RCT's own protocol on port 8899, `drivers/rct/`) only when chosen. |
| `drivers/foxess/` | FoxESS H3 / H3 Smart / H3 Pro. New or old register map and function code are detected automatically. |
| `drivers/saj/` | SAJ H2 / HS2. Display only for now. |
| `collector.py` | Polls the device, distributes live values via WebSocket and stores them. Individual dropouts do not break the connection. In the "per poll" mode it runs jobs that must not open a connection of their own (a later release of grid charging) right after a reading, before closing it (#711). |
| `inverters.py` | Further inverters of the same installation (#619, `config.inverters`): each polled by an `ExtraCollector` (the collector's connection handling, its serial number kept in `known_device:<id>`), nothing of its own stored. Before the first inverter's reading is stored, `combine()` adds them: PV, battery and their counters summed, the grid from the first inverter (all measure the same house connection) unless one is marked `own_grid`, the house from the balance, the state of charge weighted by capacity. A further inverter without a recent reading makes these sums `null` rather than too low for up to 5 minutes (`GONE_AFTER_S`); after that it is left out (`left_out` in the reading, a notification) until it answers again, and its counters count from its next reading. Each inverter keeps its places in `pv_inputs`. One marked `in_first` (a parallel system whose first inverter reports all values) is only shown, never added. `collector.own` stays the first inverter's own reading; the export limit acts on it only. Battery settings can be changed per inverter (`BatteryControl(runtime, source)`), and `charging.AllGridCharging` charges every battery with a `GridCharging(runtime, source)` of its own (its remote command in `remote_command_extra` by id), the charging power of the settings shared by battery size, each battery planning with its own entered size (the size of the settings, shared, only while one is missing). |
| `power_counters.py` | Energy counters of OpenAmpere's own for a device without counters (#636, e.g. a Solarmax without "Connectivity+"): the driver sets `integrates_power`, the collector integrates PV, grid and battery power (left Riemann sum, not across gaps over 2 minutes) into lifetime counters, kept in the meta table with each reading. |
| `grid_counters.py` | Grid energy when the grid counters of the inverter do not measure the grid connection (#812): for a driver with `GRID_COUNTERS_UNSURE` (SAJ) the collector compares the counters with the live grid power; with the setting `grid.energy_from_power` import and export are integrated from the power. The totals go on without a jump when the setting changes. |
| `storage.py` | SQLite database. Every access, including every read, goes through a lock. A file lock prevents two instances from using the same database. At the start, a damaged database (open error or failed `PRAGMA quick_check`) is renamed to `<db>.damaged-<time>` and OpenAmpere starts with an empty one; the app shows a notice. The password, sessions, app tokens and device state (`KEEP_ON_RESTORE`) are read from the damaged file row by row and taken over; if it had a password that cannot be read, `setup_locked` keeps the first-password setup closed until `openampere reset-password` (an admin of Home Assistant can still set one in the sidebar). A backup restored in the app is checked, gets the current password, sessions, app tokens and secrets, and waits as `<db>.restore`; the process then starts itself again and puts it in place before opening the database, keeping the replaced one as `<db>.before-restore-<time>`. These copies are never deleted automatically. Schema version in `PRAGMA user_version`: `SCHEMA` is version 1 (databases from before had version 0 and count as 1), every change is a step in `MIGRATIONS` and `SCHEMA_VERSION + 1`, each step in one transaction. Before upgrading an existing database, it is copied to `<db>.schema-<old version>` with SQLite's backup API; copies of older versions are deleted (each is as large as the database), and without enough free space for the copy the start stops instead. An older version that finds a newer database (e.g. after the updater rolled back the image) moves it aside as `<db>.newer-<version>-<time>` and continues with `<db>.schema-<its version>`; without that copy it stops with a message. |
| `runtime.py`, `config.py` | Settings: defaults < `config.yaml` < settings from the web app < environment variables. Environment variables appear in the app as **fest eingestellt** (fixed). Changes take effect without a restart. |
| `control.py` | Battery settings and export limit. The limit follows the specified rule (60 % / 70 % of the PV module power, value from the grid operator, none). Anything above what the rule allows is rejected; with a value from the grid operator, every increase requires the operator's approval, whose reference number is logged. |
| `auth.py` | Access protection: a local password (scrypt), session cookie, CSRF header, Origin and Host checks (against DNS rebinding), lockout after failed attempts. Reading on the home network is open; changes require a login, and so do reads of secrets and of values that identify the owner or give access to their data (`PROTECTED_READS`, private settings in `config.PRIVATE`). |
| `tariffs.py` | Electricity tariffs with a start date (fixed price or dynamic), exchange prices per quarter hour (Energy-Charts, aWATTar's hourly prices as a fallback, #701), savings calculation. |
| `charging.py` | Charging from the grid by price or time window, only via remote control with a watchdog (3 min), on SAJ through a 10-minute charge slot that OpenAmpere extends (#377); checks that the battery is really charging; in the time window it can hold the battery with 0 W until the window ends (FoxESS, #702), and with a dynamic tariff while electricity costs at most a price, let go with a PV surplus (#725). With `grid.section_14a` all batteries together charge with at most 4.2 kW (#834). |
| `consumers.py` | Distributes surplus in order of priority: my-PV immersion heater, continuously variable (`drivers/mypv.py`), Shelly/HTTP on or off with hysteresis and minimum times, battery priority, optionally cheap grid power, consideration for a waiting car. Runs in the fast cycle (5 to 15 s). |
| `evcc.py` | Integration with evcc for wallboxes: reads `/api/state` fault-tolerantly, sends charge mode, charge target and charge plan. At `/api/evcc/site`, evcc receives grid, solar and battery, see [evcc.md](evcc.md). |
| `submeters.py` | Measuring devices (#751): Shelly energy meters (Gen2 and newer with `EM`/`EM1` components, Gen1 3EM and EM) in the supply of one device, only read in the fast cycle, never switched and not in the surplus order; their power joins the device list in `devices.py`, so the energy flow and the history show the device on its own. |
| `wallbox/` | Wallboxes without evcc (#318): `native.py` keeps several wallboxes (local key encrypted), reads them in the background with backoff (a portable wallbox is often unplugged), takes part in the surplus order of `consumers.py` with the modes manual, off, solar, minimum + solar and fast, and puts the owner's current back when it lets go (no watchdog on the device); one model per wallbox with the same reading for all (`base.py`); `de_tuya.py` the data points of the portable dé wallbox; `foxess.py` the FoxESS AC EV Charger, read only (no write path, #439; its other modes only simulate the control, #440), read through `modbus.py` with one short connection per read; `weidmueller.py` the Weidmüller AC SMART, only shown (#523), the same way, with its stored current limit and a restart written once on request (#671); `goe.py` the go-e Charger, only shown (#597), with GET requests for its status over its local HTTP API (found by `discovery.find_goe()`); `foxess.py`, `weidmueller.py` and `__init__.py` also the read-only check of the setup (#325). See [wallbox-direct.md](wallbox-direct.md). |
| `cars/` | Cars and their manufacturer's data (#401), read-only: `__init__.py` keeps the cars (password encrypted), looks at the source in the background after each expected delivery, stores every delivery in `car_points` and counts a charge (`car_sessions`) while the car is plugged in at its wallbox from `wallbox/native.py`; `vw_euda.py` reads the Volkswagen group's EU Data Act portal, `bmw_cardata.py` BMW CarData (a login the owner confirms in a browser, its token renewed and stored, #595). See [car.md](car.md), [devices/cars/vw-eu-data-act.md](devices/cars/vw-eu-data-act.md) and [devices/cars/bmw-cardata.md](devices/cars/bmw-cardata.md). |
| `tuya.py` | Local Tuya protocol 3.5 (AES-GCM, session key exchange), one connection per request; the search listens only on broadcast addresses and accepts an announcement only from the address it names. |
| `diagnostics.py` | Read-only diagnostics: blocks with FC03/FC04, scaling, export limit, remote control, optionally the connection limit; plus passively collected connection drops, meter anomalies and reset times of the daily counters. |
| `external.py`, `apitokens.py` | Interface for other apps (#76) under `/api/external/v1`: HTTPS only with a pinned self-signed certificate, a token per app (`read` or `control`, only its SHA-256 stored), pairing by comparing six digits. Reading (live values, and the history through the same functions as the web app's charts) and a fixed list of commands through the same checks as in the app, rate-limited. Described for developers in [external-api.md](external-api.md). |
| `notify.py` | Notifications via ntfy and e-mail, each event only once; reads the collector and, for the charge messages, the wallboxes and evcc. E-mails are queued and sent in the background, a failed one is retried for a day. |
| `mail.py` | E-mail through the owner's own mail server (SMTP, only STARTTLS or TLS with a checked certificate, a time limit for the whole send) and the error texts for the owner. |
| `cloud_import.py` | Imports the history from the previous manufacturer cloud via its customer API, alternatively via ZIP from `tools/cloud-export`. Own measurements are never overwritten. |
| `housepicture.py` | The optional picture of the owner's house on the overview (#793), kept in the `meta` table as `house_picture`, so it is in the backup. Takes only JPEG up to 500 kB and drops what the camera stored (Exif, comments; of the APPn segments only APP0, APP2 and APP14 stay). Checked again when it is read, as a restored backup can hold anything. Readable only after login (`PROTECTED_READS`). |
| `android.py` | The Android app on a tablet (#567) sets `OPENAMPERE_ANDROID`: there is no update helper (a new version is a download of the new app, since Google Play Protect blocks apps that may install packages, #610), there is no Tailscale helper (the Tailscale app for Android), and a gap during a power cut while OpenAmpere did not run counts as missing data, never as an empty battery, and a gap while it asked in vain counts as the inverter switched off only with a charged battery (the tablet has a battery of its own and runs on while the router is dark). The app itself is in `android/`: Chaquopy runs this server in a foreground service and starts it again in a new process when it stops, so a restart the server asks for (e.g. after a restored backup) returns from `main()` instead of `os.execv`. |
| `simulator.py` | Modbus TCP simulator for FoxESS and SAJ, with PV strings, temperatures, export limit and proxy errors. This makes it possible to develop and test without a real system. |
| `web/` | React PWA: dashboard, report, **Mehr** (More) with all settings, setup wizard. |

How to add support for another device: [Writing a driver](writing-a-driver.md).

## Data model

- **samples:** Raw values of every poll (power values, state of charge, power per PV input, temperatures). How long they are kept is configurable.
- **energy_15m:** Energy per quarter hour from the inverter's counters (or OpenAmpere's integrated ones for a device without counters, #636); the consumption is their balance (PV + grid import + battery discharge − feed-in − battery charge), not the inverter's load counter (#346). Kept permanently. `source` indicates the origin, `local` or `cloud`.
- **pv_input_15m:** Energy per PV input (string) and quarter hour, summed up from the power.
- **meta / control_log:** Settings, import progress, log of all control commands.

## Repository contents

- `src/openampere/`: backend, drivers, simulator
- `web/`: web app (PWA)
- `tools/cloud-export/`: backs up the history from the previous cloud while it is still running
- `docs/`: architecture and register documentation
- `scripts/third_party_licenses.py`: generates the license notices for the bundled components

The repository deliberately contains no code, graphics or texts from third-party apps. Only facts such as interfaces, register addresses and data models were adopted.
