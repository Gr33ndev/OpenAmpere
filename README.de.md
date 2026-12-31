# OpenAmpere

**English:** [README.md](README.md)

[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/Gr33ndev/OpenAmpere/badge)](https://scorecard.dev/viewer/?uri=github.com/Gr33ndev/OpenAmpere) [![OpenSSF Best Practices](https://www.bestpractices.dev/projects/15361/badge)](https://www.bestpractices.dev/projects/15361)

[Website & Demo](https://gr33ndev.github.io/OpenAmpere/) · [Häufige Fragen](https://gr33ndev.github.io/OpenAmpere/faq.html) · [Quellcode](https://github.com/Gr33ndev/OpenAmpere) · [Fragen](https://github.com/Gr33ndev/OpenAmpere/discussions) · [Roadmap](https://github.com/users/Gr33ndev/projects/1) · [Fehler melden](https://github.com/Gr33ndev/OpenAmpere/issues) · [Lizenz](LICENSE) · [Drittanbieter-Lizenzen](THIRD_PARTY_LICENSES.md) · [Sicherheit](SECURITY.md) · [Mitmachen](CONTRIBUTING.md) · [Verhaltenskodex](CODE_OF_CONDUCT.md)

**Lokale App für Solaranlagen mit Batteriespeicher, ganz ohne Cloud.**

OpenAmpere spricht direkt im Heimnetz mit dem Wechselrichter, speichert alle Daten lokal und zeigt sie im Browser an. Auf dem Smartphone lässt sich die Seite zum Home-Bildschirm hinzufügen und verhält sich dann wie eine App. Kein Konto, keine Cloud, keine Abhängigkeit von einem Hersteller-Server.

<p align="center">
  <img src="docs/screenshots/overview.png" width="190" alt="Übersicht mit Energiefluss von Solar, Speicher, Netz, Wallbox und Heizstab">
  <img src="docs/screenshots/devices.png" width="190" alt="Geräte: Speicher und Wallbox bedienen">
  <img src="docs/screenshots/report.png" width="190" alt="Auswertung mit Tageswerten und Leistungskurve">
  <img src="docs/screenshots/overview-dark.png" width="190" alt="Übersicht im dunklen Design">
</p>
<p align="center"><sub>Aus der <a href="https://gr33ndev.github.io/OpenAmpere/demo/">Demo</a> mit erfundenen Werten. Neu erzeugen mit <code>scripts/screenshots.sh</code>.</sub></p>

> Unabhängiges Community-Projekt. Hintergrund und rechtliche Hinweise stehen [am Ende dieser Seite](#hintergrund--rechtliche-hinweise).

## Unterstützte Geräte

<!-- generated:devices from docs/devices/support.json by scripts/device-support.mjs; edit it there -->

| Gerät | Was OpenAmpere kann | An echter Anlage bestätigt? |
|---|---|---|
| [FoxESS H3, neuere Firmware](docs/devices/foxess/h3.md) | Anzeige und Steuerung. Steuerung ist ab Werk aus. Neue oder alte Registerkarte wird automatisch erkannt. | ✅ Anzeige und Steuerung bestätigt |
| [FoxESS H3, ältere Firmware / H3 Smart / H3 Pro](docs/devices/foxess/h3.md) | Anzeige und Steuerung, bei älterer Firmware ohne Einspeisebegrenzung | Noch nicht bestätigt |
| [SAJ H2 / HS2](docs/devices/saj/h2-family.md) | Anzeige und Steuerung. Laden aus dem Netz über ein kurzes Ladezeitfenster im Wechselrichter, weil SAJ keine Fernsteuerung hat, die von selbst endet. | ✅ Anzeige bestätigt und im Alltag im Einsatz an einem „3P-X E2“ (ältere „Ampere.StoragePro“); von der Steuerung bisher die Notstrom-Reserve (wird übernommen und eingehalten) und das Laden aus dem Netz bestätigt; H2, HS2 und AS2 noch nicht bestätigt |
| [Solarmax MAX.STORAGE („AMPERE.Storage“)](docs/devices/solarmax/max-storage.md) | Nur Anzeige: PV, Speicher, Haus, Netz und Ladestand. Ohne „Connectivity+“ rechnet OpenAmpere den Energieverlauf aus den Leistungen. OpenAmpere ändert dort nichts. | Anzeige bestätigt (Erkennung, Live-Werte, Netzrichtung); Richtung der Batterie aus einem Bericht abgeleitet |
| [M-TEC Energy-Butler GEN3](docs/devices/mtec/energy-butler.md) | Nur Anzeige: PV, Speicher, Haus, Netz, Ladestand und Energieverlauf. Über das WLAN-/LAN-Modul, Port 502 (bei älterer Firmware 5743). | Erkennung, Anzeige und Vorzeichen bestätigt (in der Home-Assistant-App) |
| [Senec.Home V3 / V2.1](docs/devices/senec/home-v3.md) | Nur Anzeige über die Weboberfläche im Heimnetz (kein Modbus): PV, Speicher, Haus, Netz und Ladestand. Beim Einrichten unter „Erweitert“ als Gerätetyp wählen. Einen Energieverlauf gibt es nicht, weil der Speicher keine Zähler mehr meldet. | Noch nicht bestätigt |
| [Enphase IQ Gateway mit IQ Battery](docs/devices/enphase/iq-gateway.md) | Nur Anzeige über die lokale Schnittstelle des Gateways (kein Modbus): PV, Speicher und Ladestand, Netz und Haus mit Verbrauchswandlern. Braucht einmal im Jahr ein Zugangs-Token aus dem Enphase-Konto; beim Einrichten unter „Erweitert“ eintragen. | Noch nicht bestätigt |
| [RCT Power Storage DC / AC, Power Inverter](docs/devices/rct/power-storage.md) | Nur Anzeige über das Protokoll der RCT-App im Heimnetz (Port 8899, kein Modbus): PV, Speicher, Haus, Netz, Ladestand und Energiezähler. Beim Einrichten unter „Erweitert“ als Gerätetyp wählen. Für Besitzer, deren Hersteller RCT Power insolvent ist. | Noch nicht bestätigt |
| [Heizstab, Wärmepumpe (SG-Ready)](docs/devices/topics/consumers.md) | Schalten bei Solarüberschuss über Shelly-Relais oder Web-Adressen. | Noch nicht bestätigt |
| [Wärmepumpe oder anderes Gerät mit Shelly-Energiezähler](docs/devices/shelly/energy-meter.md) | Leistung eines Geräts über einen Shelly Pro 3EM, Pro EM, 3EM-63 Gen3, EM Gen3 oder einen Shelly 3EM oder EM der 1. Generation in seiner Zuleitung, nur lesen. | ✅ Anzeige an einem Pro 3EM (dreiphasig) und an zwei 3EM der 1. Generation bestätigt; andere Modelle noch nicht bestätigt |
| [Heizstab my-PV AC ELWA-E, AC ELWA 2, AC THOR](docs/devices/mypv/elwa.md) | Stufenlos nach Solarüberschuss, optional mit günstigem Netzstrom. | ✅ Anzeige sowie Ein- und Ausschalten an einem AC ELWA 2 bestätigt; Steuerung nach Solarüberschuss noch nicht bestätigt |
| [FoxESS AC EV Charger („Ampere.ChargePro“)](docs/devices/foxess/ac-charger.md) | Anzeige direkt über Modbus TCP. Laden steuert OpenAmpere als Test und erst richtig, wenn du es für die Wallbox in der App einschaltest. | ✅ Anzeige an zwei Wallboxen von EKD-Anlagen bestätigt, an einer auch beim Laden; Umstellen der Betriebsart bestätigt; Steuerung des Ladens noch nicht bestätigt |
| [Weidmüller AC SMART („AMPERE.Charge“)](docs/devices/weidmueller/ac-smart.md) | Nur Anzeige über Modbus TCP: Zustand, Ladeleistung, Strom und Spannung je Phase, Energie des Ladevorgangs. Steuern kann sie weiter evcc (mit Sponsortoken). | ✅ Anzeige an einer „AMPERE.Charge“ im Stillstand und beim dreiphasigen Laden bestätigt |
| [go-e Charger](docs/devices/goe/charger.md) | Nur Anzeige über die lokale HTTP API (in der go-e App einschalten): Zustand, Ladeleistung, Strom und Spannung je Phase, Energie des Ladevorgangs. Steuern kann sie weiter evcc. | Bestätigt: wird gefunden und beim Laden angezeigt |
| [Mobile dé-Wallbox (Tuya-WLAN)](docs/devices/tuya/de-portable.md) | Anzeige und Steuerung (Solarüberschuss, schnell, aus) über das lokale Tuya-Protokoll; braucht einmal den Local Key des Geräts. | ✅ Anzeige bestätigt; Steuerung noch nicht bestätigt |
| [Wallbox über evcc](docs/devices/topics/wallboxes.md) | Über [evcc](https://evcc.io): Anzeige und Bedienung in OpenAmpere, siehe [docs/evcc.de.md](docs/evcc.de.md). Für viele Wallboxen verlangt evcc ein kostenpflichtiges Sponsortoken ([Liste](https://docs.evcc.io/de/chargers)). | Noch nicht bestätigt |
| [Autos des Volkswagen-Konzerns (Volkswagen, Audi, Škoda, SEAT, CUPRA)](docs/devices/cars/vw-eu-data-act.md) | Nur Anzeige über das EU-Data-Act-Portal des Konzerns mit dem Konto der Marke (Cloud, freiwillig): Ladestand, Reichweite und Kilometerstand, mindestens 15 Minuten alt. | Noch nicht bestätigt |
| [Autos von BMW und MINI](docs/devices/cars/bmw-cardata.md) | Nur Anzeige über BMW CarData mit dem Konto der Marke (Cloud, freiwillig, Anmeldung im Browser bestätigt): Ladestand, Reichweite und Kilometerstand, etwa alle 40 Minuten. | Noch nicht bestätigt |
| Home Assistant | Eigene Integration: Daten live und Steuerung. Kommt mit der Home-Assistant-App, sonst über HACS, siehe [Installation](#installation). | – |

<!-- /generated:devices -->

**Noch nicht bestätigt** heißt: Die Unterstützung beruht auf Unterlagen der Hersteller oder der Community und ist mit Tests und dem Simulator geprüft, aber noch niemand hat sie von einer echten Anlage gemeldet. Gut möglich, dass alles klappt. Hast du so ein Gerät, hilf mit einem **Gerätebericht**: Starte in der App unter **Mehr → Diagnose** die Diagnose (sie liest nur und ändert nichts), tippe auf **Bericht kopieren** und füge den Bericht in das [Formular für Geräteberichte](https://github.com/Gr33ndev/OpenAmpere/issues/new?template=device_report.yml) ein. Entferne vorher IP-Adressen, Passwörter und API-Schlüssel. Jeder Bericht hilft, eine Zeile auf „bestätigt“ zu bringen.

**Der Gerätetyp wird automatisch erkannt.** Die Einrichtung probiert nacheinander alle bekannten Geräte, und zwar nur lesend: FoxESS auf Geräteadresse 247, SAJ auf 1 und 2, Solarmax auf 1, M-TEC auf 252, 255 und 247. Ein Senec, ein Enphase-Gateway oder ein RCT-Power-Wechselrichter hat kein Modbus TCP: Ihn wählst du unter den erweiterten Einstellungen als Gerätetyp (Enphase braucht dazu ein Zugangs-Token aus deinem Enphase-Konto, einen RCT-Wechselrichter liest OpenAmpere über den Port 8899 der RCT-App). Geräteadresse und Hersteller muss man also nicht kennen. Die Verbindung läuft über Modbus TCP, Standard ist Port 502. Neue Treiber sind willkommen, siehe `src/openampere/drivers/registry.py`.

Vollständige Liste: [docs/devices.de.md](docs/devices.de.md), mit dem, was je Modell angezeigt und gesteuert wird und was genau schon an echten Anlagen bestätigt ist.

## Funktionen

- **Menü:** Übersicht, Geräte (Speicher, Wallbox, Heizstab bedienen und die Reihenfolge für Sonnenstrom festlegen), Auswertung und Mehr (Einrichtung und Einstellungen). Ein Schalter „Nur ansehen / Testen / Aktiv“ legt fest, ob OpenAmpere etwas ändern darf.
- **Übersicht:**
  - Energiefluss live für PV, Haus, Netz und Speicher mit Ladestand, dazu Wallbox und Heizstab
  - Tageswerte
  - Autarkie
  - **Solar nach Modulfeldern:** Leistung, Spannung und Strom je PV-Eingang (MPPT), etwa für Süddach, Westdach oder Garage
  - **Temperaturen:** Wechselrichter, Speicher, Batteriezellen
- **Auswertung:**
  - Leistungskurve über den Tag mit Ladestand, Werte beim Antippen
  - Energie pro Tag (15 oder 60 Minuten), Woche, Monat und Jahr, dazu die gesamte Laufzeit
  - CO₂-Ersparnis, auch in Bäumen und Autokilometern (grobe Schätzung)
  - Ertrag je Modulfeld
  - Temperaturverlauf
  - Verbrauch je Gerät (Wallbox, Heizstab) und Ladevorgänge
  - Autarkie, Eigenverbrauch, Verbrauch aufgeteilt nach Haushalt und Geräten, geschätzte Ersparnis
- **Stromtarife:** Festpreis oder dynamischer Tarif (Börsenpreis plus Aufschlag, Deutschland und Österreich) mit Grundpreis, mehrere Tarife mit Startdatum; daraus Ersparnis und Stromkosten unterm Strich.
- **Abschläge im Blick:** Monatliche Abschläge für Strombezug und Einspeisung eintragen (Mehr → Abschläge). Die Auswertung zeigt den Stand heute: bisherige Kosten und Vergütung gegen die Abschläge bis heute, der laufende Monat anteilig.
- **Zählerwerte vom Netzbetreiber:** Mit Smart Meter holt OpenAmpere die Tageswerte aus dem Kundenportal des Netzbetreibers (Mehr → Verbindung → Zählerwerte) und rechnet die Abschläge damit. Bisher für Netze BW, weitere Netzbetreiber können als eigenes Modul dazukommen. Unabhängig vom Netzbetreiber liest ein IOmeter im Heimnetz den Zähler selbst aus.
- **Export:** Energiewerte als CSV-Datei für Excel und Co.
- **Speicher & Notstrom:** Notstrom-Reserve, Ladegrenzen, Betriebsmodus
- **Mehrere Wechselrichter:** bis zu fünf weitere Wechselrichter oder Speicher in einer Anlage, auch von verschiedenen Herstellern, jeder mit eigenem Namen. Die Übersicht zeigt die Summe und jeden einzeln, Speicher-Einstellungen gehen pro Wechselrichter. Siehe [Mehrere Wechselrichter](#mehrere-wechselrichter).
- **Einspeisebegrenzung:** maximale Einspeiseleistung anzeigen und ändern. Man gibt die installierte Modulleistung (kWp) und die geltende Regel an: 60 % nach dem Solarspitzengesetz (bis ein intelligentes Messsystem mit Steuerbox eingebaut ist), die frühere 70-%-Regel, ein fester Wert aus der Netzanschlusszusage (z. B. Nulleinspeisung) oder keine Begrenzung. Die Prozente beziehen sich auf die Modulleistung, nicht auf den Wechselrichter; mehr als die Regel erlaubt, lässt die App nicht zu. **Bei einem festen Wert vom Netzbetreiber ist jede Erhöhung nur mit dessen schriftlicher Zustimmung zulässig**; die App verlangt dafür eine Bestätigung und protokolliert Datum und Zeichen. „Keine Begrenzung“ setzt eine ausdrückliche Erklärung voraus, die ebenfalls protokolliert wird.
- **Verlauf aus der EKD-Cloud übernehmen:** Für bisherige Nutzer der App „Ampere.IQ“. Unter **Mehr → Daten & Sicherung** den API-Schlüssel aus der Ampere.IQ-App eintragen und den Import starten. Der Import nutzt nur die öffentliche Kunden-API mit dem eigenen Schlüssel; OpenAmpere hat nichts mit EKD zu tun, siehe [rechtliche Hinweise](#hintergrund--rechtliche-hinweise).
  - Er läuft im Hintergrund mit höchstens einer Anfrage pro Minute.
  - Nach einem Neustart macht er dort weiter, wo er aufgehört hat.
  - Alternativ lässt sich ein ZIP aus dem [Export-Werkzeug](tools/cloud-export/) einlesen.
- **Cloud-kompatible Schnittstelle:** `/api/v1/customer/installation` und `/api/v1/installation/{id}/now/all/power` antworten wie die bisherige Cloud-Kunden-API. Vorhandene Werkzeuge stellt man nur auf die neue Adresse um.
- **Laden aus dem Netz (experimentell):** zum günstigsten Börsenpreis oder in einem festen Zeitfenster, bis zu einem Ladeziel. Bei einem FoxESS kann es den Speicher außerdem bis zum Ende des Fensters oder solange der Strom günstig ist vom Entladen ins Haus abhalten. Läuft nur über die Fernsteuerung des Wechselrichters mit Zeitbegrenzung, im Testmodus nur protokolliert; vorher sind rechtliche Hinweise zu bestätigen (EEG-Speicher, § 14a EnWG).
- **Überschuss nutzen:** Ein my-PV-Heizstab (AC ELWA-E, AC ELWA 2, AC THOR) folgt dem Solarüberschuss stufenlos, mit Mindestüberschuss, Höchstleistung, Speicher-Vorrang und optional günstigem Netzstrom. Wärmepumpe (SG-Ready) oder andere Geräte schaltet OpenAmpere über Shelly-Relais oder Web-Adressen, nach Priorität, mit Mindestlauf- und Mindestpausenzeit.
- **Speicher-Gesundheit** (Mehr → Meine Anlage): Vollzyklen, Wirkungsgrad seit Inbetriebnahme, Temperatur der wärmsten und kühlsten Zelle und ihr Unterschied, mit Warnung bei auffälligen Werten.
- **Firmware-Änderungen:** OpenAmpere merkt sich die Firmware des Wechselrichters und zeigt, wann sie sich geändert hat. Ein Update kann Register ändern, danach am besten einmal die Diagnose ausführen.
- **Benachrichtigungen** über ntfy oder per E-Mail über dein eigenes Postfach (SMTP): Wechselrichter nicht erreichbar, Störung, überschriebene Einstellung, Speicher voll, günstigster Strom morgen, Speicher prüfen, neue Firmware, Beginn und Ende des Ladens an der Wallbox, ein Zugangs-Token von Enphase, das in 14 Tagen abläuft.
- **Diagnose (nur lesen):** prüft Registerkarte, Funktionscodes, optionale Blöcke, Skalierung, Einspeisebegrenzung, Verbindungsabbrüche und Tageszähler des eigenen Geräts und erstellt einen Bericht zum Teilen. **Vor der ersten Änderung am Wechselrichter einmal ausführen.** Unter **Gerät auslesen** liest sie außerdem Register eines beliebigen Modbus-Geräts im Heimnetz, zum Beispiel einer Wallbox, die OpenAmpere noch nicht kennt, damit sie unterstützt werden kann.
- **Wallbox mit evcc:** Die meisten Wallboxen steuert das eigenständige Open-Source-Projekt [evcc](https://evcc.io). OpenAmpere liefert evcc die Messwerte von Netz, Solar und Speicher, sodass evcc keine eigene Verbindung zum Wechselrichter braucht, und zeigt die Ladepunkte in der App: Lademodus, Ladeziel, Mindestladung, Ladeplan, Uhrzeit bis zum Ziel und Ladevorgänge. Ist das Auto selbst in evcc eingerichtet, kommen Ladestand und Reichweite dazu, und die Auswertung zeigt gefahrene Kilometer, Kilometer mit Sonnenstrom, Verbrauch pro 100 km und Kosten pro 100 km im Vergleich zu Netzstrom. Ob Wallbox oder Heizstab zuerst Überschuss bekommt, ist einstellbar. Für viele Wallboxen verlangt evcc ein Sponsortoken, das Geld kostet; welche ohne auskommen, zeigt die [Wallbox-Liste von evcc](https://docs.evcc.io/de/chargers) ([Details](docs/evcc.de.md#kosten-das-sponsortoken-von-evcc)). Einrichtung: [docs/evcc.de.md](docs/evcc.de.md). Danke an die evcc-Community!
- **Wallbox ohne evcc:** Die mobile 11-kW-Wallbox von „dé“ (Tuya-WLAN) liest und steuert OpenAmpere selbst, ohne evcc und ohne Cloud: Lademodus (von Hand, Aus, Solar, Min + Solar, Sofort), Strom je Phase, mehrere Wallboxen. Sie ist oft ausgesteckt; OpenAmpere zeigt sie dann als nicht erreichbar und verbindet sich von selbst wieder. Man braucht den Local Key der Wallbox von der Tuya-Entwicklerplattform. Einrichtung: [docs/wallbox-direct.de.md](docs/wallbox-direct.de.md).
- **Ladestand des Autos (Volkswagen-Konzern):** Bei Autos von Volkswagen, Audi, Škoda, SEAT und CUPRA kann OpenAmpere Ladestand, Reichweite und Kilometerstand aus dem EU-Data-Act-Portal des Konzerns lesen, mit dem Konto der Marke (freiwillig und nur lesend; die Werte sind mindestens 15 Minuten alt). An einer Wallbox, die OpenAmpere selbst steuert, wird jeder Ladevorgang mit dem Ladestand beim Einstecken und den gefahrenen Kilometern gespeichert, für den Verbrauch pro 100 km. Einrichtung: [docs/car.de.md](docs/car.de.md).
- **Schnittstelle für andere Apps:** Dashboards und Skripte lesen die Werte und nutzen die Befehle von OpenAmpere über dieselbe verschlüsselte Schnittstelle wie Home Assistant, mit einem eigenen Zugang je App. Für Entwickler: [docs/external-api.md](docs/external-api.md) (englisch).
- Siehe auch [docs/architecture.md](docs/architecture.md) (englisch).

## Installation

OpenAmpere läuft auf einem von drei Wegen. Entscheide dich für einen: Es darf nur ein OpenAmpere mit dem
Wechselrichter sprechen.

1. **[Eigenständig](#weg-1-eigenständig)** auf einem Linux-Rechner mit Docker, z. B. einem Raspberry Pi, NAS oder
   Proxmox-Server. Nutzt du Home Assistant, kannst du es bei Bedarf über die Integration OpenAmpere (HACS) verbinden.
2. **[Als Home-Assistant-App](#weg-2-home-assistant-app)**, wenn bei dir Home Assistant OS läuft (z. B. auf einem Home
   Assistant Green oder einem Raspberry Pi). OpenAmpere läuft dann in Home Assistant und öffnet sich in der Seitenleiste.
3. **[Auf einem Android-Tablet](#weg-3-android-tablet)**, wenn du keinen Linux-Rechner hast. Das Tablet bleibt zu Hause
   am Ladegerät und ist dein Server.

| | Weg 1: eigenständig | Weg 2: Home-Assistant-App | Weg 3: Android-Tablet |
|---|---|---|---|
| Läuft auf | einem eigenen Linux-Rechner mit Docker | Home Assistant OS | einem Android-Tablet (ab Android 7) |
| Öffnen | im Browser, auch als App auf dem Handy | in der Seitenleiste von Home Assistant und im Browser über die IP-Adresse | in der App auf dem Tablet und im Browser über die Adresse des Tablets |
| Home Assistant | optional: die Integration über HACS installieren | die App bringt die Integration mit: kein HACS | optional: die Integration über HACS installieren |
| Updates | in OpenAmpere, per Knopfdruck oder nachts | über Home Assistant | in OpenAmpere, per Knopfdruck oder nachts; die App installiert sie selbst |

### Weg 1: eigenständig

**Voraussetzungen:** ein Linux-Rechner im selben Netz wie der Wechselrichter (Raspberry Pi mit 64-Bit-System, NAS, Proxmox …) und Modbus TCP am Wechselrichter eingeschaltet. Bei den von EKD verkauften Ampere.StoragePro-Speichern ist das schon der Fall, bei anderen Geräten kann es der Installationsbetrieb erledigen. RCT-Power-Wechselrichter brauchen kein Modbus TCP.

**1. Installieren:** Auf dem Rechner im Terminal ausführen:

```bash
curl -fsSL https://gr33ndev.github.io/OpenAmpere/install.sh | bash
```

Lieber erst prüfen, dann ausführen? Dann das Script mit seinen Helfern und `SHA256SUMS` aus dem [neuesten Release](https://github.com/Gr33ndev/OpenAmpere/releases/latest) laden, die Prüfsummen vergleichen und es danach starten. Liegen die Helfer daneben, nimmt `install.sh` diese, statt sie nachzuladen:

```bash
mkdir openampere-install && cd openampere-install
for f in install.sh updater.sh tailscale.sh SHA256SUMS; do
  curl -fsSLO "https://github.com/Gr33ndev/OpenAmpere/releases/latest/download/$f"
done
sha256sum -c SHA256SUMS && bash install.sh
```

Das Script installiert bei Bedarf Docker, fragt nach dem Ordner (Standard `/opt/openampere`, auf einer Synology ein Ordner auf einem Volume), ob es evcc für eine Wallbox mit einrichten soll und ob du OpenAmpere auch von unterwegs nutzen willst (Tailscale, siehe [Zugriff von unterwegs](#zugriff-von-unterwegs)). Beim erneuten Ausführen bleiben die Antworten erhalten. Zeitzone und einen freien Port erkennt es selbst. Am Ende zeigt es die Adresse der App. Was es tut, steht in [scripts/install.sh](scripts/install.sh).

**Updates:** Gibt es eine neue Version, zeigt die App oben einen Hinweis, ein Tipp auf **Aktualisieren** genügt. Unter Mehr → Über OpenAmpere lassen sich Updates auch nachts automatisch installieren. Dafür richtet das Install-Script einen kleinen Helfer-Container ein ([scripts/updater.sh](scripts/updater.sh)): Er hat Zugriff auf Docker, reagiert aber nur auf eine Anfrage-Datei, die die App in den Datenordner schreibt. Dann lädt er die neue Version, startet sie und prüft, ob sie läuft. Startet sie nicht, kommt die bisherige Version zurück. Die App selbst bekommt keinen Zugriff auf Docker. Nach neuen Versionen sucht die App alle 6 Stunden bei GitHub, das lässt sich abschalten. Wer schon vorher mit dem Script installiert hat, führt es einmal erneut aus, damit der Helfer dazukommt.

**2. Im Browser einrichten:** Die angezeigte Adresse öffnen, meist `http://<server-ip>:8080`, und ein **Passwort** festlegen. Ein **Einrichtungsassistent** sucht den Wechselrichter im Heimnetz, alternativ gibt man die IP-Adresse ein. Er testet die Verbindung und speichert sie. Ansehen kann man die Werte im Heimnetz ohne Passwort. Einstellungen ändern, Steuerbefehle und Datensicherung brauchen eine Anmeldung.

**3. Optional: Heizstab oder Wärmepumpe.** Dafür braucht es keine weitere Software. In der App unter **Mehr → Verbindung → Heizstab und weitere Geräte** hinzufügen.

**4. Optional: Wallbox.** Die meisten Wallboxen steuert [evcc](https://evcc.io), ein eigenes Open-Source-Projekt. Hat man im Script „Wallbox“ bejaht, läuft evcc schon als zweiter Container unter `http://<server-ip>:7070`, und OpenAmpere kennt seine Adresse. Dann:
1. In evcc Wallbox und Fahrzeug einrichten.
2. In OpenAmpere unter **Mehr → Verbindung → Wallbox** die Zähler-Konfiguration kopieren und in evcc einfügen. So bekommt evcc die Messwerte von Netz, Solar und Speicher von OpenAmpere.

Läuft evcc schon woanders, trägt man unter Mehr → Verbindung → Wallbox dessen Adresse ein. Details stehen in [docs/evcc.de.md](docs/evcc.de.md).

Einige Wallboxen steuert OpenAmpere direkt, ohne evcc: bisher die mobile 11-kW-Wallbox von „dé“ (Tuya-WLAN). Unter Mehr → Verbindung → Wallbox **direkt** wählen; man braucht den Local Key der Wallbox von der Tuya-Entwicklerplattform. Schritt für Schritt: [docs/wallbox-direct.de.md](docs/wallbox-direct.de.md).

**Wo was ist:** Unter **Geräte** bedient man Speicher (Notstrom-Reserve, Ladegrenzen), Wallbox und Heizstab und legt fest, wer zuerst Sonnenstrom bekommt. Unter **Mehr** liegen Meine Anlage (mit Einspeisebegrenzung), Stromtarif, Verbindung, Steuerung und Protokoll, Benachrichtigungen, Zugriffsschutz, Darstellung, Daten & Sicherung und Diagnose.

**Passwort vergessen?** Führe auf dem Server im Terminal diesen Befehl aus und lege danach in der App ein neues Passwort fest:

```bash
cd /opt/openampere && sudo docker compose exec openampere openampere reset-password
```

Liegt OpenAmpere in einem anderen Ordner (bei der Installation von Hand im Ordner des Repositorys), ersetze `/opt/openampere` durch diesen Ordner.

Denselben Befehl brauchst du, wenn die App meldet, dass die Datenbank beschädigt war und dein bisheriges Passwort nicht übernommen werden konnte. Bis dahin kann in der App niemand ein neues Passwort festlegen, damit es niemand sonst in deinem Heimnetz vor dir tut.

Probleme beim Einrichten? Siehe [Fehlerbehebung](#fehlerbehebung). Wie du Daten sicherst, auf einen neuen Rechner umziehst oder OpenAmpere wieder entfernst, steht unter [Sichern und Wiederherstellen](#sichern-und-wiederherstellen), [Umziehen auf einen neuen Rechner](#umziehen-auf-einen-neuen-rechner) und [Deinstallieren](#deinstallieren).

#### Home Assistant verbinden

Optional. Die Integration OpenAmpere bringt Leistung, Energie (passend fürs Energie-Dashboard), Ladestand und Zustand
live nach Home Assistant, auf Wunsch auch die Steuerung von Speicher, Laden aus dem Netz und Heizstab. Sie verbindet
sich mit dem laufenden OpenAmpere; nur OpenAmpere spricht mit dem Wechselrichter.

1. Die Integration über [HACS](https://hacs.xyz) installieren: Der erste Button öffnet das Repository in deinem Home
   Assistant. Dort herunterladen und Home Assistant neu starten.
2. Mit dem zweiten Button die Integration hinzufügen und die Adresse von OpenAmpere eingeben.
3. **Koppeln:** Home Assistant und OpenAmpere zeigen denselben 6-stelligen Code. Vergleiche ihn unter **Mehr →
   Verbundene Apps** und erlaube die Verbindung dort, nur lesen oder auch steuern.

[![HACS Custom](https://img.shields.io/badge/HACS-custom-orange.svg?style=for-the-badge&logo=homeassistantcommunitystore&logoColor=ccc)](https://hacs.xyz)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Gr33ndev&repository=OpenAmpere&category=integration)
[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=openampere)

Die Verbindung ist verschlüsselt, jede App bekommt einen eigenen, widerrufbaren Zugang. Gesteuert werden kann nur, was
in OpenAmpere freigegeben ist. Details: [docs/homeassistant.de.md](docs/homeassistant.de.md).

#### Installation von Hand

Wer selbst bauen oder mitentwickeln will, nimmt das Repository statt des Scripts:

```bash
git clone https://github.com/Gr33ndev/OpenAmpere.git openampere && cd openampere
mkdir -p data && sudo chown 1000:1000 data && sudo chmod 700 data
docker compose up -d --build
```

Die App läuft im Container als Benutzer 1000 und braucht Schreibrechte auf `data/`; sonst muss niemand den Ordner lesen können (`chmod 700`, wie beim Install-Script). Dort liegt neben der Datenbank `secret.key`, der Schlüssel für die gespeicherten Zugangsdaten. Ohne ihn müssen sie in der App neu eingegeben werden. evcc für eine Wallbox steht in der `docker-compose.yml` als auskommentierter Dienst bereit, siehe [docs/evcc.de.md](docs/evcc.de.md). Ebenso Tailscale für den Zugriff von unterwegs; dafür vorher den Ordner `remote/` außerhalb von `data/` anlegen, wie es die Kommentare in der `docker-compose.yml` beschreiben.

#### Release prüfen

Die Release-Images baut der [Release-Workflow](.github/workflows/release.yml) dieses Repositorys, mit signiertem Herkunftsnachweis (Build Provenance) und SBOM. Mit der [GitHub CLI](https://cli.github.com) lässt sich prüfen, ob ein Image wirklich hier gebaut wurde:

```bash
gh attestation verify oci://ghcr.io/gr33ndev/openampere:<version> --owner Gr33ndev \
  --signer-workflow Gr33ndev/OpenAmpere/.github/workflows/release.yml --source-ref refs/tags/v<version>
```

`--signer-workflow` stellt sicher, dass der Release-Workflow das Image gebaut hat und kein anderer Workflow des Repositorys, `--source-ref`, dass dieser Workflow für den Versions-Tag lief und nicht für einen Branch. `<version>` steht ohne führendes `v`, z. B. `0.10.0` (also `--source-ref refs/tags/v0.10.0`). Im Image-Namen geht auch `latest`, das ist immer die höchste stabile Version; `--source-ref` nennt dann diese Version. Das geht für Releases nach 0.9.0. Die SBOM (die Liste der Pakete im Image) zeigt `docker buildx imagetools inspect ghcr.io/gr33ndev/openampere:<version> --format '{{ json .SBOM }}'`.

Das Image der [Home-Assistant-App](#weg-2-home-assistant-app) baut und bestätigt derselbe Workflow. Es hat kein `latest`, seine Version ist die in `ha-app/config.yaml`:

```bash
gh attestation verify oci://ghcr.io/gr33ndev/openampere-ha-app:<version> --owner Gr33ndev \
  --signer-workflow Gr33ndev/OpenAmpere/.github/workflows/release.yml --source-ref refs/tags/v<version>
```

Home Assistant selbst prüft das nicht, wenn es die App installiert oder aktualisiert. Wer sichergehen will, führt den Befehl oben aus.

Die [Android-App](#weg-3-android-tablet) (`openampere-<version>.apk`) ist mit dem Schlüssel des
Projekts signiert. Android installiert ein Update nur, wenn es mit demselben Schlüssel signiert ist wie die installierte
App, und die App prüft das selbst vor jedem Update. Der SHA-256-Fingerabdruck des Zertifikats ist
`26952e8da7f7093cf8ea99622d1576c88d075896b851e8ba4ff792f109854886`; `apksigner verify --print-certs openampere-<version>.apk` (Android SDK) zeigt ihn bei
„certificate SHA-256 digest“. Wie die Scripts hat die APK einen Herkunftsnachweis:
`gh attestation verify openampere-<version>.apk --repo Gr33ndev/OpenAmpere --signer-workflow Gr33ndev/OpenAmpere/.github/workflows/release.yml --source-ref refs/tags/v<version>`.

**Der Update-Helfer prüft das automatisch.** Bevor er eine neue Version startet (Knopf in der App oder nachts), prüft er das Image mit [cosign](https://docs.sigstore.dev/cosign/) gegen den Release-Workflow dieses Repositorys, ein Konto braucht es dafür nicht. Eine ältere Version als die laufende startet er nicht, auch wenn sie echt ist: Ältere Versionen können bekannte Fehler haben (diesen Schutz bekommen bestehende Installationen, wenn sie das Install-Script einmal erneut ausführen). Schlägt die Prüfung fehl, wird die neue Version nicht gestartet, die bisherige läuft weiter, und die App zeigt einen Hinweis. Installationen von vor 0.10.1 bekommen diesen Helfer, wenn sie das Install-Script einmal erneut ausführen. Nur für den Notfall schaltet `OPENAMPERE_VERIFY_IMAGES=nein` beim Dienst `updater` die Prüfung ab.

`install.sh`, `updater.sh` und `tailscale.sh` hängen an jedem Release, zusammen mit `SHA256SUMS`. Auch sie haben einen signierten Herkunftsnachweis (`openampere-<version>.intoto.jsonl`); nach dem Herunterladen prüft `gh attestation verify install.sh --repo Gr33ndev/OpenAmpere --signer-workflow Gr33ndev/OpenAmpere/.github/workflows/release.yml --source-ref refs/tags/v<version>`, ob ein Script vom Release-Workflow dieses Repositorys stammt, und zwar aus dieser Version. Die Website liefert die Scripts des neuesten Releases aus (mit derselben `SHA256SUMS`), eine Änderung auf `main` erreicht neue Installationen also erst mit einem Release.

#### Zugriff von unterwegs

OpenAmpere ist fürs Heimnetz gebaut. Von unterwegs erreicht man es am sichersten über ein **VPN**.

**Am einfachsten mit Tailscale:** Die Frage „von unterwegs nutzen?“ im Install-Script mit Ja beantworten, dann in der App unter **Mehr → Zugriff von unterwegs** auf **Einrichten** tippen und bei Tailscale anmelden (kostenloses Konto, z. B. mit Google, Apple oder Microsoft). Auf dem Handy die Tailscale-App mit demselben Konto anmelden und die Adresse öffnen, die OpenAmpere anzeigt.
- Wer schon installiert hat, führt das Script einmal erneut aus: `curl -fsSL https://gr33ndev.github.io/OpenAmpere/install.sh | OPENAMPERE_TAILSCALE=ja bash`. Mit `OPENAMPERE_TAILSCALE=nein` wird es wieder entfernt.
- Tailscale läuft als eigener Container im Userspace-Modus, ohne Zusatzrechte. Wie beim Update-Helfer bekommt die App keinen Zugriff darauf, sie legt nur eine Anfrage ab ([scripts/tailscale.sh](scripts/tailscale.sh)). Das Senden von Protokolldaten an Tailscale ist abgeschaltet, Funnel (öffentlich ins Internet) wird nicht genutzt.
- **HTTPS (optional):** Unter **Mehr → Zugriff von unterwegs** stellt „HTTPS einschalten“ OpenAmpere unter `https://openampere.<tailnet>.ts.net` mit einem Zertifikat von Tailscale bereit (`tailscale serve`). Dafür muss in der Tailscale-Verwaltung unter DNS „HTTPS Certificates“ eingeschaltet sein; sonst zeigt die App den Link zum Freischalten. Installationen von vor 0.13.0 bekommen das, wenn sie das Install-Script einmal erneut ausführen.
- Tailscale ist ein Dienst der Tailscale Inc. (USA). Er vermittelt die Verbindung, die Daten laufen verschlüsselt direkt zwischen den Geräten.

**Ohne Drittanbieter:** das VPN der FRITZ!Box (WireGuard) oder ein eigener WireGuard-Server. Danach öffnet man die App wie zu Hause über die IP-Adresse des Servers.

**Niemals per Portfreigabe direkt ins Internet stellen.** Wer die App so erreicht, kann den Wechselrichter steuern, sobald das Passwort geknackt oder abgefangen ist (kein HTTPS).

Eigene Hostnamen (z. B. ein Reverse-Proxy mit deiner Domain im Heimnetz) müssen erlaubt werden: OpenAmpere über die IP-Adresse öffnen und unter **Mehr → Zugriffsschutz → Eigene Adressen** eintragen, oder `server.allowed_hosts` in `data/config.yaml` setzen. Der Reverse-Proxy muss den Hostnamen und WebSocket-Verbindungen weiterreichen (siehe [Hinter einem Reverse-Proxy](#hinter-einem-reverse-proxy)). IP-Adressen, `localhost`, `*.local`, `*.fritz.box`, `*.home.arpa` und Tailscale-Namen (`*.ts.net`) funktionieren ohne Eintrag. Trage in der `config.yaml` nicht `"*"` ein (die App lehnt es ab): Das schaltet den Schutz gegen DNS-Rebinding ab. Dann könnte jede Website, die ein Browser in deinem Heimnetz öffnet, alles lesen, was OpenAmpere ohne Anmeldung zeigt, auch die Live-Werte, und das Passwort festlegen, solange keines festgelegt ist. Trage stattdessen die Namen ein, die du brauchst.

#### Hinter einem Reverse-Proxy

Ein Reverse-Proxy (nginx, Caddy, Nginx Proxy Manager, Traefik …) muss zwei Dinge weiterreichen, sonst steht in der
Übersicht dauerhaft „Verbinde …“ (seit #460 zeigt die App dann einen Hinweis und liest die Werte alle paar Sekunden
neu) und das Speichern von Einstellungen scheitert mit „Anfrage abgelehnt (fremde Herkunft)“:

- den **Hostnamen**, den der Browser benutzt hat (OpenAmpere vergleicht ihn mit der Herkunft der Seite), und
- **WebSocket-Verbindungen** für die Live-Werte (`/api/live/ws`).

Für nginx:

```nginx
location / {
    proxy_pass http://192.168.1.50:8080;   # Adresse und Port von OpenAmpere
    proxy_set_header Host $host;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
}
```

Im Nginx Proxy Manager schaltest du beim Host **Websockets Support** ein. Caddy reicht beides von selbst weiter. Trage
die Domain wie oben beschrieben unter **Mehr → Zugriffsschutz → Eigene Adressen** ein. Klappt es dann noch nicht, steht
im Diagnosebericht eine Log-Zeile „refused a request from origin …“ mit beiden Hostnamen.

Für eine automatisierte Installation lassen sich alle Werte zusätzlich per `data/config.yaml` (siehe `config.example.yaml`) oder per Umgebungsvariable `OPENAMPERE_…` vorgeben. Umgebungsvariablen haben Vorrang und erscheinen in der App als „fest eingestellt“.

### Weg 2: Home-Assistant-App

Für Home Assistant OS (auch Home Assistant Supervised). Home Assistant Container hat keine Apps: Dort Weg 1 nehmen.

[![Open your Home Assistant instance and show the add app repository dialog with a specific repository URL pre-filled.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2FGr33ndev%2FOpenAmpere)

1. **Repository hinzufügen:** Der Button öffnet den Dialog in deinem Home Assistant mit der Adresse schon eingetragen.
   Von Hand: **Einstellungen → Apps → App installieren → ⋮ → Repositorys**,
   `https://github.com/Gr33ndev/OpenAmpere` eintragen, **Hinzufügen**.
2. Die App **OpenAmpere** **installieren**, **In der Seitenleiste anzeigen** einschalten und **starten**.
3. **Einrichten:** OpenAmpere in der Seitenleiste öffnen. Der Einrichtungsassistent sucht den Wechselrichter, oder du
   gibst seine IP-Adresse ein. In der Seitenleiste brauchst du kein Passwort; eines für den direkten Zugriff über die
   IP-Adresse (z. B. für evcc) legst du unter **Mehr → Zugriffsschutz** fest.

Läuft OpenAmpere bei dir schon mit Docker? Dort zuerst eine Sicherung herunterladen und die Installation stoppen, dann
die Sicherung in der App einspielen: [Umzug von Docker](docs/homeassistant-app.de.md#umzug-von-docker). Die vollständige
Anleitung für die App steht in [docs/homeassistant-app.de.md](docs/homeassistant-app.de.md).

#### Sensoren und Steuerung in Home Assistant

Die App bringt die Integration OpenAmpere in ihrer Version mit und installiert sie selbst: **HACS brauchst du nicht**.
Sie bringt Leistung, Energie (passend fürs Energie-Dashboard), Ladestand und Zustand live nach Home Assistant, auf
Wunsch auch die Steuerung von Speicher, Laden aus dem Netz und Heizstab.

1. Nach dem ersten Start der App zeigt Home Assistant einen Hinweis: **Home Assistant einmal neu starten**.
2. Danach steht unter **Einstellungen → Geräte & Dienste** **Entdeckt: OpenAmpere**. Bestätigen; eine Adresse musst du
   nicht eingeben.
3. **Koppeln:** Home Assistant und OpenAmpere zeigen denselben 6-stelligen Code. Vergleiche ihn unter **Mehr →
   Verbundene Apps** und erlaube die Verbindung dort, nur lesen oder auch steuern.

Updates der App aktualisieren auch die Integration. Steuer-Entitäten sind verfügbar, solange in OpenAmpere die
Steuerung eingeschaltet ist. Hattest du die Integration vorher über HACS? Dann in HACS entfernen und die App neu
starten; ab dann hält die App sie aktuell.

### Weg 3: Android-Tablet

Für ein Tablet mit Android 7.0 oder neuer, das immer zu Hause im WLAN und am Ladegerät bleibt. Die App bringt den
ganzen Server mit; einen Rechner, Docker oder Home Assistant brauchst du nicht.

1. **Herunterladen:** Auf dem Tablet die [neueste Version](https://github.com/Gr33ndev/OpenAmpere/releases/latest)
   öffnen und unter „Assets“ die Datei herunterladen, die auf `.apk` endet.
2. **Installieren:** Die Datei antippen und erlauben, dass der Browser Apps installieren darf. Warnt Google Play
   Protect, steht in der [Anleitung](docs/android.de.md#wenn-google-play-protect-warnt), was zu tun ist.
3. **Öffnen:** OpenAmpere starten, Benachrichtigungen und die Ausnahme vom Energiesparen erlauben, ein Passwort
   festlegen. Der Einrichtungsassistent sucht den Wechselrichter.

Handy und Computer im Heimnetz öffnen OpenAmpere unter `http://<Adresse des Tablets>:8080`. Neue Versionen lädst
und installierst du genauso; die App zeigt an, wenn eine da ist. Was das Tablet braucht, wie es durchläuft und was dort anders ist, steht in der Anleitung
[docs/android.de.md](docs/android.de.md). Die App ist mit dem Schlüssel des Projekts signiert, der SHA-256-Fingerabdruck
des Zertifikats ist `26952e8da7f7093cf8ea99622d1576c88d075896b851e8ba4ff792f109854886` ([Release prüfen](#release-prüfen)).

### Mehrere Wechselrichter

Hat deine Anlage mehr als einen Wechselrichter oder Speicher mit eigenem Netzwerkanschluss (zum Beispiel zwei Speicher), richte zuerst einen wie gewohnt ein. Die weiteren fügst du unter **Mehr → Verbindung → Weitere Wechselrichter** hinzu: im Netzwerk suchen oder die Adresse eingeben, Verbindung testen, einen Namen geben.

- **Übersicht:** Der Energiefluss zeigt für jeden Wechselrichter eine eigene Sonne mit Namen (bis zu vier) und bei zwei Speichern beide klein untereinander links vom Haus, mit Namen und Ladestand. Bei mehr zeigt er die Summe. Darunter steht eine Zeile mit den Gesamtwerten. Die Auswertung zeigt die Summe aller Wechselrichter, eine Auswertung pro Wechselrichter gibt es noch nicht.
- **Netz:** Alle Wechselrichter am selben Hausanschluss messen dasselbe, deshalb nimmt OpenAmpere den Netzbezug vom ersten. Hängt ein Wechselrichter an einem eigenen Stromzähler, schalte bei ihm **Misst einen eigenen Netzanschluss** ein.
- **Parallelsystem:** Sind die Wechselrichter so zusammengeschaltet, dass der erste schon die Werte aller meldet, schalte beim weiteren **Werte stecken schon im ersten Wechselrichter** ein. Sonst zählt OpenAmpere ihn doppelt; mit dem Schalter stehen seine Werte in einer Zeile unter dem Energiefluss. Zum Prüfen bei ausgeschaltetem Schalter vergleiche die Solarleistung an der Sonne des ersten Wechselrichters im Energiefluss mit der Summe, die beide gleichzeitig auf ihren eigenen Anzeigen zeigen: Entspricht sie der Summe, schalte es ein; entspricht sie nur dem Anteil des ersten, lass es aus.
- **Kein Speicher:** Zeigt OpenAmpere bei einem weiteren Wechselrichter einen Speicher, obwohl keiner angeschlossen ist, schalte bei ihm **Hat keinen Speicher** ein. OpenAmpere lässt den Speicher dann in der Übersicht, beim gemeinsamen Ladestand und beim Laden aus dem Netz weg. Am Wechselrichter ändert sich nichts.
- **Speichergröße:** Trage bei jedem Wechselrichter die nutzbare Größe seines Speichers ein, dann stimmt der gemeinsame Ladestand. Ohne Angaben zählen alle Speicher gleich.
- **Steuern:** Die Speicher-Einstellungen änderst du pro Wechselrichter (Geräte → Speicher, oben den Wechselrichter wählen). Laden aus dem Netz lädt alle Speicher gleichzeitig (so entlädt sich keiner in einen anderen); die Ladeleistung gilt dort für alle zusammen und wird nach der Größe der Speicher aufgeteilt, und jeder Speicher plant mit der Größe, die bei seinem Wechselrichter eingetragen ist (die Speichergröße auf der Netzlade-Seite zählt nur, solange eine fehlt). Die Einspeisebegrenzung wirkt nur auf den ersten Wechselrichter. In Home Assistant hat jeder Wechselrichter seinen eigenen Betriebsmodus und seine eigenen Grenzen.
- **Ausfall:** Antwortet ein weiterer Wechselrichter kurz nicht, zeigt die Übersicht keine Summe. Nach fünf Minuten zählt OpenAmpere ihn nicht mehr mit, bis er wieder antwortet, und schickt eine Benachrichtigung.
- **Home Assistant** bekommt für jeden Wechselrichter ein eigenes Gerät mit Solarleistung, Speicherleistung und Ladestand.

### Betrieb hinter einem Modbus-Proxy

Hängt am Wechselrichter noch ein anderer Energiemanager (z. B. die bisherige Smartbox), teilt man den Modbus-Zugang oft über einen **Modbus-TCP-Proxy**. OpenAmpere kommt damit zurecht:
- In der App unter **Mehr → Verbindung** Adresse, **Port** und **Geräteadresse** des Proxys eintragen. Die Netzsuche nutzt den dort eingestellten Port.
- Meldet der Proxy kurzzeitig, dass der Wechselrichter nicht antwortet (Modbus-Fehler 10/11), oder kommt eine Antwort zu spät, wiederholt OpenAmpere die Anfrage. Erst nach mehreren Fehlschlägen in Folge gilt die Verbindung als getrennt. Dabei werden keine Register fälschlich als ungültig gemerkt.
- Bei langsamen Proxys oder WLAN das **Zeitlimit pro Anfrage** erhöhen (Mehr → Verbindung → Erweitert).
- Ein schreibgeschützter Proxy lehnt Steuerbefehle ab. OpenAmpere zeigt das als verständliche Meldung an.

**Wichtig:** Der Wechselrichter erlaubt nur wenige gleichzeitige Modbus-Verbindungen. Wenn noch ein anderer Energiemanager (z. B. eine bisherige Smartbox) oder eine andere Integration mit ihm spricht, kann es zu Verbindungsabbrüchen kommen.

### Die bisherige Smartbox setzt Einstellungen zurück

Eine bisherige Smartbox holt sich etwa alle 100 Sekunden ihre Soll-Einstellungen aus der Cloud ihres Herstellers und schreibt sie in den Wechselrichter. Damit überschreibt sie Änderungen von OpenAmpere, etwa an Notstrom-Reserve, Betriebsmodus oder Laden aus dem Netz. OpenAmpere erkennt das, erklärt es in der App mit den Schritten unten und kann eine Benachrichtigung „Einstellung überschrieben“ senden.

Abhilfe:
- **Internetzugang der Smartbox sperren**, z. B. in der FRITZ!Box unter Internet → Filter → Kindersicherung (Zugangsprofil „gesperrt“). Ein Nutzer hat so erfolgreich auf preisbasiertes Laden umgeschaltet und die Notstrom-Reserve geändert. Die Smartbox liest dann weiter mit, bekommt aber keine Soll-Werte und keine Updates mehr, und die Hersteller-App zeigt keine aktuellen Daten.
- **Smartbox abklemmen**, wenn sie nicht mehr gebraucht wird. Vorher klären, ob sie für etwas anderes nötig ist, etwa die Steuerung durch den Netzbetreiber (siehe [Vor dem Abklemmen](#vor-dem-abklemmen-braucht-der-netzbetreiber-die-box)).
- **Nur bei SAJ, wenn sich Einstellungen danach immer noch zurücksetzen:** Auch das Kommunikationsmodul des Wechselrichters (WLAN- oder LAN-Modul) hat eine eigene Verbindung zur Cloud. An einer Anlage kamen Befehle der Ampere.IQ-App auch darüber an, erst mit gesperrter Smartbox und gesperrtem Modul nicht mehr ([Diskussion #763](https://github.com/Gr33ndev/OpenAmpere/discussions/763)). Sperre dann auch dem Modul im Router den Internetzugang. Modbus TCP lief dort weiter, das Modul startete aber etwa jede halbe Stunde neu, und OpenAmpere bekam dann rund 17 Sekunden lang keine Werte. Die App des Herstellers bekommt keine Daten mehr.

#### Vor dem Abklemmen: Braucht der Netzbetreiber die Box?

Ob eine bisherige Smartbox für deinen Netzbetreiber steuert, ist bei keiner Anlage bestätigt, aber möglich. Prüfe vor
dem Abklemmen:

1. **Gibt es ein intelligentes Messsystem mit Steuerbox?** Am Zähler hängt dann neben dem Zähler ein Smart-Meter-Gateway
   und eine kleine Steuerbox. Das steht auch im Schreiben deines Messstellenbetreibers oder auf dem Typenschild.
2. **Führt von dort ein Kabel zur Smartbox**, oder wurde bei der Installation ein Energiemanager angeschlossen?
3. **Ist bei deinem Netzbetreiber eine steuerbare Verbrauchseinrichtung angemeldet** (von dir oder deinem
   Installateur), etwa eine Wallbox oder Wärmepumpe mit reduziertem Netzentgelt (§ 14a EnWG, Modul 1, 2 oder 3), oder
   ist deine PV-Anlage nach § 9 EEG steuerbar? Das steht in deinem Vertrag oder in den Unterlagen zur Anmeldung.

Ist eine Antwort „ja“ oder bist du unsicher, frag deinen Netzbetreiber oder deinen Installateur, bevor du die Box
abklemmst. Bis dahin ist es sicherer, nur ihren Internetzugang zu sperren (siehe oben). Das ist keine Rechtsberatung.

Wird dein Anschluss nach § 14a gesteuert, kannst du unter Geräte → Speicher → Laden aus dem Netz einschalten, dass OpenAmpere den Speicher nie mit mehr als 4,2 kW aus dem Netz lädt.

OpenAmpere selbst übernimmt diese Steuerung nicht: Es ist kein Energiemanager im Sinne von § 14a EnWG. Welche Geräte
einen eigenen Eingang für die Steuerbox haben und was das bedeutet, steht (auf Englisch) unter
[Steuerung durch den Netzbetreiber](docs/devices/topics/grid-operator-control.md).

## Sichern und Wiederherstellen

Die Befehle in diesem und den nächsten Abschnitten gelten für eine Installation mit dem Script im Ordner `/opt/openampere`. Liegt OpenAmpere bei dir in einem anderen Ordner (auf einer Synology meist `/volume1/docker/openampere`), ersetze `/opt/openampere` durch deinen Ordner.

**Sicherung in der App:** Unter **Mehr → Daten & Sicherung** lädt **Datensicherung herunterladen** die komplette Datenbank mit allen Messwerten und Einstellungen als eine Datei herunter (`openampere-backup-<Datum>.db`). Dafür musst du angemeldet sein. Passwörter und API-Schlüssel, etwa für evcc, ntfy, das Postfach für E-Mail-Benachrichtigungen, das Kundenportal des Netzbetreibers oder den Ampere.IQ-Import, sind nicht enthalten. Bewahre die Datei an einem anderen Ort auf, zum Beispiel auf deinem Computer oder einem USB-Stick.

**Alles sichern:** Alle Daten von OpenAmpere liegen im Ordner `data` im Installationsordner. Dazu gehört neben der Datenbank die Datei `secret.key`, der Schlüssel für die gespeicherten Passwörter und API-Schlüssel. Wer diesen Ordner sichert, hat alles. Auf dem Server im Terminal:

```bash
cd /opt/openampere
sudo docker compose stop openampere
sudo tar czf ~/openampere-sicherung.tar.gz data
sudo docker compose start openampere
```

Die Datei `openampere-sicherung.tar.gz` liegt danach in deinem Benutzerordner auf dem Server. Kopiere sie auf einen anderen Rechner oder einen USB-Stick. Hast du evcc mit dem Install-Script eingerichtet, liegt dessen Einrichtung im Ordner `evcc` daneben. Schreib dann `data evcc` statt `data`, damit sie mitgesichert wird.

**Wiederherstellen in der App:** Unter **Mehr → Daten & Sicherung** wählst du bei **Sicherung wiederherstellen** die Datei aus der App aus. Dafür musst du angemeldet sein. OpenAmpere prüft die Datei, behält dein Passwort und die gespeicherten Zugangsdaten und startet danach neu. Die bisherige Datenbank bleibt als Kopie im Ordner `data` erhalten. Stellst du die Sicherung auf einem anderen Rechner wieder her (ohne die `secret.key` des alten), kann OpenAmpere den Local Key einer Wallbox, die es selbst steuert, nicht lesen: Die Wallbox behält ihre Einstellungen und zeigt unter **Mehr → Verbindung → Wallbox** und auf der Seite **Geräte** „Local Key neu eintragen“. Bis du den Schlüssel dort neu einträgst, liest und steuert OpenAmpere sie nicht.

**Geräte mit eigenen Schaltadressen** (unter **Mehr → Verbindung → Heizstab und weitere Geräte**): Ihre Adressen enthalten oft das Passwort des Geräts und stehen in der Sicherung nur verschlüsselt mit der `secret.key` des alten Rechners. Stellst du die Sicherung auf einem anderen Rechner wieder her, behält das Gerät seine Einstellungen und zeigt dort und auf der Seite **Geräte** „Schaltadressen neu eintragen“. Bis du die Adressen zum Ein- und Ausschalten neu einträgst, schaltet OpenAmpere das Gerät nicht, auch nicht aus. Läuft es gerade, schalte es bei Bedarf selbst aus.

**Ganzen Datenordner zurückholen:** Hast du den Ordner `data` wie oben gesichert, kopierst du ihn von Hand zurück. Die Datei muss dafür in deinem Benutzerordner auf dem Server liegen:

```bash
cd /opt/openampere
sudo docker compose stop openampere
sudo mv data data-alt
sudo tar xzf ~/openampere-sicherung.tar.gz
sudo docker compose start openampere
```

Der bisherige Datenordner bleibt als `data-alt` erhalten. Läuft alles wieder, kannst du ihn mit `sudo rm -r /opt/openampere/data-alt` löschen.

## Umziehen auf einen neuen Rechner

Du nimmst den ganzen Installationsordner mit. Darin liegen der Datenordner `data` mit `secret.key` und, falls eingerichtet, evcc und Tailscale. So bleiben Verlauf, Einstellungen und gespeicherte Passwörter erhalten.

1. **Auf dem alten Rechner** OpenAmpere beenden und den Ordner einpacken:
   ```bash
   cd /opt/openampere
   sudo docker compose down
   sudo tar czf ~/openampere-umzug.tar.gz -C /opt openampere
   ```
2. Die Datei `openampere-umzug.tar.gz` auf den neuen Rechner kopieren, etwa mit einem USB-Stick oder mit `scp ~/openampere-umzug.tar.gz <benutzer>@<neuer-rechner>:`.
3. **Auf dem neuen Rechner** (Linux mit 64-Bit-System) den Ordner auspacken und das Install-Script ausführen. Es erkennt die vorhandene Installation, installiert bei Bedarf Docker und startet OpenAmpere mit deinen bisherigen Antworten:
   ```bash
   sudo tar xzf ~/openampere-umzug.tar.gz -C /opt
   curl -fsSL https://gr33ndev.github.io/OpenAmpere/install.sh | bash
   ```
4. Die App unter der Adresse öffnen, die das Script am Ende anzeigt. Hat der neue Rechner eine andere IP-Adresse, brauchen auch das Lesezeichen auf dem Handy und verbundene Apps wie Home Assistant die neue Adresse.

Starte OpenAmpere auf dem alten Rechner danach nicht wieder. Sonst sprechen zwei Programme mit dem Wechselrichter und stören sich gegenseitig.

### Synology: Ordner auf einem Volume

Auf einer Synology gehört OpenAmpere auf ein Volume, zum Beispiel nach `/volume1/docker/openampere`. Der Ordner `/opt` liegt auf der Systempartition, und ein DSM-Update kann ihn zurücksetzen. Dann wären auch dein Verlauf und deine Einstellungen weg. Neue Installationen schlagen deshalb gleich ein Volume vor. Lege auch dafür vorher den gemeinsamen Ordner `docker` an, falls es ihn noch nicht gibt.

Liegt OpenAmpere bei dir noch in `/opt/openampere`, zieh es um. Gibt es in DSM noch keinen gemeinsamen Ordner `docker`, lege ihn zuerst an (Systemsteuerung → Gemeinsamer Ordner). Nur gemeinsame Ordner siehst du in der File Station und kannst sie mit Hyper Backup sichern. Führe dann diese Befehle aus (heißt dein Volume anders, passe `/volume1` an):

```bash
cd /opt/openampere
sudo docker compose down
sudo cp -a /opt/openampere /volume1/docker/
sudo mv /opt/openampere /opt/openampere-alt
curl -fsSL https://gr33ndev.github.io/OpenAmpere/install.sh | bash
```

Das Script findet die Installation im neuen Ordner und startet sie mit deinen bisherigen Antworten. Läuft alles wieder, kannst du die alte Kopie mit `sudo rm -r /opt/openampere-alt` löschen.

## Deinstallieren

**Vorher bedenken:** Einstellungen, die OpenAmpere am Wechselrichter geändert hat, etwa Notstrom-Reserve, Ladegrenzen, Betriebsmodus oder Einspeisebegrenzung, speichert der Wechselrichter selbst. Sie bleiben auch nach dem Deinstallieren aktiv, siehe [Sicherheit bei Steuerfunktionen](#sicherheit-bei-steuerfunktionen). Willst du die früheren Werte zurück, stelle sie vorher in der App wieder ein. Welche Werte vorher galten, steht unter **Mehr → Steuerung und Protokoll**. Nutzt du **Laden aus dem Netz**, schalte es vorher aus und warte ein paar Minuten, bis OpenAmpere die Fernsteuerung des Wechselrichters wieder freigegeben hat. Geräte an einem Relais, die OpenAmpere eingeschaltet hat, bleiben nach dem Deinstallieren an: Stelle sie vorher auf der Seite **Geräte** auf **Aus**.

Willst du deine Daten behalten, lade vorher eine Sicherung herunter (siehe [Sichern und Wiederherstellen](#sichern-und-wiederherstellen)). Dann auf dem Server im Terminal:

```bash
cd /opt/openampere
sudo docker compose down
cd /
sudo rm -r /opt/openampere
```

Das beendet OpenAmpere mit allen Helfern und löscht den Ordner mit allen Messwerten. Docker selbst bleibt installiert. Hast du Tailscale genutzt, entferne den Rechner danach auch in der Tailscale-Verwaltung. In Home Assistant entfernst du die Integration OpenAmpere.

## Fehlerbehebung

Viele Hinweise zeigt schon der Einrichtungsassistent unter **Gerät wird nicht gefunden?**. Hilft das nicht, findest du hier die häufigsten Ursachen. Wenn du Hilfe brauchst, [melde ein Problem](https://github.com/Gr33ndev/OpenAmpere/issues) und hänge einen Bericht aus **Mehr → Diagnose** an.

### Meldungen des Servers ansehen

Was OpenAmpere gerade tut und welche Fehler auftreten, steht in den Meldungen des Servers:

```bash
cd /opt/openampere && sudo docker compose logs --tail 100 openampere
```

Mit `sudo docker compose logs -f openampere` laufen neue Meldungen fortlaufend mit, beenden mit Strg+C. Bevor du Meldungen öffentlich teilst, entferne IP-Adressen, Seriennummern und andere Angaben zu deiner Anlage.

### Der Wechselrichter wird nicht gefunden

- **Netzwerkkabel:** Der Wechselrichter braucht eine Verbindung ins Heimnetz, meist per Kabel am LAN-Anschluss. Ein reiner Cloud-WLAN-Stick reicht oft nicht.
- **IP-Adresse von Hand eingeben:** Du findest sie in der Geräteliste deines Routers (FRITZ!Box: Heimnetz → Netzwerk) oder im Menü am Display des Wechselrichters. Vergib ihm im Router am besten eine feste Adresse.
- **Modbus TCP muss eingeschaltet sein**, üblich ist Port 502. Bei den von EKD verkauften Ampere.StoragePro-Speichern ist das schon der Fall. Siehe auch [Modbus TCP ist nicht eingeschaltet](#modbus-tcp-ist-nicht-eingeschaltet).
- **Gleiches Netz:** Server und Wechselrichter müssen im selben Heimnetz hängen. Ein Gastnetz trennt die Geräte voneinander.

### „Das Gerät lehnt die Verbindung ab“

Unter der Adresse antwortet ein Gerät, lässt aber keine Modbus-Verbindung zu. Meist ist Modbus TCP nicht eingeschaltet oder der Port stimmt nicht (üblich ist 502, bei einem Modbus-Proxy der Port des Proxys). Es kann auch sein, dass ein anderer Energiemanager alle Verbindungen belegt, siehe [unten](#ein-anderer-energiemanager-nutzt-die-verbindung).

### „Kein unterstütztes Gerät erkannt“: Geräteadresse prüfen

Das Gerät ist erreichbar, antwortet aber nicht wie erwartet. Meist stimmt die Geräteadresse nicht. Normalerweise probiert OpenAmpere alle bekannten Adressen selbst. Klappt das nicht, trage die Adresse im Einrichtungsassistenten unter **Erweitert: Gerätetyp, Port, Geräteadresse** oder unter **Mehr → Verbindung** ein:
- FoxESS H3 (auch als „Ampere.StoragePro E3“ verkauft): Geräteadresse 247.
- SAJ H2 / HS2 (ältere „Ampere.StoragePro“): Geräteadresse 1 oder 2, je nach Kommunikationsmodul.

Hängt ein Modbus-Proxy dazwischen, gilt die Geräteadresse, die im Proxy eingestellt ist.

### „Der Wechselrichter lässt gerade keine weitere Verbindung zu“

Ein FoxESS H3 (auch als „Ampere.StoragePro E3“ verkauft) erlaubt nur sehr wenige Modbus-TCP-Verbindungen gleichzeitig. Sind alle belegt, nimmt er die Verbindung von OpenAmpere an und schließt sie sofort wieder. Belegt werden sie meist von einem anderen Programm, das den Wechselrichter abfragt (Home Assistant oder einem anderen Smart-Home-System mit einer eigenen Modbus-Einbindung, einem Dashboard mit eigenem Datensammler wie Grafana, einem eigenen Script oder einer zweiten OpenAmpere-Installation), oder von der bisherigen IQ-Box. Die Netzwerksuche zeigt das Gerät dann als „Modbus-Gerät, gerade belegt“, weil ein belegtes Gerät auch eine Wallbox sein kann. Der Verbindungstest und **Mehr → Verbindung** zeigen diese Meldung.

Auch bei manchen SAJ-Anlagen (die älteren „Ampere.StoragePro“; beobachtet an einem „3P-X E2“) hält die bisherige IQ-Box die Verbindung dauerhaft belegt, und OpenAmpere kann sich nicht mit dem Wechselrichter verbinden. Bei einem anderen „3P-X E2“ konnte OpenAmpere den Wechselrichter lesen, während die Box weiterlief. Die Meldung kann dabei auch anders lauten. Kann sich OpenAmpere nicht verbinden, trenne die IQ-Box wie in Schritt 2 unten vom Netzwerk. Wenige Minuten später verbindet sich OpenAmpere.

Geh in dieser Reihenfolge vor:

1. **Zuerst andere Programme beenden**, die den Wechselrichter abfragen, oder dort die Verbindung zum Wechselrichter entfernen. Denk auch an Einbindungen, die du kaum noch nutzt, etwa eine alte Modbus-Konfiguration in Home Assistant. Solche Programme können auch über OpenAmpere an die Werte kommen, zum Beispiel über die [Verbindung zu Home Assistant](#home-assistant-verbinden) oder evcc, ohne eine eigene Verbindung zum Wechselrichter.
2. **Dann die IQ-Box vom Netzwerk trennen**, wenn sie nicht mehr gebraucht wird: LAN-Kabel der Box ziehen oder die Box ausschalten, nicht den Wechselrichter. Vorher klären, ob die Box für etwas anderes nötig ist, etwa die Steuerung durch den Netzbetreiber (siehe [Vor dem Abklemmen](#vor-dem-abklemmen-braucht-der-netzbetreiber-die-box)). Danach verbindet sich OpenAmpere von selbst. Der Wechselrichter arbeitet mit seinen gespeicherten Einstellungen weiter. Prüfe danach in OpenAmpere unter **Mehr → Meine Anlage → Einspeisebegrenzung**, ob der angezeigte Wert stimmt. Solange die IQ-Box verbunden ist, überschreibt sie außerdem Einstellungen, die du in OpenAmpere änderst (siehe [Die bisherige Smartbox setzt Einstellungen zurück](#die-bisherige-smartbox-setzt-einstellungen-zurück)).

Weitere Möglichkeiten:
- **Pro Abfrage** (siehe nächster Abschnitt) hilft nur, wenn das andere Gerät oder Programm seine Verbindung zwischendurch freigibt. Bei einem FoxESS H3 tut die IQ-Box das nicht. Bei einem SAJ konnte OpenAmpere mit dieser Einstellung neben der Box lesen; warum es dort ging, ist noch nicht bekannt.
- **Modbus-Proxy**, nur für Fortgeschrittene: Ein Proxy hält eine Verbindung zum Wechselrichter, alle anderen verbinden sich mit dem Proxy (siehe [Betrieb hinter einem Modbus-Proxy](#betrieb-hinter-einem-modbus-proxy)). Die IQ-Box kann sich aber von selbst wieder auf die Adresse des Wechselrichters zurückstellen; dann ist der Platz wieder belegt.
- **Blockierten Zugang nach einem Abbruch freigeben** unter **Mehr → Verbindung → Erweitert**: Kommt die Meldung, nachdem das Netzwerk eine Weile weg war (zum Beispiel ein paar Minuten gezogenes Netzwerkkabel), hält der Wechselrichter vielleicht noch die alte Verbindung von OpenAmpere. Mit diesem Schalter verbindet sich OpenAmpere vom selben Anschluss (Port) aus neu, und der Wechselrichter gibt die alte Verbindung auf. Das ist noch nicht an echten Geräten erprobt; in der Home-Assistant-App wirkt es möglicherweise nicht. Schreib bitte in [#644](https://github.com/Gr33ndev/OpenAmpere/issues/644), ob es geholfen hat und wie du OpenAmpere betreibst.

Zeigt die Suche im Netzwerk den Wechselrichter mit Modell und Seriennummer und unter einer zweiten Adresse ein „Modbus-Gerät, gerade belegt“, ist das zweite Gerät bei Anlagen von EKD meist die Wallbox: Die IQ-Box hält auch deren Verbindung, solange sie Strom hat. Meldet sich die Wallbox im Netzwerk selbst an, zeigt die Suche sie als „FoxESS-Wallbox“.

### Ein anderer Energiemanager nutzt die Verbindung

Der Wechselrichter erlaubt nur wenige gleichzeitige Modbus-Verbindungen. Hängt noch ein anderer Energiemanager am Wechselrichter, zum Beispiel die bisherige Smartbox, sind eventuell alle belegt. Dann bricht die Verbindung von OpenAmpere oder vom anderen Gerät immer wieder ab. Abhilfe: In der App unter **Mehr → Verbindung → Erweitert** bei **Verbindung** die Einstellung **Pro Abfrage** wählen und speichern. OpenAmpere verbindet sich dann für jede Abfrage neu und gibt den Zugang danach wieder frei. Mehr dazu unter [Betrieb hinter einem Modbus-Proxy](#betrieb-hinter-einem-modbus-proxy).

### Modbus TCP ist nicht eingeschaltet

Bei den von EKD verkauften Ampere.StoragePro-Speichern ist Modbus TCP schon eingeschaltet. Bei anderen Geräten schaltet es der Installationsbetrieb ein. Gibt es den Betrieb nicht mehr, frag einen anderen Elektro- oder Solarfachbetrieb in deiner Nähe oder den Kundendienst des Herstellers (FoxESS oder SAJ) mit der Seriennummer deines Geräts. Ändere im Service-Menü des Wechselrichters nichts, wenn du dir nicht sicher bist, was die Einstellung bewirkt.

### „32-Bit-System erkannt“

OpenAmpere braucht ein 64-Bit-System. Ob deines eines ist, zeigt der Befehl `uname -m`: `aarch64` oder `x86_64` passen, `armv7l` oder `armv6l` bedeuten 32 Bit. Auf einem Raspberry Pi 3, 4, 5 oder Zero 2 W spielst du mit dem Raspberry Pi Imager „Raspberry Pi OS (64-bit)“ auf die Speicherkarte und installierst OpenAmpere danach neu. Das löscht die Speicherkarte, sichere vorher alles, was du behalten willst. Ältere Modelle können kein 64-Bit-System ausführen.

### Der Port ist belegt

Das Install-Script sucht sich selbst einen freien Port zwischen 8080 und 8099. Belegt später ein anderes Programm diesen Port, startet OpenAmpere nicht, und in den Meldungen des Servers steht „address already in use“. Gib OpenAmpere dann einen anderen Port: Öffne `/opt/openampere/docker-compose.yml`, zum Beispiel mit `sudo nano /opt/openampere/docker-compose.yml`. Trage beim Dienst `openampere` unter `environment:` mit derselben Einrückung wie `TZ` eine Zeile wie `OPENAMPERE_SERVER_PORT: "8081"` ein. Steht dort schon eine solche Zeile, ändere nur die Zahl. Führe danach das Install-Script erneut aus. Es übernimmt den neuen Port und startet OpenAmpere neu. Die App öffnest du dann unter der neuen Adresse.

## Entwicklung ohne echte Anlage

OpenAmpere enthält einen Simulator für den FoxESS H3.

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
```

```bash
.venv/bin/python -m openampere.simulator --port 5020 --speed 20
```

```bash
OPENAMPERE_INVERTER_HOST=127.0.0.1 OPENAMPERE_INVERTER_PORT=5020 OPENAMPERE_SERVER_PORT=8089 .venv/bin/python -m openampere
```

```bash
.venv/bin/python -m openampere.demo_data --db data/openampere.db --days 60
```

Der letzte Befehl ist optional und erzeugt Demo-Verlaufsdaten.

Web-App mit Live-Reload, sie leitet die API an Port 8089 weiter:

```bash
cd web && npm install && npm run dev
```

Tests:

```bash
.venv/bin/pytest
```

Die Python-Abhängigkeiten sind in `requirements.lock` (Docker-Image, mit Prüfsummen) und `requirements-dev.lock` (Entwicklung, CI) fest versioniert. Erzeugt werden beide mit [uv](https://docs.astral.sh/uv/) aus `pyproject.toml`:

```bash
scripts/deps.sh
```

Das erzeugt auch die Lizenzliste (`THIRD_PARTY_LICENSES.md` und die Liste in der App), alles gehört in denselben Commit. Fehlt etwas, etwa in Dependabot-PRs, erzeugt der Workflow `dependencies.yml` die Dateien neu und committet sie auf denselben Branch. Einmal pro Woche hebt er alle Python-Abhängigkeiten auf die neuesten erlaubten Versionen und öffnet dafür einen Pull Request vom Branch `deps/python-updates`. Die CI auf GitHub prüft Tests, Web-Build, Docker-Build und ob die Lizenzliste aktuell ist.

Projektseite mit Demo: Die Startseite liegt in `site/`, die Demo ist die normale Web-App, gebaut mit `VITE_DEMO=1`. Sie simuliert eine Anlage im Browser (`web/src/demo/`) und schickt nichts an einen Server. Lokal bauen und ansehen:

```bash
scripts/build-site.sh
```

```bash
python3 -m http.server 8090 -d _site
```

Der Workflow `pages.yml` veröffentlicht die Seite auf GitHub Pages (einmalig unter Settings → Pages die Quelle „GitHub Actions“ wählen). Ein Versions-Tag (`v…`) veröffentlicht das Image für x86 und ARM unter `ghcr.io`.

## Sicherheit bei Steuerfunktionen

Alles, was auf den Wechselrichter schreibt, ist ab Werk **aus**. Freigegeben wird es in der App unter **Mehr → Steuerung und Protokoll**, mit Sicherheitsabfrage:
- Nach der Freigabe läuft die Steuerung zunächst im **Testmodus**. Änderungen werden dann nur protokolliert.
- Erst wenn man den Testmodus ausdrücklich beendet, werden Werte an den Wechselrichter gesendet.
- Jede Änderung landet mit altem und neuem Wert im Protokoll und wird nach dem Schreiben vom Gerät zurückgelesen.

Einstellungen wie Ladegrenzen, Betriebsmodus oder Einspeisebegrenzung speichert der Wechselrichter selbst. Sie bleiben aktiv, auch wenn OpenAmpere nicht läuft oder deinstalliert wird. Wer etwas zurücknehmen will, muss es in der App (oder beim Installationsbetrieb) wieder ändern.

Ähnlich ist es bei Geräten an einem Relais, etwa einer Wärmepumpe oder einem Heizstab ohne Modbus: Ein Relais, das OpenAmpere eingeschaltet hat, bleibt an, solange OpenAmpere gestoppt oder deinstalliert ist. Nur regelbare Geräte setzt OpenAmpere beim Beenden auf 0 W. Stelle solche Geräte deshalb vor dem Stoppen auf der Seite **Geräte** auf **Aus**, siehe [docs/devices.de.md](docs/devices.de.md#relais-und-geschaltete-geräte).

Andere Apps wie [Home Assistant](docs/homeassistant.de.md) steuern nur über einen eigenen Zugang mit der Berechtigung
„Lesen + Steuern“ und nur, solange die Steuerung freigegeben ist. Den Hauptschalter, den Testmodus und die
Einspeisebegrenzung können sie nicht ändern, Speicher-Einstellungen höchstens sechsmal pro Stunde.

Die Register zum Schreiben stammen aus der Dokumentation der Community und sind noch nicht an jeder Gerätevariante geprüft. Deshalb liest OpenAmpere jeden geschriebenen Wert zurück und meldet Abweichungen.

## Hintergrund & rechtliche Hinweise

**Wie OpenAmpere entstanden ist:**
- Die Energiekonzepte Deutschland GmbH (EKD) und weitere Gesellschaften der Gruppe haben Anfang Oktober 2026 Insolvenz beantragt. Die Verfahren laufen beim Amtsgericht Leipzig, die amtlichen Bekanntmachungen stehen unter [insolvenzbekanntmachungen.de](https://neu.insolvenzbekanntmachungen.de/ap/suche.jsf) (Gericht Leipzig, Aktenzeichen eingeben):
  - Energiekonzepte Deutschland GmbH: 401 IN 2082/26
  - AMPERE German Electric Innovation GmbH: 401 IN 2085/26
  - EKD Montage GmbH: 401 IN 2100/26
  - Energiekonzepte Deutschland Holding GmbH: 401 IN 2101/26
  - Energiekonzepte Deutschland Investorenholding GmbH: 401 IN 2107/26
  - Energiekonzepte Deutschland PV-Montage GmbH: 401 IN 2110/26
  - ES Energiesysteme GmbH: 401 IN 2111/26
- Damit sind alle sieben Gesellschaften amtlich veröffentlicht, die laut [Handelsblatt](https://www.handelsblatt.com/unternehmen/energie/solarenergie-solarspezialist-energiekonzepte-deutschland-meldet-insolvenz-an/100258988.html) betroffen sein sollen (Stand 6. Oktober 2026).
- Laut EKD läuft der Geschäftsbetrieb uneingeschränkt weiter, Anlaufstelle für Kunden bleibt der Kundenservice ([pv magazine](https://www.pv-magazine.de/2026/10/02/energiekonzepte-deutschland-stellt-insolvenzantrag/)).
- Die App „Ampere.IQ“ funktioniert nur über Server von EKD. Wie es damit weitergeht, ist offen. Sollte das Insolvenzverfahren dazu führen, dass diese Server abgeschaltet werden, läuft OpenAmpere einfach weiter: Es spricht direkt im Heimnetz mit dem Wechselrichter und braucht keinen Server von EKD.
- OpenAmpere entstand als lokale Alternative von Betroffenen für Betroffene.

**Auch für Besitzer einer RCT-Power-Anlage:**
- Die RCT Power GmbH aus Konstanz, Hersteller der Power Storage DC, Power Storage AC und Power Inverter, ist ebenfalls insolvent. Amtliche Bekanntmachung vom 15.09.2026 unter [insolvenzbekanntmachungen.de](https://neu.insolvenzbekanntmachungen.de/ap/suche.jsf) (Gericht Konstanz, Aktenzeichen eingeben):
  - RCT Power GmbH, Konstanz (Handelsregister Freiburg im Breisgau, HRB 713720): K 42 IN 457/26
- Die Anlagen laufen weiter, wie es mit Service, RCT-App und Portal weitergeht, ist offen ([pv magazine](https://www.pv-magazine.de/2026/09/16/speicheranbieter-rct-power-meldet-insolvenz-an/)).
- OpenAmpere zeigt die Werte eines RCT-Wechselrichters direkt im Heimnetz an, über das Protokoll der RCT-App und ohne Server von RCT (nur Anzeige). Was wir über die Geräte wissen: [docs/devices/rct/power-storage.md](docs/devices/rct/power-storage.md).

**Warum es mit EKD-Anlagen funktioniert:** OpenAmpere spricht direkt mit den verbauten Wechselrichtern. Die von EKD als „Ampere.StoragePro E3“ vertriebenen Speicher basieren auf der FoxESS-H3-Serie, die älteren „Ampere.StoragePro“ auf SAJ H2/HS2. OpenAmpere funktioniert genauso mit diesen Geräten aus anderen Quellen.

**Keine Verbindung zu EKD, RCT Power oder den Herstellern:** OpenAmpere ist ein unabhängiges, inoffizielles Community-Projekt. Es steht in keinerlei Verbindung zur Energiekonzepte Deutschland GmbH, zur RCT Power GmbH, zu deren Insolvenzverwaltungen, zu FoxESS, SAJ oder Kiwigrid. Es wurde von ihnen weder beauftragt noch autorisiert oder unterstützt.

**Keine Verbindung zu Home Assistant:** OpenAmpere, seine Home-Assistant-Integration und seine Home-Assistant-App haben nichts mit Home Assistant, der Open Home Foundation oder Nabu Casa zu tun. Sie nutzen nur die öffentlichen Schnittstellen von Home Assistant.

**Marken:** „AMPERE“, „Ampere.IQ“, „Ampere.StoragePro“ sowie alle weiteren genannten Produkt- und Firmennamen sind Marken oder Bezeichnungen ihrer jeweiligen Inhaber. Alle Rechte daran liegen selbstverständlich bei diesen. Sie werden hier ausschließlich genannt, um zu beschreiben, mit welchen Geräten OpenAmpere zusammenarbeitet. Der Projektname bezieht sich auf die physikalische Einheit Ampere.

**Kein fremder Code:** OpenAmpere enthält keinen Code, keine Grafiken und keine Texte der Ampere.IQ-App. Der Cloud-Import nutzt ausschließlich die Kunden-API, die EKD für Kunden unter developer.ekd-solar.de beschrieben hat, mit dem persönlichen Schlüssel aus der App des jeweiligen Nutzers.

**Nutzung auf eigene Verantwortung:** OpenAmpere ist ein kostenloses Gemeinschaftsprojekt ohne Gewähr. Es ersetzt keinen Elektrofachbetrieb. Steuerfunktionen sind ab Werk ausgeschaltet. Wer Einstellungen am Wechselrichter ändert, insbesondere die Einspeisebegrenzung, ist selbst für die Einhaltung der Netzanschlussbedingungen verantwortlich. Ungeeignete Einstellungen können den Speicher belasten und Garantie- oder Gewährleistungsansprüche gegenüber Hersteller, Händler oder Insolvenzverwalter gefährden. Notiere die bisherigen Werte, bevor du etwas änderst. Die Hinweise in der App sind keine Rechtsberatung.

## Mitmachen

Fehler, Gerätediagnosen und Ideen sind willkommen – auch ohne Programmierkenntnisse. Erst ein Issue, dann der Pull Request; Details (englisch) in [CONTRIBUTING.md](CONTRIBUTING.md).

## Sterne im Verlauf

<a href="https://www.star-history.com/?repos=gr33ndev%2Fopenampere&amp;type=date&amp;legend=top-left">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=gr33ndev%2Fopenampere&amp;type=date&amp;theme=dark&amp;legend=top-left">
    <img src="https://api.star-history.com/svg?repos=gr33ndev%2Fopenampere&amp;type=date&amp;legend=top-left" width="600" alt="Diagramm der GitHub-Sterne des Projekts im Verlauf">
  </picture>
</a>

## Lizenz

[MIT](LICENSE). Hinweise zu verwendeten Quellen und Marken stehen in [NOTICE](NOTICE), die Lizenzen aller mitgelieferten Open-Source-Komponenten in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md). Diese Datei wird mit `scripts/third_party_licenses.py` erzeugt. Bitte neu erzeugen, wenn sich Abhängigkeiten ändern.
