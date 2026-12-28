# Changelog

<!-- written by scripts/changelog.py from web/public/changelog.json, do not edit -->

All versions: https://github.com/Gr33ndev/OpenAmpere/releases

## 0.49.0 (2026-12-28)

### Neu

- **report:** Show the co2 saved as trees and kilometres (#799)
- **consumers:** Show the second temperature sensor of an ac elwa 2 (#802)
- **diagnostics:** Keep what was seen when the battery did not charge (#803)
- **web:** Show an optional picture of the owner's house (#798)
- **report:** Show the whole running time in the analysis (#797)
- **devices:** Read the first-generation shelly 3em and em (#780)

### Behoben

- **rct:** Recognise a missing battery by its state of health (#804)
- **rct:** Show no battery for an inverter without one (#796)
- **cars:** Show the right way through the eu data act portal (#779)

### Weitere Änderungen

- Wait for results and connect from a port nobody shares (#806)
- **deps-web:** Update playwright, fast-check and typescript (#790)
- **deps:** Update habluetooth requirement from <10 to <11 (#784)
- **deps-web:** Bump the vite group in /web with 2 updates (#782)
- **deps-web:** Bump @biomejs/biome from 2.6.11 to 2.6.12 in /web (#787)
- **governance:** Say who takes over when the maintainer is gone (#777)

## 0.48.1 (2026-12-22)

### Behoben

- **cars:** Log in to the moved eu data act portal of the vw group (#771)
- **wallbox:** Wait after switching the phases before charging goes on (#770)

### Weitere Änderungen

- **cars:** Describe the steps in the eu data act portal in detail (#773)
- **readme:** Show the star history (#775)
- **deps:** Update Python dependencies (#764)
- **devices:** Record an saj 0x005e with the iq box behind a modbus proxy (#767)
- **deps-web:** Bump @types/react from 19.3.3 to 19.3.4 in /web (#759)
- **deps:** Update Python dependencies (#756)
- **deps-web:** Bump @biomejs/biome from 2.6.10 to 2.6.11 in /web (#758)
- **deps-web:** Bump vite from 8.4.2 to 8.4.4 in /web in the vite group (#757)
- **deps-web:** Bump @playwright/test from 1.65.2 to 1.66.0 in /web (#760)
- **devices:** Confirm the shelly pro 3em on a real system (#762)

## 0.48.0 (2026-12-14)

### Neu

- **devices:** Read a heat pump's power from a Shelly energy meter (#752)
- **wallbox:** Switch the AC Smart between one and three phases (#748)
- **gridmeter:** Read the meter through an IOmeter in the home network (#747)
- **charging:** Option to charge in every quarter hour up to the maximum price (#750)

### Behoben

- **wallbox:** Say that the Ampere.IQ app sets the AC Smart to its highest current again (#746)

### Weitere Änderungen

- **android:** Retry downloads longer and cache them in ci (#754)
- **deps-web:** Bump @fontsource-variable/dm-sans from 5.3.0 to 5.3.1 in /web (#744)
- **deps-web:** Bump @biomejs/biome from 2.6.9 to 2.6.10 in /web (#743)
- **deps-web:** Bump vite from 8.4.1 to 8.4.2 in /web in the vite group (#742)

## 0.47.0 (2026-12-08)

### Neu

- **charging:** Set the charging window and ready-by time in quarter hours (#736)
- **foxess:** Read the rated power of the ampere.storagepro models from their name (#734)

### Behoben

- **diagnostics:** Count a daily counter reset only between close readings that stay low (#735)

### Weitere Änderungen

- **tuya:** Give the search test two different udp ports (#738)
- **wallbox:** Note that a weidmüller pause stops a running charge (#730)

## 0.46.0 (2026-12-08)

### Neu

- **wallbox:** Pause a weidmüller wallbox with 0 A, and restart it with a car plugged in only during a pause (#729)

### Weitere Änderungen

- **deps:** Update Python dependencies (#728)

## 0.45.0 (2026-12-07)

### Neu

- **charging:** Keep the battery from discharging while electricity is cheap (#726)
- **charging:** Hold the battery until the end of the charging window (#719)
- **wallbox:** Set the current limit of a weidmüller wallbox and restart it (#717)

### Behoben

- **charging:** No pause of a quarter hour when the connection was renewed right before a command (#724)

### Weitere Änderungen

- Point to the device page for which devices hold the battery (#722)
- Remove the label waiting for reply when someone else answers (#721)
- Give the temperature chart fixed values so it shows at any hour (#718)

## 0.44.2 (2026-12-06)

### Behoben

- **wallbox:** Show the energy of a weidmüller charge (#716)
- **connection:** Switch the remote control off with the next reading in per-poll mode (#713)
- **saj:** Stop checking a released charge slot after every new connection (#712)

### Weitere Änderungen

- **weidmueller:** Record three voltages on an idle unit set to three phases (#714)
- Wait for the lost connection's port before connecting again (#710)

## 0.44.1 (2026-12-05)

### Behoben

- **wallbox:** Show the firmware version of the Weidmüller AC SMART correctly (#707)
- **web:** Name the temperatures after what they measure (#708)
- **tariffs:** Fetch exchange prices per quarter hour (#706)
- **charging:** Charge again only 5 % below a reached target (#705)

### Weitere Änderungen

- Do not mistake the simulator's port for the export limit in the report (#709)
- **deps-web:** Bump the vite group across 1 directory with 2 updates (#699)
- **deps-web:** Bump @types/react from 19.3.1 to 19.3.3 in /web (#693)
- Bump anthropics/claude-code-action from 1.0.264 to 1.0.292 (#694)
- **deps-web:** Bump @playwright/test from 1.65.1 to 1.65.2 in /web (#695)
- Bump ossf/scorecard-action from 2.5.0 to 2.6.0 (#696)
- Bump astral-sh/setup-uv from 10.4.0 to 10.4.1 (#697)
- Bump docker/login-action from 4.7.0 to 4.8.0 (#698)
- Make the reclaim test and the android wheel downloads robust (#691)
- Bump github/codeql-action to 4.39.5 in every step and group its updates (#690)

## 0.44.0 (2026-12-05)

### Neu

- **connection:** Free a blocked connection slot by reconnecting from the same port (#670)
- **prices:** Show tomorrow's exchange prices and whether they could be fetched (#658)
- **foxess:** Count a second pv inverter on meter 2 (#657)
- **site:** Show rct power devices on the devices page (#651)
- **rct:** Show rct power storage dc, storage ac and power inverter (#650)
- **inverter:** Connect again at once from the app and wait at most a minute (#641)

### Behoben

- **install:** Tell a failed download of a helper apart from a failed save (#684)
- **charging:** Give a battery at its reserve longer to start charging (#667)
- **site:** Show the notes of the devices page as wide as the tables (#656)
- **site:** Show the rct table as wide as the ekd table (#653)
- **solarmax:** Skip the connection test of the diagnostics (#639)

### Weitere Änderungen

- Send owners with a control box to the follow-up issue (#689)
- **iq-box:** Record that the reserve jumps back despite a complete block (#687)
- Collect what control by the grid operator means for owners (#686)
- **weidmueller:** Confirm the word order and the idle view on an ekd unit (#685)
- **deps:** Update Python dependencies (#677)
- Bump astral-sh/setup-uv from 10.3.3 to 10.4.0 (#679)
- Bump home-assistant/actions/hassfest from 06749dd8c0b54f350bc69c8752456cee498808a3 to 9e9565e68f5a70d874202871f4c4064d23814235 (#680)
- Bump actions/download-artifact from 8.0.1 to 8.0.2 (#678)
- **deps-web:** Bump @biomejs/biome from 2.6.8 to 2.6.9 in /web (#673)
- **deps-web:** Bump @types/react from 19.3.0 to 19.3.1 in /web (#674)
- **deps-web:** Bump fast-check from 4.10.2 to 4.11.0 in /web (#675)
- Wait for the collector with one helper and fail clearly (#669)
- **devices:** Record owner reports on the my-PV AC ELWA 2 and the FoxESS charger (#665)
- **deps-web:** Bump @playwright/test from 1.65.0 to 1.65.1 in /web (#662)
- **deps:** Update Python dependencies (#663)
- **deps-web:** Bump @biomejs/biome from 2.6.6 to 2.6.8 in /web (#661)
- **devices:** Record owner confirmations for M-TEC, Solarmax, go-e and the FoxESS charger (#648)
- **deps:** Update Python dependencies (#645)
- Seed the energy model in the enphase and senec tests (#643)
- **deps-web:** Bump @playwright/test from 1.64.1 to 1.65.0 in /web (#634)

## 0.43.0 (2026-11-14)

### Neu

- **diagnostics:** Show whether a foxess h3 has a meter 2 for external pv (#637)

### Behoben

- **solarmax:** Show day values and energy history without "Connectivity+" (#638)

### Weitere Änderungen

- **deps-web:** Bump @biomejs/biome from 2.6.4 to 2.6.6 in /web (#633)
- **deps-web:** Bump the vite group in /web with 2 updates (#632)
- Require 70 % test coverage of new backend lines (#631)
