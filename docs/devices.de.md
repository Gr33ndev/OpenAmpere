English: [devices.md](devices.md)

# Unterstützte Geräte

Mit welchen Geräten OpenAmpere funktioniert, was es ausliest und steuert und was schon an einer echten Anlage
bestätigt ist. Hier steht nur, was der Programmcode, die [Geräteseiten](devices/README.md) (englisch) und die Issues belegen.

**So liest du diese Seite:**

- **Bestätigt** heißt: Jemand hat es an seiner eigenen Anlage geprüft und im Issue festgehalten. Die Seite des
  Geräts nennt das Issue.
- **Noch nicht bestätigt** heißt: Die Unterstützung beruht auf Unterlagen aus der Community oder der
  Schnittstellenbeschreibung des Herstellers und ist mit Tests und dem Simulator geprüft, aber noch niemand hat sie
  von einer echten Anlage gemeldet. Gut möglich, dass alles klappt. Sag uns gern Bescheid, siehe
  [unten](#dein-gerät-fehlt-oder-verhält-sich-anders).
- Die Steuerung ist bei jedem Wechselrichter **ab Werk aus** („Nur ansehen“). Unter **Mehr → Steuerung und Protokoll**
  stellst du sie auf „Testen“ oder „Aktiv“.

## An echter Anlage bestätigt

Die Belege stehen auf der Seite des Geräts. Unter welchem Namen EKD die Geräte verkauft hat: [Verkaufsnamen und Modelle](devices/topics/names.md) (englisch).

<!-- generated:confirmed from docs/devices/support.json by scripts/device-support.mjs; edit it there -->

| Gerät | An echter Anlage bestätigt? |
|---|---|
| [FoxESS H3, neuere Firmware](devices/foxess/h3.md) | ✅ Anzeige und Steuerung bestätigt |
| [FoxESS H3, ältere Firmware / H3 Smart / H3 Pro](devices/foxess/h3.md) | Noch nicht bestätigt |
| [SAJ H2 / HS2](devices/saj/h2-family.md) | ✅ Anzeige bestätigt und im Alltag im Einsatz an einem „3P-X E2“ (ältere „Ampere.StoragePro“); von der Steuerung bisher die Notstrom-Reserve (wird übernommen und eingehalten) und das Laden aus dem Netz bestätigt; H2, HS2 und AS2 noch nicht bestätigt |
| [Solarmax MAX.STORAGE („AMPERE.Storage“)](devices/solarmax/max-storage.md) | Anzeige bestätigt (Erkennung, Live-Werte, Netzrichtung); Richtung der Batterie aus einem Bericht abgeleitet |
| [M-TEC Energy-Butler GEN3](devices/mtec/energy-butler.md) | Erkennung, Anzeige und Vorzeichen bestätigt (in der Home-Assistant-App) |
| [Senec.Home V3 / V2.1](devices/senec/home-v3.md) | Noch nicht bestätigt |
| [Enphase IQ Gateway mit IQ Battery](devices/enphase/iq-gateway.md) | Noch nicht bestätigt |
| [RCT Power Storage DC / AC, Power Inverter](devices/rct/power-storage.md) | Noch nicht bestätigt |
| [Heizstab, Wärmepumpe (SG-Ready)](devices/topics/consumers.md) | Noch nicht bestätigt |
| [Wärmepumpe oder anderes Gerät mit Shelly-Energiezähler](devices/shelly/energy-meter.md) | ✅ Anzeige an einem Pro 3EM (dreiphasig) und an zwei 3EM der 1. Generation bestätigt; andere Modelle noch nicht bestätigt |
| [Heizstab my-PV AC ELWA-E, AC ELWA 2, AC THOR](devices/mypv/elwa.md) | ✅ Anzeige sowie Ein- und Ausschalten an einem AC ELWA 2 bestätigt; Steuerung nach Solarüberschuss noch nicht bestätigt |
| [FoxESS AC EV Charger („Ampere.ChargePro“)](devices/foxess/ac-charger.md) | ✅ Anzeige an zwei Wallboxen von EKD-Anlagen bestätigt, an einer auch beim Laden; Umstellen der Betriebsart bestätigt; Steuerung des Ladens noch nicht bestätigt |
| [Weidmüller AC SMART („AMPERE.Charge“)](devices/weidmueller/ac-smart.md) | ✅ Anzeige an einer „AMPERE.Charge“ im Stillstand und beim dreiphasigen Laden bestätigt |
| [go-e Charger](devices/goe/charger.md) | Bestätigt: wird gefunden und beim Laden angezeigt |
| [Mobile dé-Wallbox (Tuya-WLAN)](devices/tuya/de-portable.md) | ✅ Anzeige bestätigt; Steuerung noch nicht bestätigt |
| [Wallbox über evcc](devices/topics/wallboxes.md) | Noch nicht bestätigt |
| [Autos des Volkswagen-Konzerns (Volkswagen, Audi, Škoda, SEAT, CUPRA)](devices/cars/vw-eu-data-act.md) | Noch nicht bestätigt |
| [Autos von BMW und MINI](devices/cars/bmw-cardata.md) | Noch nicht bestätigt |

<!-- /generated:confirmed -->

## Wechselrichter und Speicher

Alle Wechselrichter werden über Modbus TCP verbunden, Standard ist Port 502. Die Einrichtung erkennt das Gerät
automatisch und liest dabei nur. Reihenfolge: FoxESS auf Geräteadresse 247, danach SAJ auf 1 und 2, danach Solarmax auf 1, danach M-TEC auf 252, 255 und 247.

| Gerät / Modell | Registerkarte / Erkennung (Geräteadresse) | Anzeige | Steuerung | Hinweise |
|---|---|---|---|---|
| FoxESS H3, neuere Firmware | `foxess_h3_new`; gewählt, wenn die Energiezähler ab 39601 antworten (Adresse 247) | Ja | Ja: Betriebsart, Notstrom-Reserve und Grenzen, Fernsteuerung für Laden aus dem Netz, Einspeisebegrenzung | Der [E3](devices/topics/names.md) mit 12 kW nutzt diese Registerkarte (#733); welche der 22-kW-Typ nutzt, ist in [h3.md](devices/foxess/h3.md) noch offen. #11 hat die neue Registerkarte an einem H3 bestätigt; im Formular steht H3, H3 Smart, H3 Pro und E3 zur Auswahl, das genaue Modell ist also nicht genannt. Die Einspeisebegrenzung (46616) stammt aus Community-Unterlagen zum H3 Smart; an einer echten Anlage mit der neuen Registerkarte ist sie bestätigt (#196). Einen zweiten PV-Wechselrichter, den „Zähler 2“ misst (38901, 38914), kann OpenAmpere unter „Meine Anlage“ mitzählen (#635). |
| FoxESS H3, ältere Firmware | `foxess_h3_legacy`; gewählt, wenn die neue Registerkarte nicht antwortet, die Zähler ab 32000 aber schon (Adresse 247) | Ja | Ja: Betriebsart, Notstrom-Reserve und Grenzen, Fernsteuerung für Laden aus dem Netz. Keine Einspeisebegrenzung (kein bekanntes Register) | Die Speicher-Gesundheit (SoH, 31090) gibt es erst ab Firmware 1.80. Der Hausverbrauch ist die Summe der drei Phasen (kein Gesamtregister). |
| FoxESS H3 Smart (Modellname `H3-…-Smart` oder `H3-…-M`) | `foxess_h3_new` (Adresse 247) | Ja | Ja, wie oben | Die Register der Einspeisebegrenzung stammen aus Community-Unterlagen zu diesem Modell. |
| FoxESS H3 Pro (Modellname `H3-Pro-…` oder `P3-Pro-…`) | `foxess_h3_new` (Adresse 247) | Ja | Ja, wie oben | |
| SAJ H2 (Typcode 0x005A, 0x005B), SAJ HS2 (0x005C, 0x005D), „3P-X E2“ (0x005E, dreiphasig) | `saj_h2`; Kennungsblock 0x8F00 und eine Plausibilitätsprüfung von Betriebsart und Ladestand (Adresse 1 oder 2, beide werden probiert) | Ja | Ja: Speicher-Einstellungen (nur Eigenverbrauch und Backup, mit der Reserve im Backup-Modus), Einspeisebegrenzung, Laden aus dem Netz über ein Ladezeitfenster (#377) | Register für die Steuerung aus dem H2-Protokoll von SAJ, so auch genutzt von home-assistant-saj-h2-modbus und evcc. SAJ hat keine Fernsteuerung, die von selbst endet: Laden aus dem Netz nutzt ein kurzes Ladezeitfenster, das OpenAmpere verlängert (siehe [h2-family.md](devices/saj/h2-family.md)). Noch zu prüfen: die Vorzeichen von Speicher- und Netzleistung und ob der PV-Zähler alle MPP-Tracker erfasst. Manchen Firmware-Ständen fehlen die summierten Netzzähler (0x4167); dann nimmt OpenAmpere die Zähler von L1. Einen zweiten PV-Wechselrichter, den „Meter B“ misst (0x40A3), kann OpenAmpere unter „Meine Anlage“ mitzählen (#419). Lässt sich die Nennleistung, die der Wechselrichter meldet, nicht an seinem Typ prüfen (sie liegt außerhalb seiner Leistungsklasse, oder er hat keine, wie 0x005E), ändert OpenAmpere die Einspeisebegrenzung erst, wenn du die Nennleistung vom Typenschild in der App bestätigt hast (#492). Bei manchen Anlagen hält die bisherige IQ-Box die Modbus-Verbindung belegt, solange sie im Netzwerk ist; OpenAmpere kann sich dann erst wenige Minuten, nachdem sie vom Netzwerk getrennt ist, verbinden, und welche Meldung es bis dahin zeigt, ist nicht bekannt (#469). Bei einem anderen 0x005E konnte OpenAmpere den Wechselrichter lesen, während die Box verbunden blieb (#576). An einem 0x005E kamen Befehle der EKD-App auch über das Kommunikationsmodul des Wechselrichters an; die Box allein zu sperren verhinderte das Zurücksetzen dort nicht (siehe [iq-box.md](devices/topics/iq-box.md), [Diskussion #763](https://github.com/Gr33ndev/OpenAmpere/discussions/763)). |
| SAJ AS2 (Typcode 0x0055, 0x0056) und andere Codes aus dem SAJ-Bereich 0x0050–0x006F | `saj_h2`, wie oben. Unbekannte Codes aus diesem Bereich werden mit einer Warnung im Protokoll angenommen | Ja | Nein | Wird mit derselben Registerkarte wie H2 und HS2 gelesen. |
| Solarmax MAX.STORAGE, MAX.STORAGE Ultimate | `solarmax_max_storage`; Eingangsregister 100–126 (FC04) mit einer Plausibilitätsprüfung von Firmware, Gerätezustand, Nennleistung und Ladestand (Adresse 1) | Ja: PV, Speicher, Haus, Netz, Ladestand; Energiezähler mit „Connectivity+“, sonst rechnet OpenAmpere die Energie aus den Leistungen | Nein | Nach der Registerliste von Solarmax gebaut (#519). 32-Bit-Werte mit dem niederwertigen Wort zuerst; Solarmax zählt Laden und Einspeisen positiv, der Treiber dreht beides um. Ohne „Connectivity+“ entsteht der Energieverlauf aus den aufsummierten Leistungen (#636). Das Gerät nimmt nur eine Modbus-TCP-Verbindung an: Andere Programme, die mitlesen (z. B. evcc), vorher abschalten. OpenAmpere schreibt nie: EKD hat die Speicherfunktion 2025 aus der Ferne abgeschaltet. Einzelheiten auf der [Geräteseite](devices/solarmax/max-storage.md) (Englisch). |
| Senec.Home V3 (hybrid, hybrid duo, auch LFP), V2.1 | `senec_lala`: die Weboberfläche `lala.cgi` im Heimnetz (HTTPS mit selbst ausgestelltem Zertifikat, sonst HTTP; kein Modbus). Wird nicht automatisch erkannt: beim Einrichten auswählen | Ja: PV, Speicher, Haus, Netz, Ladestand; keine Energiezähler | Nein | Nach offenen Projekten gebaut (#521). Höchstens alle 30 s abgefragt. Einzelheiten auf der [Geräteseite](devices/senec/home-v3.md) (Englisch). |
| Enphase IQ Gateway mit IQ Batteries | `enphase_local`: die lokale HTTPS-Schnittstelle des Gateways mit einem Zugangs-Token aus dem Enphase-Konto (ein Jahr gültig; kein Modbus). Wird nicht automatisch erkannt: beim Einrichten mit dem Token auswählen | Ja: PV, Speicher, Ladestand; Netz und Haus mit Verbrauchswandlern; keine Energiezähler | Nein | Nach dem Tech Brief von Enphase, pyenphase und evcc gebaut (#522). Höchstens alle 15 s abgefragt. Einzelheiten auf der [Geräteseite](devices/enphase/iq-gateway.md) (Englisch). |
| RCT Power Storage DC, Storage AC, Power Inverter | `rct_serial`: das eigene Protokoll von RCT auf TCP-Port 8899, das auch die RCT-App nutzt (kein Modbus TCP). Wird nicht automatisch erkannt: beim Einrichten auswählen | Ja: PV (2 Eingänge), Speicher, Haus, Netz, Ladestand und Zustand, Energiezähler | Nein | Nach der Protokollbeschreibung von RCT gebaut (#646). Gelesen wird nur der Wechselrichter unter der Adresse, nicht weitere Geräte einer Anlage dahinter. Einzelheiten auf der [Geräteseite](devices/rct/power-storage.md) (Englisch). |
| M-TEC Energy-Butler GEN3 | `mtec_gen3`; Seriennummer, Betriebszustand und Ladestand (Adressen 252, 255, 247; erst Modbus TCP, dann RTU-Rahmen über TCP). Port 502, bei älterer Firmware des Moduls 5743 | Ja: PV (2 Eingänge), Speicher, Haus, Netz, Ladestand und Zustand, Energiezähler | Nein | Nach dem Registerdokument von M-TEC und MTECmqtt gebaut (#520). Das Modul nimmt nur eine Modbus-Verbindung an: Andere Programme, die mitlesen (z. B. die Modbus-Integration von Home Assistant), vorher abschalten. Einzelheiten auf der [Geräteseite](devices/mtec/energy-butler.md) (Englisch). |

Mehr zur FoxESS-H3-Familie:

- **Der Modellname ist nur ein Hinweis.** OpenAmpere prüft immer, welche Registerkarte wirklich antwortet, und nimmt
  bevorzugt die neuere. Ob die Messwerte als Input-Register (FC04) oder Holding-Register (FC03) gelesen werden, erkennt
  OpenAmpere ebenfalls selbst, weil die Quellen sich da widersprechen.
- Liegt die Erkennung falsch, kannst du Registerkarte und Leseverfahren unter **Mehr → Verbindung → Für Experten**
  selbst wählen.
- **Sehr wenige Modbus-TCP-Verbindungen gleichzeitig** (#311): Belegen andere
  Programme oder die bisherige IQ-Box alle, nimmt der Wechselrichter die Verbindung von OpenAmpere an und schließt
  sie sofort. OpenAmpere meldet das als „gerade belegt“. Abhilfe steht in der [README](../README.de.md) unter „Der Wechselrichter lässt gerade keine weitere
  Verbindung zu“.
- **Die bisherige Smartbox kann Einstellungen zurücksetzen,** weil sie ihre Sollwerte aus der Cloud holt. In #25 hat
  ein Nutzer der Smartbox den Internetzugang gesperrt; danach blieben seine Änderungen an der Notstrom-Reserve und das
  preisbasierte Laden aus dem Netz bestehen. Mehr dazu im Abschnitt „Die bisherige Smartbox setzt Einstellungen
  zurück“ der [README](../README.de.md).
- **Die Untergrenze im Notstrombetrieb darf 0 % sein** (#69). Ob jedes Gerät und jede Firmware 0 % annimmt, ist noch
  nicht bestätigt.
- **Die Notstrom-Reserve darf unter 10 % liegen, aber nur nach einer Warnung** (#313), die bei jedem Setzen unter
  10 % erscheint. Solange sie unter 10 % steht, zeigt die App eine Warnung. An einer echten Anlage (FoxESS H3) hat der
  Wechselrichter einen Wert unter 10 % angenommen und behalten. Andere Apps (Home Assistant) bleiben bei mindestens
  10 %.
- **Stromausfall-Erkennung:** OpenAmpere nutzt Bit 0 von Register 39065. In #89 war das Bit in einer einzelnen
  Messung gesetzt, während die Anlage ins Netz einspeiste. Seitdem braucht OpenAmpere zwei Messungen hintereinander
  und ignoriert das Bit, solange der Netzzähler Bezug oder Einspeisung misst. In #93 wurde ein absichtlich
  ausgeschalteter Wechselrichter als Stromausfall gezählt.
- **Temperaturen:** Register 39141 (Wechselrichter) zählt in 0,1 °C, abgeglichen mit einer zweiten Anzeige (#11).
  Die „Speicher“-Temperatur aus 37611 ist die Temperatur der BMS-Elektronik, nicht der Zellen (#16).

Register, Verhalten und Quellen je Gerät: [docs/devices/](devices/README.md) (englisch) und [NOTICE](../NOTICE).

## Heizstäbe

| Gerät / Modell | Verbindung | Anzeige | Steuerung | Hinweise |
|---|---|---|---|---|
| my-PV AC ELWA-E, AC ELWA 2, AC THOR | Modbus TCP, Port 502, Geräteadresse 1 | Leistungsvorgabe (1000), Wassertemperatur (1001), Zieltemperatur (1002), Status (1003), zweiter Fühler eines AC ELWA 2 (1030) | Nur die Leistungsvorgabe (Register 1000), stufenlos nach Solarüberschuss, wahlweise auch mit günstigem Netzstrom | In der Weboberfläche des Heizstabs die Ansteuerung auf „Modbus TCP“ stellen und die Zeitüberschreitung etwas länger als den Takt von OpenAmpere wählen; ohne neuen Wert schaltet der Heizstab ab. OpenAmpere schreibt kein anderes Register, weil der Hersteller darum bittet, andere nicht häufig zu schreiben. Ein- und Ausschalten an einem AC ELWA 2 bestätigt; Steuerung nach Solarüberschuss nur mit einem Simulator getestet. |

## Relais und geschaltete Geräte

Für Heizstäbe ohne Modbus, Wärmepumpen und andere Verbraucher. Diese Geräte werden nur ein- oder ausgeschaltet,
mit Mindestlaufzeit und Mindestpause. Ihre Leistung liest OpenAmpere nicht aus, es rechnet mit der Leistung, die du
einträgst.

| Gerät | So schaltet OpenAmpere | Hinweise |
|---|---|---|
| Shelly-Relais der 1. Generation | `http://<Adresse>/relay/<Kanal>?turn=on` bzw. `off` | Kanal wählbar. |
| Shelly ab der 2. Generation | `http://<Adresse>/rpc/Switch.Set?id=<Kanal>&on=true` bzw. `false` | Kanal wählbar. |
| Beliebiges Gerät mit Web-Adressen | Eine Adresse zum Einschalten, eine zum Ausschalten (http oder https) | Jedes Gerät im Heimnetz, das sich über den Aufruf einer Adresse schalten lässt. |
| Wärmepumpe mit SG-Ready-Eingang | Über eines der Relais oben, das den SG-Ready-Kontakt schaltet | OpenAmpere schaltet nur das Relais; was die Wärmepumpe mit dem Signal macht, stellst du an der Wärmepumpe ein. |

**Ein Relais, das OpenAmpere eingeschaltet hat, bleibt an, solange OpenAmpere gestoppt oder deinstalliert ist.** Beim
Beenden setzt OpenAmpere nur regelbare Geräte (wie die Heizstäbe oben) auf 0 W. OpenAmpere gibt Relais keine Zeitbegrenzung mit:
Sie bleiben, wie sie sind, bis OpenAmpere wieder läuft und sie nach Bedarf schaltet. Bevor du OpenAmpere stoppst oder
deinstallierst, stelle diese Geräte auf der Seite **Geräte** auf **Aus**.

## Energiezähler vor einem Gerät

Für eine Wärmepumpe oder ein anderes großes Gerät mit eigenem Zähler in der Zuleitung (#751). OpenAmpere liest den
Zähler nur aus und zeigt das Gerät einzeln im Energiefluss, im Tab „Geräte“ und in der Auswertung. Es bleibt Teil des
Hausverbrauchs und wird nicht doppelt gezählt. Einrichten unter **Mehr → Verbindung → Strommessung einzelner Geräte**.

| Gerät | So liest OpenAmpere es | Hinweise |
|---|---|---|
| Shelly Pro 3EM, 3EM-63 Gen3 (dreiphasig) | `http://<Adresse>/rpc/EM.GetStatus?id=<ID>`, `total_act_power` | Nur lesen, wird nie geschaltet. Details: [devices/shelly/energy-meter.md](devices/shelly/energy-meter.md). |
| Shelly Pro EM, EM Gen3, Pro 3EM (einphasig) | `http://<Adresse>/rpc/EM1.GetStatus?id=<Kanal>`, `act_power` | Kanal wählbar. |
| Shelly 3EM (1. Generation) | `http://<Adresse>/status`, `total_power` | Summe der drei Phasen. Messart unter „Erweitert“ wählen (#778). |
| Shelly 3EM oder EM (1. Generation), ein Kanal | `http://<Adresse>/emeter/<Kanal>`, `power` | Kanal wählbar, Messart unter „Erweitert“ (#778). |

## Wallboxen

| Gerät | Verbindung | Anzeige | Steuerung | Hinweise |
|---|---|---|---|---|
| Wallboxen und Fahrzeuge, die [evcc](https://evcc.io) unterstützt | REST-Schnittstelle von evcc; evcc bekommt Netz-, Solar- und Speicherwerte von OpenAmpere (`/api/evcc/site`) | Ladepunkte, Ladeleistung, Ladevorgänge; Ladestand und Reichweite, wenn das Auto in evcc eingerichtet ist | Lademodus, Ladeziel, Mindestladung, Ladeplan, Vorrang Hausspeicher | Welche Wallboxen gehen, entscheidet evcc, siehe [evcc-Dokumentation](https://docs.evcc.io). Einrichtung: [evcc.de.md](evcc.de.md). |
| Mobile 11-kW-Wallbox von „dé“ (Tuya-WLAN) | Lokales Tuya-Protokoll 3.5 im Heimnetz (TCP 6668); braucht den Local Key des Geräts von der Tuya-Entwicklerplattform, danach keine Cloud | Zustand, Ladeleistung, Strom je Phase, eingestellter Ladestrom, Energie des Ladevorgangs | Lademodus (von Hand, Aus, Solar, Min + Solar, Sofort), Ladestrom in den Stufen der Wallbox; mehrere Wallboxen | Ohne evcc. Oft ausgesteckt: wird als nicht erreichbar gezeigt und verbindet sich von selbst wieder. Einrichtung: [wallbox-direct.de.md](wallbox-direct.de.md). Details (englisch): [devices/tuya/de-portable.md](devices/tuya/de-portable.md). |
| FoxESS AC EV Charger | Modbus TCP im Heimnetz (Port 502, Geräteadresse 1), nur lesend außer dem Betriebsmodus und, mit echter Steuerung, Ladestrom und Start/Stopp; je Abfrage eine kurze Verbindung | Zustand, Ladeleistung, Strom je Phase, höchster Ladestrom, wie sie Ladevorgänge startet | ihr Betriebsmodus auf Wunsch (z. B. zum Entsperren, #464); das Laden nur als Test nach Zustimmung (#465): Start, Stopp, Ladestrom, 1/3 Phasen (#478) | Ohne evcc, nie zusammen mit evcc. Bei Anlagen von EKD muss die bisherige Smartbox vom Netzwerk (LAN-Kabel gezogen) oder vom Strom getrennt bleiben. Einrichtung: [wallbox-direct.de.md](wallbox-direct.de.md). Details (englisch): [devices/foxess/ac-charger.md](devices/foxess/ac-charger.md). |
| Weidmüller AC SMART | Modbus TCP im Heimnetz (Port 502, Geräteadresse 255), eine kurze Verbindung je Abfrage; die Wallbox nimmt nur einen Modbus-Client an | Zustand, Ladeleistung, Strom und Spannung je Phase, Energie und Dauer des Ladevorgangs, Stromgrenzen, Firmware | Nein (nur die Betriebsart „manuell“); auf Wunsch die gespeicherte Stromgrenze und ein Neustart (#671) | Nach dem öffentlichen Registerdokument von Weidmüller gebaut (#523). Werte mit 4 Byte mit dem niederwertigen Wort zuerst. Solange evcc oder die bisherige Smartbox die Modbus-Verbindung hält, kann OpenAmpere sie nicht lesen. Einzelheiten auf der [Geräteseite](devices/weidmueller/ac-smart.md) (Englisch). |
| go-e Charger | Seine lokale HTTP API im Heimnetz (Port 80, ohne Anmeldung), in der go-e App einzuschalten: API v2, bei älterer Hardware API v1; nur GET-Anfragen nach dem Zustand | Zustand, Ladeleistung, Strom und Spannung je Phase, Energie und (API v2) Dauer des Ladevorgangs, angebotener und höchster Strom, Firmware | Nein (nur die Betriebsart „manuell“) | Nach den öffentlichen API-Beschreibungen von go-e gebaut (#597). Die Suche in der Einrichtung findet ihn, auch in der Home-Assistant-App. Einzelheiten auf der [Geräteseite](devices/goe/charger.md) (Englisch). |

## Autos

| Auto | Verbindung | Anzeige | Steuerung | Hinweise |
|---|---|---|---|---|
| Volkswagen, Audi, Škoda, SEAT, CUPRA | EU-Data-Act-Portal des Volkswagen-Konzerns mit dem Konto der Marke (Cloud, freiwillig); muss einmal im Browser eingerichtet werden | Ladestand, Reichweite, Kilometerstand, eingesteckt und lädt, alle 15 Minuten und mindestens 15 Minuten alt; Ladevorgänge an einer Wallbox, die OpenAmpere steuert | keine (nur lesen) | Einrichtung: [car.de.md](car.de.md). Details (englisch): [devices/cars/vw-eu-data-act.md](devices/cars/vw-eu-data-act.md). |
| BMW, MINI | BMW CarData mit dem Konto der Marke (Cloud, freiwillig); eine Client-ID aus dem Portal der Marke und eine einmal im Browser bestätigte Anmeldung, kein Passwort; nur für den Hauptnutzer des Autos | Ladestand, Reichweite, Kilometerstand, eingesteckt und lädt, Ladeziel, etwa alle 40 Minuten (BMW erlaubt 50 Abfragen am Tag je Konto), nur so frisch wie die letzte Meldung des Autos; Ladevorgänge an einer Wallbox, die OpenAmpere steuert | keine (nur lesen) | Noch nicht mit einem echten Auto bestätigt. Einrichtung: [car.de.md](car.de.md#bmw-und-mini). Details (englisch): [devices/cars/bmw-cardata.md](devices/cars/bmw-cardata.md). |

## Dein Gerät fehlt oder verhält sich anders?

1. Öffne in der App **Mehr → Diagnose → Diagnose starten**. Die Diagnose liest nur und ändert nichts.
2. Tippe auf **Bericht kopieren** und füge den Bericht in das
   [Formular für Geräteberichte](https://github.com/Gr33ndev/OpenAmpere/issues/new?template=device_report.yml) ein.
   Bitte IP-Adressen, Passwörter und API-Schlüssel entfernen. Du kannst gern auf Deutsch schreiben.

Jeder Bericht hilft, eine Zeile von „noch nicht bestätigt“ auf „bestätigt“ zu bringen.
