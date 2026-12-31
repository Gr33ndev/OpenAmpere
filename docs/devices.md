Deutsch: [devices.de.md](devices.de.md)

# Supported devices

Which devices OpenAmpere works with, what it reads and controls, and what has already been confirmed on a real
system. The page only lists what the code, the [device pages](devices/README.md) and the issues show.

**How to read this page:**

- **Confirmed** means a user checked it on a real system and the issue says so. The device page names the issue.
- **Not yet confirmed** means the support is built from community documentation or the manufacturer's interface
  description and is covered by tests and the simulator, but nobody has reported it from a real system yet. It may
  well work. Please tell us, see [below](#your-device-is-missing-or-behaves-differently).
- Control is **off by default** for every inverter ("Nur ansehen", view only). Under **Mehr → Steuerung und Protokoll**
  (More → Control and log) you switch it to "Testen" (test) or "Aktiv" (active).

## Confirmed on a real system

The evidence is on each device page. What EKD sold the devices as: [sales names and models](devices/topics/names.md).

<!-- generated:confirmed from docs/devices/support.json by scripts/device-support.mjs; edit it there -->

| Device | Confirmed on a real system? |
|---|---|
| [FoxESS H3, newer firmware](devices/foxess/h3.md) | ✅ Monitoring and control confirmed |
| [FoxESS H3, older firmware / H3 Smart / H3 Pro](devices/foxess/h3.md) | Not yet confirmed |
| [SAJ H2 / HS2](devices/saj/h2-family.md) | ✅ Monitoring confirmed and in daily use on a "3P-X E2" (older "Ampere.StoragePro"); of the control the backup reserve (taken over and kept) and grid charging confirmed so far; H2, HS2 and AS2 not yet confirmed |
| [Solarmax MAX.STORAGE ("AMPERE.Storage")](devices/solarmax/max-storage.md) | Monitoring confirmed (detection, live values, grid direction); battery direction derived from one report |
| [M-TEC Energy-Butler GEN3](devices/mtec/energy-butler.md) | Detection, monitoring and signs confirmed (in the Home Assistant app) |
| [Senec.Home V3 / V2.1](devices/senec/home-v3.md) | Not yet confirmed |
| [Enphase IQ Gateway with IQ Battery](devices/enphase/iq-gateway.md) | Not yet confirmed |
| [RCT Power Storage DC / AC, Power Inverter](devices/rct/power-storage.md) | Not yet confirmed |
| [Immersion heater, heat pump (SG-Ready)](devices/topics/consumers.md) | Not yet confirmed |
| [Heat pump or other device with a Shelly energy meter](devices/shelly/energy-meter.md) | ✅ Monitoring confirmed on one Pro 3EM (three-phase) and two first-generation 3EM; other models not yet confirmed |
| [Immersion heater my-PV AC ELWA-E, AC ELWA 2, AC THOR](devices/mypv/elwa.md) | ✅ Monitoring and switching on and off confirmed on one AC ELWA 2; control by solar surplus not yet confirmed |
| [FoxESS AC EV Charger ("Ampere.ChargePro")](devices/foxess/ac-charger.md) | ✅ Monitoring confirmed on two chargers of EKD systems, on one also while charging; setting the work mode confirmed; control of charging not yet confirmed |
| [Weidmüller AC SMART ("AMPERE.Charge")](devices/weidmueller/ac-smart.md) | ✅ Monitoring confirmed on an "AMPERE.Charge" while idle and charging on three phases |
| [go-e Charger](devices/goe/charger.md) | Confirmed: found and shown while charging |
| [Portable dé wallbox (Tuya Wi-Fi)](devices/tuya/de-portable.md) | ✅ Monitoring confirmed; control not yet confirmed |
| [Wallbox through evcc](devices/topics/wallboxes.md) | Not yet confirmed |
| [Cars of the Volkswagen group (Volkswagen, Audi, Škoda, SEAT, CUPRA)](devices/cars/vw-eu-data-act.md) | Not yet confirmed |
| [BMW and MINI cars](devices/cars/bmw-cardata.md) | Not yet confirmed |

<!-- /generated:confirmed -->

## Inverters and batteries

All inverters are connected via Modbus TCP, default port 502. Setup detects the device by reading only, in this
order: FoxESS at device address (unit id) 247, then SAJ at 1 and 2, then Solarmax at 1, then M-TEC at 252, 255 and 247.

| Device / model | Register map / detection (unit id) | Read | Control | Notes |
|---|---|---|---|---|
| FoxESS H3, newer firmware | `foxess_h3_new`; chosen when the energy counters at 39601 answer (unit 247) | Yes | Yes: work mode, backup power reserve and limits, remote control for grid charging, export limit | The 12 kW [E3](devices/topics/names.md) uses this map (#733); the map of the 22 kW type is still open in [h3.md](devices/foxess/h3.md). #11 confirmed the new map on an H3; the issue form's device choice covers H3, H3 Smart, H3 Pro and the E3, so the exact variant is not stated. The export limit (46616) is known from community documentation for the H3 Smart; it is confirmed on a real system with the new map (#196). A second PV inverter measured by meter 2 (38901, 38914) can be counted under "Meine Anlage" (#635). |
| FoxESS H3, older firmware | `foxess_h3_legacy`; chosen when the new map does not answer but the counters at 32000 do (unit 247) | Yes | Yes: work mode, backup power reserve and limits, remote control for grid charging. No export limit (no known register) | Battery health (SoH, 31090) needs firmware 1.80 or newer. House consumption is the sum of the three phases (no total register). |
| FoxESS H3 Smart (model string `H3-…-Smart` or `H3-…-M`) | `foxess_h3_new` (unit 247) | Yes | Yes, as above | The export limit registers come from community documentation for this model. |
| FoxESS H3 Pro (model string `H3-Pro-…` or `P3-Pro-…`) | `foxess_h3_new` (unit 247) | Yes | Yes, as above | |
| SAJ H2 (type code 0x005A, 0x005B), SAJ HS2 (0x005C, 0x005D), "3P-X E2" (0x005E, three-phase) | `saj_h2`; identification block 0x8F00 plus a plausibility check of work mode and state of charge (unit 1 or 2, both are tried) | Yes | Yes: battery settings (self-use and backup only, with the reserve of the backup mode), export limit, grid charging through a charge slot (#377) | Control registers from SAJ's H2 protocol, written the same way by home-assistant-saj-h2-modbus and evcc. SAJ has no remote control that ends by itself: grid charging uses a short charge slot that OpenAmpere extends (see [h2-family.md](devices/saj/h2-family.md)). Still to verify: the signs of battery and grid power, and whether the PV counter covers all MPPTs. Some firmware lacks the summed grid counters (0x4167); then the L1 counters are used. A second PV inverter measured by Meter B (0x40A3) can be counted under "Meine Anlage" (#419). If the rated power the inverter reports cannot be checked against its type (outside its power class, or no class, as for 0x005E), OpenAmpere changes the export limit only after the owner confirmed the rated power from the type plate in the app (#492). On some installations the previous IQ box keeps the Modbus connection busy while it is in the network; OpenAmpere then cannot connect until a few minutes after the box is cut from the network, and which message it shows meanwhile is not known (#469). On another 0x005E OpenAmpere read the inverter while the box stayed connected (#576). On one 0x005E commands from the EKD app also arrived over the inverter's own communication module, so blocking the box alone did not keep settings from being reset (see [iq-box.md](devices/topics/iq-box.md), [discussion #763](https://github.com/Gr33ndev/OpenAmpere/discussions/763)). |
| SAJ AS2 (type code 0x0055, 0x0056) and other codes in the SAJ family range 0x0050–0x006F | `saj_h2`, as above. Unknown codes in the family range are accepted with a warning in the log | Yes | No | Read with the same register map as the H2 and HS2. |
| Solarmax MAX.STORAGE, MAX.STORAGE Ultimate | `solarmax_max_storage`; input registers 100–126 (FC04) with a plausibility check of firmware, device state, nominal power and state of charge (unit 1) | Yes: PV, battery, house, grid, state of charge; energy counters with "Connectivity+", otherwise OpenAmpere integrates the powers | No | Built from Solarmax's register list (#519). 32-bit values with the low word first; Solarmax counts charging and export as positive, the driver turns them around. Without "Connectivity+" the energy history comes from the integrated powers (#636). The device takes only one Modbus TCP connection: switch other readers (e.g. evcc) off first. OpenAmpere never writes: EKD switched the storage function off remotely in 2025. Details on the [device page](devices/solarmax/max-storage.md). |
| Senec.Home V3 (hybrid, hybrid duo, also LFP), V2.1 | `senec_lala`: the local web interface `lala.cgi` (HTTPS with a self-signed certificate, else HTTP; no Modbus). Not detected automatically: chosen in the setup | Yes: PV, battery, house, grid, state of charge; no energy counters | No | Built from open projects (#521). Asked at most every 30 s. Details on the [device page](devices/senec/home-v3.md). |
| Enphase IQ Gateway with IQ Batteries | `enphase_local`: the gateway's local HTTPS API with an access token from the owner's Enphase account (valid one year; no Modbus). Not detected automatically: chosen in the setup with the token | Yes: PV, battery, state of charge; grid and house with consumption CTs; no energy counters | No | Built from Enphase's tech brief, pyenphase and evcc (#522). Asked at most every 15 s. Details on the [device page](devices/enphase/iq-gateway.md). |
| RCT Power Storage DC, Storage AC, Power Inverter | `rct_serial`: RCT's own protocol on TCP port 8899, the one the RCT app uses (no Modbus TCP). Not detected automatically: chosen in the setup | Yes: PV (2 inputs), battery, house, grid, state of charge and health, energy counters | No | Built from RCT's protocol description (#646). Only the inverter at the address is read, not further devices of a plant behind it. Details on the [device page](devices/rct/power-storage.md). |
| M-TEC Energy-Butler GEN3 | `mtec_gen3`; serial number, running state and state of charge (units 252, 255, 247; plain Modbus TCP, then RTU frames over TCP). Port 502, or 5743 on older module firmware | Yes: PV (2 inputs), battery, house, grid, state of charge and health, energy counters | No | Built from M-TEC's register document and MTECmqtt (#520). The module takes only one Modbus connection: switch other readers (e.g. the Modbus integration of Home Assistant) off first. Details on the [device page](devices/mtec/energy-butler.md). |

More about the FoxESS H3 family:

- **The model string is only a hint.** The driver always checks which register map really answers and prefers the
  newer one. Whether the measurement registers are read as input registers (FC04) or holding registers (FC03) is
  also detected automatically, because the sources disagree.
- If detection gets it wrong, you can choose the register map and the read method yourself under
  **Mehr → Verbindung → Für Experten** (More → Connection → For experts).
- **Very few Modbus TCP connections at a time** (#311): when other programs or
  the previous IQ box take all of them, the inverter accepts OpenAmpere's connection and closes it right away. OpenAmpere reports this as "gerade belegt" (currently busy). The
  fix is in the [README](../README.md) under "Der Wechselrichter lässt gerade keine weitere Verbindung zu".
- **Settings written by OpenAmpere can be reset** by a previous smartbox that fetches its targets from the cloud.
  In #25 a user kept changes to the backup power reserve and price-based grid charging after blocking the smartbox's
  internet access. See "The previous Smartbox resets settings" in the [README](../README.md).
- **The lower limit in backup mode may be 0 %** (#69). Whether every device and firmware accepts 0 % is not yet
  confirmed.
- **The backup power reserve may be below 10 %, but only after a warning** (#313) that appears every time it is set
  below 10 %. While it is below 10 %, the app shows a warning. At a real system (FoxESS H3) the inverter accepted and
  kept a value below 10 %. Other apps (Home Assistant) stay at 10 % or more.
- **Off-grid detection** uses bit 0 of register 39065. In #89 a single reading had the bit set while the system was
  feeding into the grid, so OpenAmpere now needs two readings in a row and ignores the bit while the grid meter shows
  import or export. In #93 an inverter that was switched off on purpose had been counted as a power outage.
- **Temperatures:** register 39141 (inverter) counts 0.1 °C, checked against another reader (#11). The "battery"
  temperature from 37611 is the temperature of the BMS electronics, not of the cells (#16).

Registers, behaviour and sources per device: [docs/devices/](devices/README.md) and [NOTICE](../NOTICE).

## Immersion heaters

| Device / model | Connection | Read | Control | Notes |
|---|---|---|---|---|
| my-PV AC ELWA-E, AC ELWA 2, AC THOR | Modbus TCP, port 502, unit id 1 | Power setpoint (1000), water temperature (1001), target temperature (1002), status (1003), second sensor of an AC ELWA 2 (1030) | Power setpoint only (register 1000), continuously by solar surplus, optionally with cheap grid power | In the heater's web interface set the control type to "Modbus TCP" and the control timeout a little longer than OpenAmpere's interval; without a new value the heater switches off. OpenAmpere writes no other register, as the manufacturer asks not to write others frequently. Switching on and off confirmed on one AC ELWA 2; control by solar surplus tested with a simulator only. |

## Relays and switched devices

For immersion heaters without Modbus, heat pumps and other loads. These devices are only switched on or off, with
a minimum run time and a minimum pause time. OpenAmpere does not read their power; it uses the power you enter.

| Device | How OpenAmpere switches it | Notes |
|---|---|---|
| Shelly Gen1 relays | `http://<address>/relay/<channel>?turn=on` or `off` | Channel selectable. |
| Shelly Gen2 and newer | `http://<address>/rpc/Switch.Set?id=<channel>&on=true` or `false` | Channel selectable. |
| Any device with web addresses | One address for on, one for off (http or https) | Any device in the home network that can be switched by calling an address. |
| Heat pump with SG-Ready input | Via a relay above that switches the SG-Ready contact | OpenAmpere only switches the relay; what the heat pump does with the signal is set on the heat pump. |

**A relay that OpenAmpere switched on stays on while OpenAmpere is stopped or uninstalled.** When it stops, OpenAmpere
only sets adjustable devices (such as the immersion heaters above) to 0 W. OpenAmpere gives relays no time limit: they keep their
state until OpenAmpere runs again and switches them as needed. Before you stop or uninstall OpenAmpere, set these
devices to **Aus** (Off) on the **Geräte** (Devices) page.

## Energy meters in front of a device

For a heat pump or another large device that sits behind its own meter (#751). OpenAmpere only reads the meter and
shows the device on its own in the energy flow, on the devices tab and in the history; the device stays part of the
house load, so nothing is counted twice. Set up under **Mehr → Verbindung → Strommessung einzelner Geräte**.

| Device | How OpenAmpere reads it | Notes |
|---|---|---|
| Shelly Pro 3EM, 3EM-63 Gen3 (three-phase profile) | `http://<address>/rpc/EM.GetStatus?id=<id>`, `total_act_power` | Read only, never switched. Details: [devices/shelly/energy-meter.md](devices/shelly/energy-meter.md). |
| Shelly Pro EM, EM Gen3, Pro 3EM (one-phase profile) | `http://<address>/rpc/EM1.GetStatus?id=<channel>`, `act_power` | Channel selectable. |
| Shelly 3EM (first generation) | `http://<address>/status`, `total_power` | Sum of the three phases. Choose the profile under "Advanced" (#778). |
| Shelly 3EM or EM (first generation), one channel | `http://<address>/emeter/<channel>`, `power` | Channel selectable, profile under "Advanced" (#778). |

## Wallboxes

| Device | Connection | Read | Control | Notes |
|---|---|---|---|---|
| Wallboxes and vehicles supported by [evcc](https://evcc.io) | evcc's REST API; evcc gets grid, solar and battery readings from OpenAmpere (`/api/evcc/site`) | Charge points, charging power, sessions; state of charge and range if the car is set up in evcc | Charging mode, charging target, minimum charge, charging plan, home battery priority | Which wallboxes work is decided by evcc, see the [evcc documentation](https://docs.evcc.io). Setup: [evcc.md](evcc.md). |
| Portable 11 kW wallbox sold as "dé" (Tuya Wi-Fi) | Local Tuya protocol 3.5 in the home network (TCP 6668); needs the device's local key from Tuya's developer platform, no cloud afterwards | State, charging power, current per phase, set current, energy of the session | Charging mode (manual, off, solar, minimum + solar, fast), current in the wallbox's steps; several wallboxes | Without evcc. Often unplugged: shown as not reachable, reconnects by itself. Setup: [wallbox-direct.md](wallbox-direct.md). Details: [devices/tuya/de-portable.md](devices/tuya/de-portable.md). |
| FoxESS AC EV Charger | Modbus TCP in the home network (port 502, unit ID 1), read only except the work mode and, with real control, the current and start/stop; one short connection per read | State, charging power, current per phase, highest current, how it starts charging | its work mode on request (e.g. to unlock it, #464); charging only as a test after the owner agrees (#465): start, stop, current, 1/3 phases (#478) | Without evcc, never together with evcc. On EKD systems the previous smartbox must stay disconnected from the network (LAN cable pulled) or from power. Setup: [wallbox-direct.md](wallbox-direct.md). Details: [devices/foxess/ac-charger.md](devices/foxess/ac-charger.md). |
| Weidmüller AC SMART | Modbus TCP in the home network (port 502, unit ID 255), one short connection per read; the wallbox takes only one Modbus client | State, charging power, current and voltage per phase, energy and duration of the charge, current limits, firmware | No (only the mode "manual"); on request the stored current limit and a restart (#671) | Built from Weidmüller's public register document (#523). Values of 4 bytes with the low word first. While evcc or the previous smartbox holds its Modbus connection, OpenAmpere cannot read it. Details on the [device page](devices/weidmueller/ac-smart.md). |
| go-e Charger | Its local HTTP API in the home network (port 80, no login), switched on in the go-e app: API v2, or API v1 on older hardware; only GET requests for the status | State, charging power, current and voltage per phase, energy and (API v2) duration of the charge, offered and highest current, firmware | No (only the mode "manual") | Built from go-e's public API descriptions (#597). Found by the search in the setup, also in the Home Assistant app. Details on the [device page](devices/goe/charger.md). |

## Cars

| Car | Connection | Read | Control | Notes |
|---|---|---|---|---|
| Volkswagen, Audi, Škoda, SEAT, CUPRA | The Volkswagen group's EU Data Act portal with the owner's brand account (cloud, optional); needs a one-time setup in a browser | State of charge, range, odometer, plug and charging state, every 15 minutes and at least 15 minutes late; charges at a wallbox OpenAmpere controls | none (read-only) | Setup: [car.md](car.md). Details: [devices/cars/vw-eu-data-act.md](devices/cars/vw-eu-data-act.md). |
| BMW, MINI | BMW CarData with the owner's account (cloud, optional); a client ID from the brand's portal and a login confirmed once in a browser, no password; the owner must be the primary user of the car | State of charge, range, odometer, plug and charging state, charge limit, about every 40 minutes (BMW allows 50 requests a day per account), only as fresh as the car's last report; charges at a wallbox OpenAmpere controls | none (read-only) | Not yet confirmed with a real car. Setup: [car.md](car.md#bmw-and-mini). Details: [devices/cars/bmw-cardata.md](devices/cars/bmw-cardata.md). |

## Your device is missing or behaves differently?

1. In the app, open **Mehr → Diagnose → Diagnose starten** (More → Diagnostics → Start diagnostics). The diagnostics
   only read and change nothing.
2. Tap **Bericht kopieren** (Copy report) and paste it into the
   [device report form](https://github.com/Gr33ndev/OpenAmpere/issues/new?template=device_report.yml). Please
   remove IP addresses, passwords and API keys. German is welcome.

Each report helps to move a row from "not yet confirmed" to "confirmed". If you want to add a new device yourself, see
[writing-a-driver.md](writing-a-driver.md).
