# Control by the grid operator (§ 14a EnWG, § 9 EEG)

> **Not official information.** Compiled by the OpenAmpere contributors; can be incomplete or wrong. No affiliation
> with EKD, the manufacturers or grid operators named here. **Not legal advice:** ask your grid operator or installer
> what applies to your connection. See [Device knowledge](../README.md).

**Applies to:** installations in Germany with a controllable consumer (wallbox, heat pump, a battery that charges
from the grid) or a PV system the grid operator may limit · **OpenAmpere:** takes no part in this control; it reads
none of the signals below today · **Confirmed on a real device:** open (desk research only,
[#480](https://github.com/Gr33ndev/OpenAmpere/issues/480))

## Summary

- The grid operator sends its signal through the smart meter gateway to a **control box** (Steuerbox) at the meter.
  From there it goes either **directly** to each device (a relay contact on the device's own input) or to an
  **energy manager** (EMS/HEMS) that shares the limit among the devices.
- **OpenAmpere is not such an energy manager.** An energy manager must carry out every command without delay, keep its
  devices controllable at all times, hold fail-safe limits when the connection is lost and keep proof for two years.
  A tablet that can run empty or a server that can be switched off cannot promise that.
- Where a device has an input of its own, the owner can choose **direct control** and tell the grid operator so. With
  direct control each device keeps at least 4.2 kW, which for two devices is more than an energy manager would keep.
- OpenAmpere must never work against the control box. Reading the signal, so that OpenAmpere does not start grid
  charging or raise a limit while it is active, is planned only after checks on real devices
  ([#688](https://github.com/Gr33ndev/OpenAmpere/issues/688)).
- A classic FoxESS H3 / AC3 and an SAJ H2 have **no input for this signal**: there is no direct path for them.

## Who is affected

| Fact | Status | Source |
|---|---|---|
| § 14a EnWG is mandatory only for controllable consumers commissioned from 1 January 2024. Older devices take part only if the owner opts in, and opting in cannot be undone. | documented | BNetzA BK6-22-300, Anlage 1, Ziff. 3.1, 10.3, 10.4 |
| A home battery counts only for what it takes from the grid: only charging from the grid is limited, never discharging. It counts even when it is set to charge from PV only, because that setting can be changed quickly. | documented | BNetzA BK6-22-300, Anlage 1, Ziff. 2.4.1; reasons ("Gründe") p. 20 |
| The owner chooses per device between direct control and control through an energy manager and tells the grid operator. Grid operators asked to force an energy manager from five devices on; the BNetzA rejected that. | documented | BNetzA BK6-22-300, Anlage 1, Ziff. 4.4; reasons p. 34 |
| With direct control each device keeps 4.2 kW. An energy manager keeps 4.2 kW + (n − 1) × GZF × 4.2 kW for all its devices together, e.g. 7.56 kW for two devices instead of 8.4 kW. | documented | BNetzA BK6-22-300, Anlage 1, Ziff. 4.5.1, 4.5.2 |
| The reduced grid fee (module 1, 2 or 3) applies only while the owner meets these duties. No claw-back or fine was found. | documented | BNetzA BK8-22/010-A, Tenor 1 |
| Until a smart meter gateway is installed and tested, newer PV systems with a feed-in tariff are limited to 60 % at the grid connection point; systems commissioned from 1 January 2023 to 24 February 2025 are exempt. The size up to which this applies differs between sources and versions of the law (2025 amendment); check the current text of § 9 EEG or ask the grid operator. | open (size threshold) | EEG § 9 (2), § 100 (3b), read in [#480](https://github.com/Gr33ndev/OpenAmpere/issues/480) |

## What an energy manager would have to do

| Fact | Status | Source |
|---|---|---|
| Carry out a command without delay and keep the devices controllable at all times. | documented | BNetzA BK6-22-300, Anlage 1, Ziff. 4.2, 4.6 |
| Hold the fail-safe limits the control box sends (with EEBus for 2 to 24 h, starting 120 s after the last heartbeat) while the connection is lost; a fault on the owner's side must be fixed at once or the system limited to the minimum power. | documented | VDE FNN note on Tenorziffer 2a, § 5.2; EEBus LPP test specification § 6 |
| Let the owner show how a command was carried out and keep that for two years; per-minute power values are recommended unless the device confirms commands itself. | documented | BNetzA BK6-22-300, Anlage 1, Ziff. 7; VDE FNN note on Tenorziffer 2b |
| No interface is required by law; EEBus is the recommended minimum, other interfaces must be agreed between the parties. | documented | VDE FNN note on Tenorziffer 2a, ch. 7; BNetzA Mitteilung Nr. 5 |
| Relays of the control box: controllable consumers on W4 (closed = limited to the minimum); generation on S1 = 60 %, S2 = 30 %, W3 = 0 %; no relay closed = 100 %. | documented | VDE FNN note on Tenorziffer 2a, ch. 6 |

## What the devices offer

| Device | Input for the control box | Readable over the interface OpenAmpere uses | Status | Source |
|---|---|---|---|---|
| FoxESS H3 Smart / H3-M / P3-SH | Ripple control input (needs grid code VDE 4105 and "RCR Enable"): DRM1/2/3 = 60/30/0 % (table; the example text gives 30 % for DRM1), DRM4 = off, DRM0 = grid charging limited to 4.2 kW | 49241 ripple control on, 49242 trigger signal K1–K4, 49251 "PV power limited" | documented; open (DRM1 level, whether the registers answer and what they show while a contact is closed) | FoxESS manual (H3 Smart, V1.0.4, § 7.1–7.2); FoxESS Modbus definition V1.05.04, table 3-12 |
| FoxESS H3 Pro | DRM0 = grid charging 4.2 kW through DryIn1; whether it also has the 60/30/0 % levels is open (one manual version names only DRM0) | Probably the same registers | documented (DRM0); open (other levels, registers) | FoxESS manual (H3 Pro, V1.0.2, § 7.2–7.3) |
| FoxESS H3 / AC3 (classic) | None for Germany (only the Australian DRM0, no 4.2 kW limit) | – | documented | FoxESS manual (H3, V1.1) |
| SAJ H2 | None for Germany (only AS/NZS 4777 DRM) | No register known | documented | SAJ H2 manual |
| FoxESS AC charger | A hardware input for the dimming signal on newer models (named DI1 in the research); dimming level not known | Not found | derived | [foxess/ac-charger.md](../foxess/ac-charger.md), [#318](https://github.com/Gr33ndev/OpenAmpere/issues/318) |
| Weidmüller AC SMART | A digital input can release charging or limit the current | 310 / 705; open whether they show the input | derived (manual read through a secondary copy) | [weidmueller/ac-smart.md](../weidmueller/ac-smart.md) |
| go-e Charger (except Gemini flex) | Input on the signal wires, current set in the go-e app | API v2 `din` (not read by OpenAmpere) | documented | go-e "§ 14a EnWG Konformität" |

Whether a FoxESS remote-control command (46001 ff., OpenAmpere's grid charging) or the export limit OpenAmpere writes
respects an active DRM0 / ripple control limit is **open**: no document says so.

The previous EKD smartbox may act as an energy manager on some systems; that is not confirmed for any installation
([iq-box.md](iq-box.md)).

## Decisions in OpenAmpere

| Decision | Why | Issue/PR |
|---|---|---|
| OpenAmpere does not take the role of an energy manager under § 14a, and it does not take part as EEBus energy manager for now. | The fail-safe and proof duties do not fit software that can stop at any moment; the liability stays with the owner; direct control keeps more power. To be looked at again only if owners with a classic H3 or SAJ who opted into § 14a ask for it. | [#480](https://github.com/Gr33ndev/OpenAmpere/issues/480), [#318](https://github.com/Gr33ndev/OpenAmpere/issues/318) |
| OpenAmpere never writes the ripple control registers (49206, 49241, 49243–49246). | They belong to the installer and the grid operator. | [#480](https://github.com/Gr33ndev/OpenAmpere/issues/480) |
| With the setting "my connection is controlled under § 14a" (off by default) OpenAmpere never charges the batteries from the grid with more than 4.2 kW, all together. The limit is always on, not only during a reduction; an SAJ gets the next lower whole percent. Wallboxes and other devices are not limited by it. | On most devices OpenAmpere cannot see whether a reduction is active. 4.2 kW is what every device keeps, so this stays compatible without the signal. | [#834](https://github.com/Gr33ndev/OpenAmpere/issues/834), [#688](https://github.com/Gr33ndev/OpenAmpere/issues/688) |
| OpenAmpere never works around the FoxESS AC charger's own dimming input. Whether the charger reports a dimming over Modbus is open, so OpenAmpere cannot yet hold back a higher current while it dims. | The charger's own input is the direct path. | [#318](https://github.com/Gr33ndev/OpenAmpere/issues/318), [#465](https://github.com/Gr33ndev/OpenAmpere/issues/465) |

## Open questions

- Do 49241, 49242 and 49251 exist on the classic H3, the H3 Smart and the H3 Pro, and what do they read while a
  contact is closed?
- On FoxESS, which wins: DRM0 / ripple control or a remote-control charge command?
- Is DRM1 60 % (table) or 30 % (example text) in the H3 Smart manual, or is that the configurable K1 ratio?
- What does go-e `din` return, and do the FoxESS charger or the Weidmüller registers show the input?

Owners with a control box who can read these registers or watch what happens while it switches are welcome to report
in [#688](https://github.com/Gr33ndev/OpenAmpere/issues/688), in German too.

## Sources

- BNetzA BK6-22-300 (Beschluss with reasons and Anlage 1), BNetzA Mitteilungen 1 to 6, BK8-22/010-A (grid fees).
- § 14a EnWG; MsbG §§ 29 and 34; EEG §§ 9, 52 and 100.
- VDE FNN notes on Tenorziffer 2a, 2b, 2c and 2f (v1.0, 2025); EEBus LPP test specification.
- FoxESS manuals (H3/AC3, H3 Smart, H3 Pro) and Modbus definition V1.05.04; SAJ H2 manual; go-e "§ 14a EnWG
  Konformität".
- Desk research in [#480](https://github.com/Gr33ndev/OpenAmpere/issues/480); nothing tested on a device.
