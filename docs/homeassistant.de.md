# Home Assistant

English: [homeassistant.md](homeassistant.md)

Mit der Integration **OpenAmpere** für Home Assistant siehst du Leistung, Energie, Ladestand und Zustand deiner
Anlage in Home Assistant, auch im Energie-Dashboard. Wenn du es erlaubst, kannst du den Speicher von dort aus
steuern, etwa in Automationen.

> **Wichtig: Erst OpenAmpere installieren.** Die Integration ist nur die Verbindung zu einem laufenden OpenAmpere,
> sie ersetzt es nicht. OpenAmpere läuft auf einem Rechner im Heimnetz (z. B. einem Raspberry Pi) und spricht als
> einziges Programm mit dem Wechselrichter. Home Assistant spricht nur mit OpenAmpere.
> → [Installation von OpenAmpere](../README.de.md#installation)

```
Home Assistant ──(HTTPS, Zugang)──▶ OpenAmpere ──(Modbus)──▶ Wechselrichter
```

Warum nicht direkt per Modbus? Der FoxESS erlaubt nur wenige Modbus-Verbindungen gleichzeitig. Zwei Programme am
Wechselrichter behindern sich gegenseitig und überschreiben sich die Einstellungen. Über OpenAmpere gibt es nur
eine Verbindung, und jeder Befehl aus Home Assistant durchläuft dieselben Prüfungen wie in der App.

## Installation

1. **OpenAmpere installieren und einrichten**, siehe [README](../README.de.md#installation). Der Wechselrichter muss in
   OpenAmpere verbunden sein.

   **Mit der [Home-Assistant-App](homeassistant-app.de.md) (Weg 2) fallen Schritt 2 und 3 weg:** Die App installiert
   die Integration selbst, HACS brauchst du nicht. Wenn Home Assistant darum bittet, einmal neu starten. Danach steht
   unter **Einstellungen → Geräte & Dienste** **Entdeckt: OpenAmpere**; bestätigen und koppeln wie in Schritt 4, ohne
   eine Adresse einzugeben.
2. **Eigenständig (Weg 1) oder Android-Tablet (Weg 3): Integration über HACS installieren.** Mit dem Button öffnet
   sich das Repository direkt in deinem Home Assistant:

   [![In HACS öffnen](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Gr33ndev&repository=OpenAmpere&category=integration)

   Von Hand: HACS → ⋮ → Benutzerdefinierte Repositories → `https://github.com/Gr33ndev/OpenAmpere`, Typ
   „Integration“ → OpenAmpere herunterladen → Home Assistant neu starten.
3. **Integration hinzufügen:** Einstellungen → Geräte & Dienste → Integration hinzufügen → OpenAmpere.

   [![Integration hinzufügen](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=openampere)

4. **Verbinden**, auf einem von zwei Wegen:

   **Koppeln (empfohlen):**
   - Adresse von OpenAmpere eingeben, z. B. `192.168.178.20`, ohne `http://` und ohne `:8080`. HTTPS-Port ist
     `8443`, das Installations-Script nennt ihn am Ende.
   - Home Assistant zeigt einen 6-stelligen Code. In OpenAmpere unter **Mehr → Verbundene Apps** erscheint die
     Anfrage mit einem Code.
   - Nur wenn beide Codes **gleich** sind: Berechtigung wählen und „Code stimmt – erlauben“ tippen. Fertig.

   **Verbindungscode:**
   - In OpenAmpere unter **Mehr → Verbundene Apps** einen Zugang erstellen und den Verbindungscode kopieren.
   - In Home Assistant „Verbindungscode einfügen“ wählen und den Code einfügen. Die Adresse ist im Code enthalten.
     Nur wenn Home Assistant OpenAmpere unter einer anderen Adresse erreicht als dein Browser, trägst du sie
     zusätzlich ein.

## Was du in Home Assistant bekommst

**Live per Push**, so schnell wie OpenAmpere den Wechselrichter abfragt (Standard alle 10 Sekunden):

| Entität | Hinweis |
|---|---|
| PV-Leistung, Hausverbrauch, Netzleistung, Speicherleistung | Netz: + Bezug, − Einspeisung. Speicher: + Entladen, − Laden |
| Leistung je Modulfeld | Namen wie in OpenAmpere, ausgeblendete Felder fehlen |
| Zweiter Wechselrichter: Leistung und Erzeugung | Nur wenn OpenAmpere einen zweiten PV-Wechselrichter mitzählt (SAJ „Meter B“, FoxESS „Zähler 2“, unter Mehr → Meine Anlage → Modulfelder benennen), mit seinem Namen. Er hat keinen eigenen Zähler: Die Erzeugung rechnet OpenAmpere aus seiner Leistung. Die PV-Leistung oben enthält ihn, die PV-Erzeugung (der Zähler des Wechselrichters) nicht. |
| Pro Wechselrichter: PV-Leistung, Speicherleistung, Ladestand | Nur mit mehr als einem Wechselrichter (**Mehr → Verbindung → Weitere Wechselrichter**): eine Gerätekarte pro Wechselrichter, mit seinem Namen aus OpenAmpere („Wechselrichter 2“ ohne Namen). Die Werte oben sind dann die Summen aller Wechselrichter. Solange ein Wechselrichter keine aktuellen Werte liefert, sind seine Werte „nicht verfügbar“. Ein neuer oder umbenannter Wechselrichter erscheint von selbst; die Karte eines entfernten verschwindet mit seinem Verlauf. |
| PV-Erzeugung, Verbrauch, Netzbezug, Einspeisung, Speicher geladen/entladen | Gesamtzähler in kWh, **passend fürs Energie-Dashboard**. Den Verbrauch rechnet OpenAmpere aus den anderen Zählern aus, wie in der App. |
| Verbrauchszähler des Wechselrichters | Ausgeblendet. Der eigene Zähler des Wechselrichters zählt oft mehr, als im Haus verbraucht wurde. Ältere Versionen zeigten ihn als „Verbrauch“. |
| Ladestand, Speicher-Gesundheit, -Spannung, -Strom, -Temperatur, Wechselrichter-Temperatur | |
| Netzspannung L1, L2, L3 und Netzfrequenz | Nur wenn der Wechselrichter sie liefert (SAJ, FoxESS). Etwa jede Minute neu, als Diagnose-Entitäten. Die Frequenz ist auf allen Phasen gleich, deshalb gibt es sie einmal. Bei Stromausfall ohne Wert. |
| Wechselrichter verbunden, Inselbetrieb (Stromausfall), Lädt aus dem Netz, Alarm | Ja/Nein |
| Je Heizstab/Schalter: Leistung, Eingeschaltet, Temperatur | |
| Je Wallbox, die OpenAmpere selbst steuert: Ladeleistung, Zustand, Auto eingesteckt, Lädt, Erreichbar, eingestellter Ladestrom | Eine eigene Geräte-Karte je Wallbox; eine neu eingerichtete erscheint von selbst. Ist die Wallbox nicht erreichbar (z. B. ausgesteckt), sind ihre Werte „nicht verfügbar“, nur „Erreichbar“ steht dann auf „Aus“. |
| Je Wallbox, die OpenAmpere nur anzeigt (FoxESS AC EV Charger): Ladeleistung, Zustand, Auto eingesteckt, Lädt, Erreichbar | Dieselbe Geräte-Karte, aber ohne Lademodus, Ladestrom und eingestellten Ladestrom: OpenAmpere schreibt nichts an sie (#439). Ihre Lademodi gibt es nur als Simulation in der App von OpenAmpere (#440). Ist in der App die echte Steuerung eingeschaltet (#465), bekommt sie den Lademodus wie jede Wallbox, die OpenAmpere steuert, sobald die Integration neu geladen ist. |

**Jede Minute:** Strompreis jetzt, Speicher-Einstellungen, Steuerung (Nur ansehen / Testen / Aktiv), Firmware des
Wechselrichters (eine Diagnose-Entität; sie ändert sich nach einem Update des Wechselrichters und kann so eine
Automation auslösen). Mit einem Enphase-Gateway außerdem „Enphase-Token gültig noch“, eine Diagnose-Entität in Tagen
(0 am letzten Tag, negativ, sobald es abgelaufen ist), etwa für eine Automation, die dich erinnert; sie kommt und geht
von selbst, wenn ein Token eingetragen oder entfernt wird.

**Verbindung zum Wechselrichter weg:** Die Werte vom Wechselrichter sind „nicht verfügbar“, bis OpenAmpere wieder aktuelle Messwerte hat. So schalten Automationen nicht nach alten Werten. Strompreis und Steuerung bleiben verfügbar.

**Energie-Dashboard:** Einstellungen → Dashboards → Energie. Netzbezug und Einspeisung bei „Stromnetz“,
PV-Erzeugung bei „Solarmodule“, Speicher geladen/entladen bei „Batteriespeicher“. Ein zweiter Wechselrichter kommt
mit seiner Erzeugung als weitere Quelle zu „Solarmodule“.

## Steuern

Nur mit der Berechtigung **„Lesen + Steuern“** und nur, solange die Steuerung in OpenAmpere eingeschaltet ist
(Mehr → Steuerung und Protokoll). Ist sie aus, sind diese Entitäten in Home Assistant nicht verfügbar.

Mit dieser Berechtigung können **alle Benutzer von Home Assistant und alle Automationen** die Steuer-Entitäten
verwenden, nicht nur Administratoren: Home Assistant kann Entitäten nicht auf bestimmte Benutzer beschränken. Willst du
das nicht, wähle **„Nur lesen“**.

| Entität | |
|---|---|
| Betriebsmodus | Eigenverbrauch, Einspeisung bevorzugen, Notstromreserve, Spitzenlast begrenzen. Mit mehr als einem Wechselrichter steuern diese Werte den ersten; jeder weitere hat auf seiner Gerätekarte eigenen Betriebsmodus und eigene Grenzen. Laden aus dem Netz lädt alle Speicher. |
| Notstrom-Reserve, Ladegrenze, Untergrenze im Notstrombetrieb | in %; bei SAJ zusätzlich die Reserve im Modus Notstromreserve |
| Laden aus dem Netz, Ladeziel aus dem Netz | einmal in OpenAmpere einrichten (rechtliche Hinweise) |
| Betriebsart je Heizstab/Schalter | Automatik (Überschuss), Aus, Boost |
| Lademodus je Wallbox, die OpenAmpere selbst steuert | Von Hand, Aus, Solar, Min + Solar, Sofort. Wie in der App: Im Testmodus schreibt OpenAmpere nichts an die Wallbox, sondern trägt nur ins Protokoll ein, was es tun würde. |
| Höchster Ladestrom je Wallbox, die OpenAmpere selbst steuert | In A, für den gerade gewählten Lademodus (Solar, Min + Solar, Sofort), von 6 A bis zum höchsten Ladestrom, der in OpenAmpere für die Wallbox eingestellt ist. Jeder Lademodus behält seinen eigenen Wert; bei „Von Hand“ und „Aus“ nicht verfügbar. |

Jede Änderung prüft OpenAmpere wie in der App: Grenzwerte, Testmodus, Rücklesen. Im Protokoll steht sie mit
dem Namen des Zugangs. **Höchstens 6 Änderungen pro Stunde je Speicher-Einstellung**, damit eine Automation in einer
Schleife den Speicher des Wechselrichters nicht abnutzt. Darüber lehnt OpenAmpere mit einer Meldung ab.

**Bewusst nicht aus Home Assistant änderbar:**
- der Hauptschalter der Steuerung und der Testmodus
- die Einspeisebegrenzung
- direkte Lade-/Entladeleistung
- Einstellungen, Tarife, Passwort, Zugänge, Datensicherung, Updates und die Geräte-Konfiguration

Eine Wallbox, die evcc steuert, bedienst du in Home Assistant über die
[evcc-Integration](https://www.home-assistant.io/integrations/evcc/). Eine Wallbox, die OpenAmpere ohne evcc selbst
steuert, bekommt die Entitäten oben; wie du sie einrichtest, steht unter [Wallbox ohne evcc](wallbox-direct.de.md).

## Sicherheit

- **Eigener Zugang je App:** Er ist nur für diese Schnittstelle gültig, nicht für die Web-App, und lässt sich unter
  Mehr → Verbundene Apps jederzeit entfernen („zuletzt benutzt“ steht dabei). OpenAmpere speichert nur einen Hash.
- **Verschlüsselt mit festem Zertifikat:** OpenAmpere erzeugt beim ersten Start ein eigenes Zertifikat. Home
  Assistant merkt sich dessen Fingerabdruck und lehnt jedes andere ab. Beim Koppeln zeigen beide denselben Code: Du
  vergleichst ihn in OpenAmpere, bevor du die Verbindung erlaubst, und Home Assistant lässt ihn dich noch einmal
  bestätigen, bevor es etwas speichert. Stehen dort verschiedene Codes oder zeigt OpenAmpere keine Anfrage, antwortet
  unter der Adresse jemand anderes: dann ablehnen und den Dialog schließen. Ein Verbindungscode aus OpenAmpere enthält
  den Fingerabdruck selbst und braucht keinen Vergleich.
- **Nur freigegebene Befehle**, siehe oben. Der Hauptschalter bleibt in OpenAmpere.
- **Keine persönlichen Daten in Home Assistant:** keine Seriennummern, Zählernummern oder Netzbetreiber-Daten. Sie
  würden sonst in Backups von Home Assistant landen. Die Diagnose der Integration schwärzt Zugang und Adresse.
- Der Zugang selbst steht, wie bei allen Integrationen, unverschlüsselt in den Daten von Home Assistant und damit in
  dessen Backups. Gelangt ein Backup in falsche Hände: Zugang in OpenAmpere entfernen und neu koppeln.

## Einstellungen und Fehler

- **Weniger Live-Werte:** Integration → Konfigurieren → „Mindestabstand zwischen Live-Werten“, z. B. 30 Sekunden,
  schont kleine Systeme mit SD-Karte. 0 übernimmt jeden Wert.
- **„OpenAmpere ist nicht erreichbar“:** Adresse und HTTPS-Port prüfen. Läuft OpenAmpere in Docker mit
  `network_mode: host` (Standard), ist der Port direkt offen. Unter Mehr → Verbundene Apps steht, ob HTTPS läuft.
- **Port 8443 belegt** (z. B. durch einen UniFi-Controller): in der `docker-compose.yml` unter `environment`
  `OPENAMPERE_SERVER_TLS_PORT: "8444"` eintragen, `docker compose up -d` ausführen und mit Port 8444 koppeln.
- **„Neu verbinden“ in Home Assistant:** Der Zugang wurde in OpenAmpere entfernt oder das Zertifikat hat sich
  geändert, z. B. nach einer Neuinstallation ohne den Ordner `data`. Einfach neu koppeln.
- **HTTPS abschalten:** `OPENAMPERE_SERVER_TLS_PORT: "0"`. Dann können sich keine Apps verbinden.

Die Integration hat dieselbe Version wie OpenAmpere und kommt aus denselben Releases. Halte beide aktuell: Passen
sie nicht zusammen, meldet Home Assistant das beim Start.
