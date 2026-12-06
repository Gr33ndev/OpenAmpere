# Changelog

<!-- written by scripts/changelog.py from web/public/changelog.json, do not edit -->

All versions: https://github.com/Gr33ndev/OpenAmpere/releases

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

## 0.42.0 (2026-11-12)

### Neu

- Support more than one inverter per installation (#620)

### Behoben

- **mtec:** Skip the connection test and say in the setup that the module takes one connection (#629)
- **web:** Offer pulling the smartbox's network cable to free the wallbox (#625)

### Weitere Änderungen

- **devices:** Record port, framing, unit id and the single connection of an m-tec gen3 (#627)
- Confirm the old smartbox blocks the FoxESS charger on a second system (#623)
- **devices:** Record owner confirmations for saj, solarmax, go-e and m-tec (#618)
- **cars:** Use long refresh tokens in the bmw fake service (#614)
- **deps:** Update Python dependencies (#612)

## 0.41.0 (2026-11-07)

### Neu

- **android:** Drop the built-in updater, play protect blocks it (#611)

## 0.40.0 (2026-11-07)

### Neu

- **cars:** Read bmw and mini cars (#606)
- **report:** Show the average power of quarter hours without readings (#607)
- **notify:** Send notifications by e-mail (#599)
- **wallbox:** Read a go-e charger natively (#598)

### Weitere Änderungen

- **android:** Explain play protect warnings and the developer verification (#609)
- **deps-web:** Bump @vitejs/plugin-react from 6.1.2 to 6.2.1 in /web in the vite group (#603)
- **deps-web:** Bump @biomejs/biome from 2.6.3 to 2.6.4 in /web (#604)
- Mark writing the on-grid depth as confirmed on the saj 3p-x e2 (#602)
- **saj:** Confirm the house power balance on a 0x005e (#593)

## 0.39.0 (2026-11-06)

### Neu

- **api:** History for other apps (#592)

### Behoben

- **api:** Name backup_soc in the 400 message of put /battery (#591)
- **release:** Also read the "V2 Signer" line of apksigner (#583)
- **release:** Read the APK certificate from any apksigner signer line (#582)

### Weitere Änderungen

- Describe the interface for other apps, also on the website (#589)
- Run the backend tests on python 3.11 as well (#585)
- **site:** Compare the three ways to run openampere in one table (#587)

## 0.38.0 (2026-11-04)

### Neu

- **android:** The app installs its updates itself (#573)
- **android:** Build current cryptography and cffi for the app (#574)
- **android:** Signed APK in every release, with its licenses (#572)
- **android:** App project that runs the server on a tablet (#570)
- Prepare the server for the coming Android tablet app (#569)
- Never read or write another device at the inverter's address (#568)

### Behoben

- **saj:** Show the right house consumption while the battery runs (#577)
- **wallbox:** Say why real control does nothing in plug and charge (#566)
- **overview:** Show a starting charge at the wallbox, not in the house (#565)

### Weitere Änderungen

- Validate the Gradle wrapper with Gradle's own action (#580)
- The android tablet as the third way to install, with its guide (#578)
- Smoke test of the Android app in an emulator (#575)
- **deps:** Update Python dependencies (#562)
- Bump actions/setup-python from 7.0.0 to 7.1.0 (#561)
- Bump anthropics/claude-code-action from 1.0.252 to 1.0.264 (#560)
- Bump ossf/scorecard-action from 2.4.4 to 2.5.0 (#559)
- Bump docker/login-action from 4.6.0 to 4.7.0 (#558)
- Bump astral-sh/setup-uv from 10.3.0 to 10.3.3 (#557)
- **docker:** Bump node from `143494b` to `c6ad9e9` (#555)

## 0.37.0 (2026-11-01)

### Neu

- **enphase:** Remind the owner before the access token runs out (#545)
- **enphase:** Send the token only to the gateway it was set up with (#544)
- **enphase:** Show the enphase iq gateway with iq batteries (#537)
- **wallbox:** Warn when evcc stays connected next to a direct wallbox (#536)
- **senec:** Show the senec.home v3 and v2.1 (#533)
- **mtec:** Show the m-tec energy-butler gen3 (#534)
- **wallbox:** Show the weidmüller ac smart ("ampere.charge") (#532)
- **solarmax:** Show the solarmax max.storage ("ampere.storage") (#528)
- Show the device knowledge on the website and link it from the app (#518)

### Behoben

- **discovery:** Make the network search faster when devices do not answer (#552)
- Keep senec and enphase out of the modbus address search and device query (#550)
- **senec:** Do not follow redirects of the web interface (#551)
- **senec:** Free the connection after an error answer of the device (#541)
- **foxess:** Charge the battery, not the AC side, with the remote control (#513)

### Weitere Änderungen

- Put the enphase token's expiry at noon in the tests of its days (#554)
- **deps-web:** Bump @biomejs/biome from 2.5.15 to 2.6.3 (#546)
- **deps-web:** Bump @playwright/test from 1.63.0 to 1.64.1 in /web (#530)
- Take the confirmation status in devices.md from support.json (#543)
- **deps-web:** Bump vite from 8.3.4 to 8.3.5 in /web in the vite group (#529)
- Generate the device support tables from one data file (#527)
- Correct the m-tec sources and the e2 status (#525)
- **site:** Show which EKD devices OpenAmpere supports (#517)
- **devices:** Record the hardware EKD sold since 2018 (#515)
- **devices:** Record what happens when the previous smartbox is switched off (#511)
- **report:** Wait for the chart to redraw after a click on the legend (#508)
