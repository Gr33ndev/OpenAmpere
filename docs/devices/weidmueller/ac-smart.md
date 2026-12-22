# Weidmüller AC SMART ("AMPERE.Charge")

> Not official manufacturer information: compiled by the OpenAmpere contributors, can be incomplete or wrong. No
> affiliation with Weidmüller or EKD; not legal advice. See the [device knowledge README](../README.md).

**Applies to:** Weidmüller AC SMART ECO, VALUE and ADVANCED wallboxes · **Sold as:** "AMPERE.Charge" (EKD, the VALUE
with 11 kW, about 2023–2024) · **OpenAmpere:** wallbox module `weidmueller_ac_smart` (`src/openampere/wallbox/weidmueller.py`)
· **Support:** display only (live view and the read-only check of the setup); on request of the owner the stored current limit, the phases and a restart · **Confirmed on a real device:** the live view and the check of an EKD unit,
idle and charging on three phases ([#672](https://github.com/Gr33ndev/OpenAmpere/issues/672))

## Summary

- Modbus TCP is on at delivery: port 502, unit id 255, holding registers (FC03). It accepts **only one Modbus client
  at a time**: while evcc or the previous smartbox holds the connection, OpenAmpere gets none.
- Values of 4 bytes come with the **low word first**; the document does not say so, evcc found it on real devices and
  an EKD unit confirms it ([#672](https://github.com/Gr33ndev/OpenAmpere/issues/672)).
- OpenAmpere only shows the wallbox: state, power, current and voltage per phase, the energy of the charge, its limits.
  It never controls it; the only mode is "manual". On request of the owner it writes settings once: the stored
  current limit of the user (702), the phases (317, with 318 for three phases) and a restart (920) ([#671](https://github.com/Gr33ndev/OpenAmpere/issues/671)).
- Control would work as a satellite box (a load management current renewed within a timeout). When the controller
  goes away, the wallbox charges on with its fallback current, like the FoxESS charger
  ([foxess/ac-charger.md](../foxess/ac-charger.md)): control needs the same safety rules and a confirmation on a real
  device first ([#523](https://github.com/Gr33ndev/OpenAmpere/issues/523)).

## Registers

All holding registers (FC03), unit id 255. "4 bytes" = two registers, low word first.

| Register | Meaning | Type, scale, sign | R/W | Status | Source |
|---|---|---|---|---|---|
| 300 | Current offered to the car | U16, A | R | documented | Weidmüller document |
| 301 | Vehicle state, letter A–F in the low byte (A no car, B connected, C/D charging, E/F error) | ASCII | R | documented | Weidmüller document |
| 302 | State of the charge controller, 0–15 (3 waiting for authorisation, 11 charging, 12 paused, 14/15 error) | U16 | R | documented | Weidmüller document |
| 303, 304 | Relay on, PWM to the car on | U16 | R | documented; read, not used | Weidmüller document |
| 305–306 | Duration of the charge since the authorisation; also counts while the car is plugged in but not charging | 4 bytes, s | R | documented; counting while idle derived | Weidmüller document; [#672](https://github.com/Gr33ndev/OpenAmpere/issues/672) (a plausible value of several hours while idle) |
| 307–311 | Available / maintenance, cable current limit (INT, −1 = error), lock closed, charge released, cable or socket | U16 | R | documented; read, not used | Weidmüller document |
| 317 | Phases: 0 = one, 1 = three (stored) | U16 | R/W | documented, confirmed (1 on a unit set to three phases); which one a satellite follows is open | Weidmüller document; [#672](https://github.com/Gr33ndev/OpenAmpere/issues/672) |
| 318 | Phases set by the load management (not stored); cannot be set to 1 (three) while 317 is 0 (one) | U16 | R/W | documented; the dependency on 317 derived (an owner's test with a Modbus app); with 317 = 1 it can be set to 0 or 1 and the wallbox follows it (derived, one EKD unit, the owner's account); after a restart (920) it is back on three phases, as expected for a value that is not stored (derived, the owner's account) | Weidmüller document; [#671](https://github.com/Gr33ndev/OpenAmpere/issues/671) |
| 319 | Installed phases (enum, 0 = one phase) | U16 | R | documented, confirmed (1 on a three-phase unit) | Weidmüller document; [#672](https://github.com/Gr33ndev/OpenAmpere/issues/672) |
| 400–405 | Voltage L1–L3 (RMS) | 4 bytes each, mV | R | documented, confirmed (L1–L3, idle and charging) | Weidmüller document; [#672](https://github.com/Gr33ndev/OpenAmpere/issues/672) |
| 406–411 | Current L1–L3 (RMS) | 4 bytes each, mA | R | documented, confirmed (three phases charging) | Weidmüller document; [#672](https://github.com/Gr33ndev/OpenAmpere/issues/672) |
| 412–417 | Average current L1–L3 | 4 bytes each, mA | R | documented; read, not used | Weidmüller document |
| 418–419 | Active power, sum | 4 bytes, mW | R | documented, confirmed (matches voltage, current and the power factor in 424) | Weidmüller document; [#672](https://github.com/Gr33ndev/OpenAmpere/issues/672) |
| 420–429 | Reactive and apparent power, power factor, frequency, energy of the last charge in Ws | 4 bytes each | R | documented; read by the check, not used | Weidmüller document |
| 430–431 | Energy of the last (current) charge | 4 bytes, **mWh** (the document says Wh) | R | derived: one EKD unit read about 2 kWh as mWh after about 13 minutes at about 10.5 kW; as Wh it would be thousands of kWh | Weidmüller document; [#672](https://github.com/Gr33ndev/OpenAmpere/issues/672), [#715](https://github.com/Gr33ndev/OpenAmpere/issues/715) |
| 432 | Temperature of the sensor | INT, 0.01 °C (1972 = 19.7 °C in the web interface) | R | documented, confirmed (unit) | Weidmüller document; an owner's readings with a Modbus app and the web interface, by e-mail, summarised in [#703](https://github.com/Gr33ndev/OpenAmpere/issues/703) |
| 457–460 | Total energy | 8 bytes, Wh | R | documented; stays 0 on ECO and VALUE (derived) | Weidmüller document; evcc-io/evcc#35118 |
| 700 | Current limit of the wallbox | U16, A | R | documented | Weidmüller document |
| 701 | Current limit set at installation (stored) | U16, A | R/W | documented | Weidmüller document |
| 702 | Current limit of the user (stored) | U16, A | R/W | documented; on EKD units the Ampere.IQ app writes it (derived); an owner set it with a Modbus app and in the wallbox's web server, and the wallbox took it (confirmed, without a car plugged in); 0 pauses charging (derived: the Ampere.IQ app writes 0 in surplus charging without a surplus), and a running charge stops at once (derived: the owner's experience with the web server, a Modbus app and the Weidmüller app; not yet tested with OpenAmpere); the value stays after a restart (920) (derived, the owner's account); a value written by OpenAmpere was taken, and the web server and the Weidmüller app showed it (derived, the owner's account) | Weidmüller document; [#672](https://github.com/Gr33ndev/OpenAmpere/issues/672), [#671](https://github.com/Gr33ndev/OpenAmpere/issues/671) |
| 704 | Plug and charge (charging without authorisation) | U16 | R/W | documented | Weidmüller document |
| 705 | External charge release (not stored) | U16 | R/W | documented | Weidmüller document |
| 846–851 | Firmware version | ASCII, 12 bytes, the first character of each register in the low byte | R | documented, confirmed (byte order) | Weidmüller document; [#672](https://github.com/Gr33ndev/OpenAmpere/issues/672), [#703](https://github.com/Gr33ndev/OpenAmpere/issues/703) |
| 920 | Restart: writing 1 restarts the wallbox; it answers again after about 30 s | U16 | W | confirmed (one EKD unit: an owner restarted it, about 30 s until it answered again); not in the register document; which function code the owner's app used is open (OpenAmpere writes it with function code 6, a single register) | the owner's account in [#671](https://github.com/Gr33ndev/OpenAmpere/issues/671) |
| 7132–7133 | OCPP server port (stored) | 4 bytes | R/W | documented; not used | Weidmüller document |
| 7209 | OCPP on (stored, needs a restart) | U16 | R/W | documented; not used | Weidmüller document |
| 995 | Modbus over 0 = Ethernet, 1 = WLAN (stored, needs a restart) | U16 | R/W | documented | Weidmüller document |
| 11000 / 11001 | Satellite box / control box (stored) | U16 | R/W | documented | Weidmüller document |
| 11050–11051 | Timeout of the satellite box (not stored); 60000 while it is no satellite box, counts down to 0 once it is one | 4 bytes, ms | R/W | documented; the countdown derived (an owner's account) | Weidmüller document; application note; [#671](https://github.com/Gr33ndev/OpenAmpere/issues/671) |
| 11052 | Current from the load management, 0 or 6–32 (not stored) | U16, A | R/W | documented | Weidmüller document; application note |
| 11053 | Error of the control box that stops charging | U16 | R/W | documented | Weidmüller document |
| 11054 | **Fallback current**: the current it charges with when the control box is gone (not stored) | U16, A | R/W | documented | Weidmüller document |

"Weidmüller document" is "AC SMART ECO / VALUE / ADVANCED Modbus-Register", Dok.-Nr. 2933050000 Rev. 02 (2023-06),
public on Weidmüller's website. It warns not to write the stored (non-volatile) registers cyclically. It lists no
registers at 312–316, 433 and 703; OpenAmpere reads no block across them.

## Behaviour

| Fact | Status | Source |
|---|---|---|
| Modbus TCP is preconfigured at delivery (port 502, unit id 255) and allows only one Modbus client; Modbus over WLAN instead of LAN is a setting that needs a restart. | documented; derived (owners confirm the one-client limit) | operating manual "AC SMART ECO/VALUE/ADVANCED"; [photovoltaikforum.com thread 227016](https://www.photovoltaikforum.com/thread/227016-ampere-charge-weidm%C3%BCller-wallbox-energiekonzepte-deutschland-ampere-storage-pro/) (2024) |
| Text (firmware 846–851, addresses 5606–) comes with the first character of each register in the low byte. | confirmed | [#703](https://github.com/Gr33ndev/OpenAmpere/issues/703): an owner read 0x3931 at the start of an address beginning with "19"; the firmware of the EKD unit in [#672](https://github.com/Gr33ndev/OpenAmpere/issues/672) reads as a plain version this way, and with its characters swapped in pairs plus a stray character the other way |
| 32-bit values come with the low word first. | confirmed | evcc-io/evcc#15261, evcc-io/evcc#35118 and evcc-io/evcc#35123 (behaviour seen on devices; evcc's `charger/weidmüller.go` is not MIT, nothing taken from it); diagnostics report of an EKD unit in [#672](https://github.com/Gr33ndev/OpenAmpere/issues/672): the voltage of L1 reads as about 236 V, which only this word order gives |
| With a car plugged in but not charging, an EKD unit showed a voltage only on L1 and none on L2 and L3, so the live view counted one installed phase. Set to three phases, the same unit showed about 236 V on L1, L2 and L3 without a car, and the live view counted three. The owner confirmed it was set to one phase before. So it does not measure behind its contactor, and the voltages on L2 and L3 follow the phase setting: the live view, which counts the phases from the voltages, shows the set phases. | confirmed (one unit) | diagnostics reports and the owner's answer in [#672](https://github.com/Gr33ndev/OpenAmpere/issues/672) |
| The owner can switch the phases only in the wallbox's web server; neither the Ampere.IQ app nor the Weidmüller app offers it. The Ampere.IQ app does not switch phases either: on three phases a surplus charge needs at least about 4.1 kW (6 A per phase), so an owner sets the wallbox to one phase for surplus charging in summer. | derived (the owner's account) | [#671](https://github.com/Gr33ndev/OpenAmpere/issues/671) |
| On an EKD unit the Ampere.IQ app controls charging through the stored user limit 702 (0 in surplus charging without a surplus, 16 A in normal charging), not as a satellite box. In solar-based charging it keeps writing 702 and overwrites another value; chosen "non-optimised charging" (manual), it sets 702 to 16 A (the highest allowed current) whenever its start page is swiped from the storage to the wallbox, and otherwise leaves a change by another client alone (one owner: 13 A set in the evening still held the next morning, also after a restart by OpenAmpere; later the wallbox was back on 16 A once without a known cause). In the check report it was no satellite box: 11000 and 11001 were 0, 11052 and 11054 were 0, 11050 held 60000 ms. | derived (the owner's account), confirmed (register values) | check report and the owner's account in [#672](https://github.com/Gr33ndev/OpenAmpere/issues/672) and [#671](https://github.com/Gr33ndev/OpenAmpere/issues/671) |
| With the satellite box switched off, the wallbox sets 11050 to 60000 and keeps it. Switched on (11000 = 1), it counts 11050 down in steps to 0 within about 60 s; then it reports "Controlbox connection lost" and sets 11052 to 0, even with a higher fallback current in 11054. Writing 60000 to 11050 again within the 60 s starts the countdown anew and keeps 11052. | derived (one EKD unit, the owner's account) | [#671](https://github.com/Gr33ndev/OpenAmpere/issues/671) |
| Control as a satellite box: write 11052, then set 11050 again before it runs out (the application note's example: 60 s). | documented | application note "Einbindung der AC Smart in Lade-/Lastmanagement" (2023-05, attached in evcc-io/evcc#15261) |
| Without its control box a satellite charges at the minimum of 6 A (manual); evcc saw it fall back about 65 s after evcc stopped. It charges on, it does not stop. | documented (manual), derived (evcc) | operating manual; evcc-io/evcc#35123 |
| A factory reset sets 11000 back to 0 but keeps 702; with 11000 = 1 and 702 = 0 the wallbox does not charge at all. | derived | evcc-io/evcc#35118, evcc-io/evcc#35123 |
| The wallbox can itself read a meter or inverter over Modbus TCP (registers 495, 5606–5677). On one EKD unit 495 was 1 (Modbus TCP) and the inverter's address was entered in the web interface ("Ladesteuerung – Externe Messung"), so that wallbox reads the inverter itself; other EKD owners report the same. | documented (registers), confirmed (one EKD unit) | Weidmüller document; photovoltaikforum.com thread 227016; an owner's readings with a Modbus app and the web interface, by e-mail, summarised in [#703](https://github.com/Gr33ndev/OpenAmpere/issues/703) |
| A digital input can release charging or limit the current, for example for the control box of the grid operator (§ 14a EnWG). See [grid-operator-control.md](../topics/grid-operator-control.md). | derived | operating manual, read through a copy on another website, not Weidmüller's own; research in [#480](https://github.com/Gr33ndev/OpenAmpere/issues/480) |
| EKD's "AMPERE.Charge" is type CH-W-S-A11-P7.5-V (VALUE, 11 kW, 7.5 m cable); the type plate does not print "VALUE", the last letter gives the variant (E/V/A). | documented (type), derived (letters) | EKD datasheets "AMPERE.Charge" (2023-04, 2023-12) |
| Weidmüller's "AC SMART App" works over Bluetooth, WLAN or LAN without a cloud account, also without internet; it cannot reach the wallbox from outside the home network. | documented, confirmed (without internet, not from outside) | App Store listing; an owner's readings with a Modbus app and the web interface, by e-mail, summarised in [#703](https://github.com/Gr33ndev/OpenAmpere/issues/703) |
| No Home Assistant, ioBroker or openWB module for the AC SMART was found; one ioBroker owner uses the generic Modbus adapter. | derived | research in [#523](https://github.com/Gr33ndev/OpenAmpere/issues/523); evcc-io/evcc#15064 |
| At delivery the wallbox has the fixed address 192.168.0.8 with DHCP off; its local web interface has an admin role (electrician) and a user role, and load management and OCPP are set there. | documented | operating manual |
| The type plate shows the article number (2911240000 for EKD's type); an RFID field on the front means VALUE or ADVANCED, an energy display ADVANCED. | documented (variants), derived (article number) | operating manual; EKD datasheets |
| The article is said to be discontinued (orderable until about 2025-04), while the AC SMART line goes on. | open | search snippet of Weidmüller's datasheet page (page itself not reachable) |

## Decisions in OpenAmpere

| Decision | Why | Issue/PR |
|---|---|---|
| Display only: never controlled, only the mode "manual"; its power counts in the house load like any wallbox. | Control is not confirmed on a real device; when OpenAmpere stops, the wallbox would charge on with its fallback current. | [#523](https://github.com/Gr33ndev/OpenAmpere/issues/523) |
| On request the owner sets the stored current limit (702: 0 A to pause charging, or 6 A up to the lower of 700 and 701) and restarts the wallbox (920): each written once after a question in the app, with the master switch and the test mode, read back (702), in the control log. No restart while it charges, and with a car plugged in only while 702 is 0 (the owner's suggestion: what a restart does to a plugged-in car is unknown, so owners pause first). Never written by a control: the register document warns not to write stored registers cyclically. | The Weidmüller app offers no restart, and EKD owners asked for both; a one-time setting needs no watchdog. 0 A was added on the owner's suggestion, as the Ampere.IQ app uses it; the question says the wallbox then does not charge at all until a current is chosen again, also with OpenAmpere off. The phases follow in their own row. | [#671](https://github.com/Gr33ndev/OpenAmpere/issues/671) |
| On request the owner switches between one and three phases on a wallbox connected to three phases (319 = 1): one phase writes 317 = 0; three phases write 317 = 1 and then 318 = 1, as 318 may still hold one phase from another client and takes three phases only while 317 does. OpenAmpere reads the wallbox again right before the switch. While a car is plugged in, 702 is set to 0 first, the pause is read back, the currents are measured again about 10 s later (as measured in 406–410, also while the wallbox reports the pause; an unknown current counts as current) and the phases are written only when no phase draws more than 1 A, and 702 is set back to the owner's value about 15 s after the phase write (with 0 A set by the owner nothing is set back, but no other current is written in that time either; [#769](https://github.com/Gr33ndev/OpenAmpere/issues/769)), also when the phase write failed or OpenAmpere stops during the pause; a pause still open after a stop is finished after the start (meta `wallbox_phase_pause`), only while 702 still holds 0, within an hour, and not after the owner set a current through OpenAmpere; it waits for a poll that found the wallbox answering. It is not resumed before the pause and the wait after the switch have passed (about 25 s, counted from the phase write once it was sent), so a stop right after the switch does not shorten the wait ([#769](https://github.com/Gr33ndev/OpenAmpere/issues/769)). It decides only on a reading taken after the pause started, and it is written only with the master switch on and outside test mode (it switches charging on again; otherwise the pause stays until the owner sets a current, as the error message says). Each step is in the control log, with the master switch and the test mode, read back. The app shows one phase when either register holds one phase; when only 318 does (lost on a restart), it says so and offers to store one phase in 317. | The Weidmüller app offers no phase switch and the web server is hard to reach; owners switch to one phase for surplus charging in summer. A contactor switching under load could harm the car's charger, so the charge pauses first (the owner's suggestion); 0 A stops a charge at once (derived). Stored, so written once, not by a control. | [#671](https://github.com/Gr33ndev/OpenAmpere/issues/671) |
| Never write the installation limit 701, only read it as the upper bound for 702. | It is stored and set at installation to protect the cable; raising or lowering it to keep the Ampere.IQ app from writing 702 is not OpenAmpere's call. Continuous control goes through the load management (11052) instead, [#745](https://github.com/Gr33ndev/OpenAmpere/issues/745). | [#671](https://github.com/Gr33ndev/OpenAmpere/issues/671) |
| The energy of the charge (430–431) is read as mWh. | Read as Wh, as the register document says, a real charge came out as thousands of kWh and was dropped as implausible. | [#715](https://github.com/Gr33ndev/OpenAmpere/issues/715) |
| Text is read with the first character of each register in the low byte. | Two readings on real devices agree; before, the firmware showed with its characters swapped in pairs. | [#703](https://github.com/Gr33ndev/OpenAmpere/issues/703) |
| One short connection per read, closed right away. | The wallbox takes only one Modbus client; holding it would lock out the owner's app and other tools. | [#523](https://github.com/Gr33ndev/OpenAmpere/issues/523); `wallbox/modbus.py` |
| A voltage above 400 V, a current above 80 A, a power above 30 kW, a charge above 200 kWh or longer than a week are not shown; with such a power the state is unknown. | That is what the other word order would give: better no value than a wrong one. | [#523](https://github.com/Gr33ndev/OpenAmpere/issues/523) |
| The check keeps the total energy (457–460) out of the report, only whether it is plausible. | An exact counter identifies the owner. | [#523](https://github.com/Gr33ndev/OpenAmpere/issues/523) |

## Open questions

- Which firmware EKD units run (one report so far).
- Whether other firmware versions also give the energy of the charge (430–431) in mWh (one report so far, [#715](https://github.com/Gr33ndev/OpenAmpere/issues/715)).
- What 11054 holds after power-up (0 on one EKD unit that is no satellite box, [#672](https://github.com/Gr33ndev/OpenAmpere/issues/672)); when 11050 runs out, whether the wallbox then charges with 11054 at all (one owner saw 11052 set to 0 and no fallback current, [#671](https://github.com/Gr33ndev/OpenAmpere/issues/671)).
- Which phase register a satellite follows, 317 or 318.
- Whether a stored one phase (317 = 0) stops the wallbox's own phase switching in solar charging, or whether that
  switching only works with 317 = 1 ([#671](https://github.com/Gr33ndev/OpenAmpere/issues/671)).
- Whether the 10 s pause before a phase switch is long enough for every car, and whether the wallbox itself waits before
  it switches its contactors ([#671](https://github.com/Gr33ndev/OpenAmpere/issues/671)).
- How long the wallbox takes to switch: after OpenAmpere's write at 0 A its own web page showed the new phases about 5 s
  later without a car and about 3 s later with one plugged in (one owner). Whether the contactors switch that late or
  the page only refreshes late is not known, and nobody has reported a switch during a charge yet
  ([#671](https://github.com/Gr33ndev/OpenAmpere/issues/671), [#769](https://github.com/Gr33ndev/OpenAmpere/issues/769)).
- What else sets 702 back to the highest current: one owner found 16 A again without a known cause
  ([#671](https://github.com/Gr33ndev/OpenAmpere/issues/671)).
- Whether the wallbox takes the restart (920) with function code 6 as well as 16.
- Whether 0 written to 702 by OpenAmpere during a charge stops it at once, as the owner knows it from other clients.
- Whether something else (the previous smartbox, evcc) still holds its Modbus connection on EKD systems.
- Whether 310 (charge released) or 705 (external charge release) show the state of the digital input for the grid
  operator's control box.
- Whether the wallbox's own connection to the inverter (seen on one EKD unit, [#703](https://github.com/Gr33ndev/OpenAmpere/issues/703)) takes one of the inverter's
  Modbus connections, and how often it reads.

## Sources

- Weidmüller, "AC SMART ECO / VALUE / ADVANCED Modbus-Register", 2933050000 Rev. 02, 2023-06 (public); operating
  manual "AC SMART ECO/VALUE/ADVANCED"; application note "Einbindung der AC Smart in Lade-/Lastmanagement" (2023-05).
  Facts only, in own words.
- evcc-io/evcc#15261, evcc-io/evcc#35118 and evcc-io/evcc#35123: behaviour seen on devices (the module `charger/weidmüller.go` is
  "all rights reserved": nothing taken from it).
- EKD datasheets "AMPERE.Charge" (2023-04 and 2023-12).
- Research comment in [#523](https://github.com/Gr33ndev/OpenAmpere/issues/523).
- Diagnostics reports of an EKD unit in [#672](https://github.com/Gr33ndev/OpenAmpere/issues/672): idle with a car
  plugged in, set to one and to three phases, charging on three phases, and a check report while charging.
- An owner's readings of an EKD unit with a Modbus app and the wallbox's web interface, by e-mail, summarised in
  [#703](https://github.com/Gr33ndev/OpenAmpere/issues/703).
