# Ladestand des Autos vom Hersteller

English: [car.md](car.md)

Eine Wallbox weiß nicht, wie voll das Auto ist. Das weiß nur das Auto, und sein Hersteller. OpenAmpere kann den
**Ladestand**, die **Reichweite** und den **Kilometerstand** beim Hersteller abrufen. Bisher geht das für Autos von
**Volkswagen, Audi, Škoda, SEAT und CUPRA** über das EU-Data-Act-Portal des Volkswagen-Konzerns und für **BMW und
MINI** über BMW CarData ([unten](#bmw-und-mini)).

Steckt das Auto an einer Wallbox, die OpenAmpere selbst steuert ([wallbox-direct.de.md](wallbox-direct.de.md)),
zeigt die Wallbox seinen Ladestand. Jeder Ladevorgang wird gespeichert, mit dem Ladestand beim Einstecken, der
geladenen Energie und den Kilometern dazwischen. Unter **Auswertung → Auto** rechnet OpenAmpere daraus den Verbrauch
pro 100 km aus.

Hast du die Wallbox über evcc und das Auto dort als Fahrzeug eingerichtet, brauchst du das hier nicht: evcc liefert
Ladestand und Reichweite schon ([evcc.de.md](evcc.de.md)).

> Die Werte sind nie live: Das Portal des Volkswagen-Konzerns liefert etwa alle 15 Minuten, und die Werte sind
> dann mindestens 15 Minuten alt; bei BMW und MINI fragt OpenAmpere etwa alle 40 Minuten. OpenAmpere zeigt bei jedem Wert, wie alt er ist. OpenAmpere liest nur. Es schickt nichts an das Auto, und die
> Wallbox-Steuerung richtet sich nicht nach diesen Werten.

## Was du brauchst

- Ein Konto bei der Marke (dasselbe wie in der App der Marke, z. B. „My CUPRA“) mit deinem Auto.
- Einmal im Browser das Portal eingerichtet (unten).

## Das Portal einrichten (einmalig im Browser)

Diese Schritte gehen nur auf der Seite des Portals, nicht in der App deiner Marke. Die Bezeichnungen stammen von einem
Konto bei Volkswagen; bei anderen Marken können sie etwas anders lauten.

1. Öffne [eu-data-act.vwgroup-datahub.com](https://eu-data-act.vwgroup-datahub.com) und tippe auf **Anmelden**.
2. Wähle deine Marke (Volkswagen heißt dort „Volkswagen Personenkraftwagen“), tippe auf **Anmelden** und melde dich mit
   dem Konto an, das du auch in der App der Marke benutzt. Stimme zu, wenn das Portal fragt, ob es auf die Daten deines
   Autos zugreifen darf.
3. Danach siehst du die **Fahrzeugübersicht**. Tippe bei deinem Auto auf **Fahrzeugdetails**.
4. Tippe unter „Benutzerdefinierte Daten abrufen“ auf **Benutzerdefinierte Daten anfragen**. Nimm nicht „Verfügbare Daten
   anfragen“ daneben, das liefert nur eine einzelne Datei.
5. Lies die Vereinbarung gemäß Artikel 4 EU Data Act, setze das Häkchen, wenn du einverstanden bist, und tippe auf
   **Weiter**.
6. Wähle **All Data** (alle Daten), gib dem Datenpaket einen Namen, zum Beispiel „OpenAmpere“, und tippe auf **Weiter**.
   OpenAmpere speichert davon nur Ladestand, Reichweite, Kilometerstand, Ladeziel und ob das Auto angesteckt ist und lädt.
7. Wähle bei „Frequenz wählen“ **Alle 15 Minuten** und bei „Dauer“ **Kein Enddatum**. Tippe auf **Weiter**.
8. Prüfe die Zusammenfassung und tippe auf **Anfrage abschicken**. Nach ein paar Sekunden steht dort „Anfrage wurde
   erfolgreich versendet!“.

### Woran du erkennst, dass die Anfrage läuft

Öffne im Portal wieder die **Fahrzeugdetails** deines Autos. Unter „Ihre Dateien“ steht dein Datenpaket mit „Alle 15
Minuten“. Nach etwa einer Viertelstunde erscheint dort die erste Datei. Du musst nichts herunterladen, das macht
OpenAmpere.

Endet der Name einer Datei auf „no_content_found“, ist sie leer. Das ist normal, solange das Auto steht und nichts sendet.
Bis die ersten Daten ankommen, vergehen oft einige Stunden, manchmal ein bis drei Tage. Das Portal schickt dir dazu keine
Nachricht. OpenAmpere fragt so lange von selbst immer wieder nach.

### Wenn es nicht klappt

- **Dein Auto fehlt im Portal:** Das Portal zeigt es nur dem Hauptnutzer. Prüfe in der App der Marke, ob das Auto mit
  deinem Konto verknüpft ist und du als Hauptnutzer eingetragen bist.
- **Du kannst keine neue Anfrage starten:** Es läuft immer nur eine benutzerdefinierte Anfrage pro Auto. Hast du vorher
  eine einmalige gestartet, warte, bis sie fertig ist (bis zu einem Tag).
- **Alle Dateien sind leer:** Fahr eine kurze Strecke, denn das Auto muss die Daten erst senden. Hilft das nicht, prüfe,
  ob du der Datenweitergabe für dieses Auto zugestimmt hast. Bei Volkswagen geht das in den
  [Einwilligungen deines Kontos](https://vwid.vwgroup.io/de/user/permissions/info/vehicle): Wähle dort dein Auto, klappe
  **EU DATA ACT** auf, stimme zu und tippe auf **Speichern**.
- **Es kamen Daten, jetzt nicht mehr:** Das Portal bricht die Anfrage ab, wenn die Dateien 7 Tage lang niemand abruft, zum
  Beispiel weil OpenAmpere so lange aus war. Steht dein Datenpaket nicht mehr unter „Ihre Dateien“, starte die Anfrage neu.

## In OpenAmpere einrichten

1. **Mehr → Verbindung → Auto** öffnen und **Auto hinzufügen** tippen.
2. Marke, E-Mail-Adresse und Passwort des Kontos eintragen.
3. **Autos aus dem Konto laden** tippen und dein Auto auswählen.
4. Unter **Lädt zu Hause an** die Wallbox wählen, die OpenAmpere selbst steuert (wenn du eine hast).
5. **Speichern**. Das Auto erscheint unter **Geräte**.

Dein Passwort speichert OpenAmpere verschlüsselt, weil das Portal keine dauerhafte Anmeldung kennt. Eine Sicherung
enthält es nur verschlüsselt, ohne `secret.key` nicht lesbar (der Schlüssel steht nicht in den Sicherungen von OpenAmpere; eine Sicherung von Home Assistant enthält beides), und die App
zeigt es nie an. Lehnt das Portal die Anmeldung ab, versucht OpenAmpere es nicht
von selbst noch einmal (dein Konto könnte sonst gesperrt werden). Ändere dann E-Mail oder Passwort oder tippe
**Jetzt abrufen**.

## BMW und MINI

BMW und MINI bieten ihren Kundinnen und Kunden die Daten des Autos über **BMW CarData** an. Ein Passwort braucht
OpenAmpere dafür nicht: Du erstellst im Portal deiner Marke eine **Client-ID** und bestätigst die Anmeldung von
OpenAmpere einmal mit einem Code im Browser.

Was du brauchst: ein Konto bei BMW oder MINI (wie in der App „My BMW“ oder „MINI“), in dem du **Hauptnutzer** des
Autos bist. Nur der Hauptnutzer bekommt die Daten.

### Einmalig im Browser

1. Öffne das Portal deiner Marke und melde dich an:
   [bmw.de/de-de/mybmw/vehicle-overview](https://www.bmw.de/de-de/mybmw/vehicle-overview) oder
   [mini.de/de-de/mymini/vehicle-overview](https://www.mini.de/de-de/mymini/vehicle-overview). Wähle dein Auto.
2. Öffne **BMW CarData** bzw. **MINI CarData** und frage den **Zugang zur CarData API** an. Erst danach die
   Client-ID erstellen, sonst klappt die Anmeldung nicht.
3. Erstelle eine **Client-ID** und kopiere sie sofort. Das Portal zeigt sie nur dieses eine Mal.

### In OpenAmpere

1. **Mehr → Verbindung → Auto** öffnen und **Auto hinzufügen** tippen.
2. Als Marke **BMW** oder **MINI** wählen und die Client-ID eintragen.
3. **Anmeldung starten** tippen. OpenAmpere zeigt einen Link und einen Code. Öffne den Link, melde dich an und
   bestätige den Code. OpenAmpere merkt die Bestätigung nach ein paar Sekunden von selbst.
4. **Autos aus dem Konto laden** tippen, dein Auto auswählen, die Wallbox wählen und **Speichern**.

Gut zu wissen bei BMW und MINI:

- **Die Anmeldung gilt zwei Wochen** und verlängert sich bei jedem Abruf. War OpenAmpere länger aus (z. B. das
  Tablet), musst du sie unter **Ändern → Neu anmelden** wieder bestätigen. OpenAmpere speichert nur diesen
  Anmeldeschlüssel, verschlüsselt wie ein Passwort.
- **BMW erlaubt 50 Abfragen am Tag** für das ganze Konto. OpenAmpere fragt etwa alle 40 Minuten, bei zwei Autos im selben Konto jedes etwa alle 80 Minuten. Nutzt du BMW
  CarData auch in evcc oder Home Assistant, teilen sie sich diese Abfragen; ist das Tageslimit erreicht, wartet
  OpenAmpere ein paar Stunden.
- **Neue Werte gibt es nur, wenn das Auto welche schickt**, etwa beim Fahren und Laden. Ein geparktes Auto, das
  schläft, meldet nichts Neues.
- Klappt die Anmeldung nicht („gibt keinen Zugang heraus“): im Portal die Client-ID löschen, eine neue erstellen
  und diese in OpenAmpere eintragen.
- Was über BMW CarData bekannt ist: [devices/cars/bmw-cardata.md](devices/cars/bmw-cardata.md) (englisch).

## Gut zu wissen

- **Wie OpenAmpere die Ladevorgänge zählt:** Jedes Einstecken an der eingetragenen Wallbox ist ein Ladevorgang
  dieses Autos. Lädt dort einmal ein anderes Auto, zählt es mit.
- **Ladestand beim Einstecken:** Das Portal liefert spät. OpenAmpere nimmt deshalb den letzten Wert vor dem
  Einstecken (ein geparktes Auto behält seinen Ladestand), sonst den ersten danach.
- **Verbrauch:** Lädst du auch unterwegs, fehlt diese Energie, und der Verbrauch wirkt zu niedrig.
- **Was gespeichert bleibt:** Die einzelnen Werte vom Hersteller behält OpenAmpere 90 Tage. Jeder Ladevorgang
  behält seinen Ladestand beim Einstecken und Abstecken und den Kilometerstand, bis du das Auto entfernst; die
  Auswertung braucht sie für den Verbrauch.
- **Das Portal ist keine offizielle Schnittstelle für Apps.** Ändert der Hersteller die Anmeldung, kann der Abruf
  ausfallen, bis OpenAmpere angepasst ist. Dann bitte ein Issue öffnen, mit dem Bericht aus **Mehr → Diagnose**
  (er enthält keine Anmeldung und keine Fahrgestellnummer).
- OpenAmpere gehört weder zum Volkswagen-Konzern noch zur BMW Group. Was über das Portal bekannt ist:
  [devices/cars/vw-eu-data-act.md](devices/cars/vw-eu-data-act.md) (englisch).
