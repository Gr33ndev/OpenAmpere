# The car's state of charge from its manufacturer

Deutsch: [car.de.md](car.de.md)

A wallbox does not know how full the car is. Only the car does, and its manufacturer. OpenAmpere can fetch the
**state of charge**, the **range** and the **odometer** from the manufacturer. So far this works for cars from
**Volkswagen, Audi, Škoda, SEAT and CUPRA** through the Volkswagen group's EU Data Act portal and for **BMW and MINI**
through BMW CarData ([below](#bmw-and-mini)).

While the car is plugged in at a wallbox OpenAmpere controls itself ([wallbox-direct.md](wallbox-direct.md)), the
wallbox shows its state of charge. Every charge is stored, with the state of charge at plug-in, the energy charged
and the kilometres in between. Under **Auswertung → Auto** (Analysis → Car) OpenAmpere calculates the consumption
per 100 km from it.

If your wallbox runs through evcc and the car is set up there as a vehicle, you do not need this: evcc already
delivers state of charge and range ([evcc.md](evcc.md)).

> The values are never live: the Volkswagen group's portal delivers about every 15 minutes, and the values are then
> at least 15 minutes old; for BMW and MINI OpenAmpere asks about every 40 minutes. OpenAmpere shows how old every value is. OpenAmpere only reads. It sends nothing to the car, and the wallbox
> control does not follow these values.

## What you need

- An account at the brand (the same as in the brand's app, e.g. "My CUPRA") with your car.
- The portal set up once in a browser (below).

## Set up the portal (once, in a browser)

These steps only work on the portal's website, not in your brand's app. We know the pages after the login from a German
Volkswagen account, so the names in the English portal and at other brands may differ a little.

1. Open [eu-data-act.vwgroup-datahub.com](https://eu-data-act.vwgroup-datahub.com) and tap **Log in**.
2. Choose your brand (Volkswagen is listed as "Volkswagen Passenger Cars") and log in with the account you also use in
   the brand's app. Agree when the portal asks whether it may access your car's data.
3. You then see the overview of your vehicles (German "Fahrzeugübersicht"). Tap **Vehicle details** at your car.
4. Tap **Request customised data**. Do not take the request for the available data next to it, it delivers only a single
   file.
5. Read the agreement under Article 4 of the EU Data Act, tick the box if you agree, and go on.
6. Choose **All Data**, give the data package a name, for example "OpenAmpere", and go on. OpenAmpere stores only the state
   of charge, range, odometer, charging target and whether the car is plugged in and charging.
7. Choose **every 15 minutes** as the frequency and **no end date** as the duration, and go on.
8. Check the summary and send the request. After a few seconds the portal says that the request was sent.

### How to tell that the request works

Open **Vehicle details** of your car in the portal again. Your data package is listed under your files with "every 15
minutes". After about a quarter of an hour the first file shows up there. You need not download anything, OpenAmpere does
that.

If the name of a file ends in "no_content_found", it is empty. That is normal while the car is parked and sends nothing.
It often takes some hours until the first data arrives, sometimes one to three days. The portal does not notify you.
OpenAmpere keeps asking by itself until then.

### If it does not work

- **Your car is missing in the portal:** the portal shows it only to the primary user. Check in the brand's app whether the
  car is linked to your account and you are its primary user.
- **You cannot start a new request:** only one customised request per car runs at a time. If you started a one-time
  request before, wait until it is finished (up to a day).
- **All files are empty:** drive a short distance, because the car has to send the data first. If that does not help, check
  whether you agreed to sharing the data of this car. At Volkswagen this is in the
  [consents of your account](https://vwid.vwgroup.io/de/user/permissions/info/vehicle) (German page): choose your car,
  open **EU DATA ACT**, agree and save.
- **Data arrived, but no longer does:** the portal ends the request when nobody fetches the files for 7 days, for example
  because OpenAmpere was off for that long. If your data package is no longer listed under your files, start the request
  again.

## Set up in OpenAmpere

1. Open **Mehr → Verbindung → Auto** (More → Connection → Car) and tap **Auto hinzufügen** (Add a car).
2. Enter brand, email address and password of the account.
3. Tap **Autos aus dem Konto laden** (Load the cars of the account) and choose your car.
4. Under **Lädt zu Hause an** (Charges at home at) choose the wallbox OpenAmpere controls itself (if you have one).
5. **Speichern** (Save). The car shows up under **Geräte** (Devices).

OpenAmpere stores your password encrypted because the portal has no lasting login. A backup holds it only encrypted,
unreadable without `secret.key` (not part of OpenAmpere's backups; a Home Assistant backup of the app has both), and the app never shows it. If the portal refuses the login, OpenAmpere does not try again by itself (your account could be
locked otherwise). Change email or password then, or tap **Jetzt abrufen** (Fetch now).

## BMW and MINI

BMW and MINI offer their customers the car's data through **BMW CarData**. OpenAmpere needs no password for it: you
create a **client ID** in your brand's portal and confirm OpenAmpere's login once with a code in the browser.

What you need: a BMW or MINI account (as in the "My BMW" or "MINI" app) in which you are the **primary user** of the
car. Only the primary user gets the data.

### Once in a browser

1. Open your brand's portal and log in:
   [bmw.de/de-de/mybmw/vehicle-overview](https://www.bmw.de/de-de/mybmw/vehicle-overview) or
   [mini.de/de-de/mymini/vehicle-overview](https://www.mini.de/de-de/mymini/vehicle-overview). Choose your car.
2. Open **BMW CarData** or **MINI CarData** and request **access to the CarData API**. Only then create the client ID,
   otherwise the login does not work.
3. Create a **client ID** and copy it right away. The portal shows it only this one time.

### In OpenAmpere

1. Open **Mehr → Verbindung → Auto** (More → Connection → Car) and tap **Auto hinzufügen** (Add a car).
2. Choose **BMW** or **MINI** as the brand and enter the client ID.
3. Tap **Anmeldung starten** (Start the login). OpenAmpere shows a link and a code. Open the link, log in and confirm
   the code. OpenAmpere notices the confirmation by itself after a few seconds.
4. Tap **Autos aus dem Konto laden** (Load the cars of the account), choose your car and the wallbox, and **Speichern**
   (Save).

Good to know for BMW and MINI:

- **The login lasts two weeks** and is renewed with every fetch. If OpenAmpere was off for longer (e.g. the tablet),
  confirm it again under **Ändern → Neu anmelden** (Change → Log in again). OpenAmpere stores only this login key,
  encrypted like a password.
- **BMW allows 50 requests a day** for the whole account. OpenAmpere asks about every 40 minutes; two cars of the same account each every 80 minutes. If you also use BMW
  CarData in evcc or Home Assistant, they share these requests; once the daily limit is reached, OpenAmpere waits a
  few hours.
- **New values come only when the car sends some**, for example while driving and charging. A parked car that sleeps
  reports nothing new.
- If the login does not work ("hands out no access"): delete the client ID in the portal, create a new one and enter
  it in OpenAmpere.
- What is known about BMW CarData: [devices/cars/bmw-cardata.md](devices/cars/bmw-cardata.md).

## Good to know

- **How OpenAmpere counts charges:** every plug-in at the linked wallbox is a charge of this car. If another car
  charges there once, it counts too.
- **State of charge at plug-in:** the portal delivers late. OpenAmpere therefore takes the last value before the
  plug-in (a parked car keeps its state of charge), otherwise the first one after it.
- **Consumption:** if you also charge away from home, that energy is missing and the consumption looks too low.
- **What is kept:** OpenAmpere keeps the single values from the manufacturer for 90 days. Every charge keeps its
  state of charge at plug-in and at the end and the odometer until you remove the car; the analysis needs them for
  the consumption.
- **The portal is not an official interface for apps.** If the manufacturer changes the login, fetching can fail
  until OpenAmpere is adapted. Please open an issue then, with the report from **Mehr → Diagnose** (More →
  Diagnostics); it contains no login and no VIN.
- OpenAmpere is part of neither the Volkswagen group nor the BMW Group. What is known about the portal:
  [devices/cars/vw-eu-data-act.md](devices/cars/vw-eu-data-act.md).
