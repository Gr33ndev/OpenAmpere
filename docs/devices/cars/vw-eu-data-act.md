# Volkswagen group EU Data Act portal (cars)

> **Not official information.** Compiled by the OpenAmpere contributors; can be incomplete or wrong. No affiliation
> with the Volkswagen group or its brands, not legal advice. See [Device knowledge](../README.md).

**Applies to:** cars of Volkswagen, Audi, Škoda, SEAT and CUPRA with an account at the brand, through the group's EU
Data Act portal `eu-data-act.vwgroup-datahub.com` · **Sold as:** – · **OpenAmpere:** car source `vw_euda`,
`src/openampere/cars/vw_euda.py` · **Support:** reading state of charge, range, odometer, plug and charging state
(read-only) · **Confirmed on a real device:** no (built from evcc's client; not yet tested against the real portal by
the maintainers, [#401](https://github.com/Gr33ndev/OpenAmpere/issues/401))

## Summary

- Since June 2026 the brands' app interfaces only answer the manufacturer's own apps. The EU Data Act portal is the
  remaining way for owners to get their car's data without a paid service.
- It is not a live interface: about every 15 minutes the portal stores a dataset (a zip archive with one JSON
  document of data points), some 15 minutes after the values were taken. Only reading, no control, no position.
- The owner has to set up the portal in a browser first: log in, give consent and start a continuous data request at
  the car. Without it the portal delivers nothing; the first data can take hours.
- The login is the web login of the brand account. There is no token that lasts, so the password is kept.
- The same portal and the same endpoints serve all five brands; only the login page differs.

## Behaviour

| Fact | Status | Source |
|---|---|---|
| The app interfaces refuse other clients since early June 2026: the CUPRA/SEAT interface asks for an app-check token only the official app can create (HTTP 403), Volkswagen and Audi a client assertion. | derived | WulfgarW/pycupra (README); evcc-io/evcc#30324 |
| The portal moved in November 2026 from `eu-data-act.drivesomethinggreater.com` to `eu-data-act.vwgroup-datahub.com`. The old address redirects (301) to the new one. | confirmed (addresses requested without a login, December 2026) | [#768](https://github.com/Gr33ndev/OpenAmpere/issues/768); evcc-io/evcc#36333 |
| Since version 2.0.0 (mid-December 2026) the portal refuses a login it did not start and sends it back to its page `login.html`. | derived | evcc-io/evcc#37280 |
| The login starts at `GET /services/redirect/authentication?brand=<brand>&method=login` with the portal's `/de/en/login.html` as referer. It redirects to the portal's `redirect.html`; the parameter `redirect` there holds the address at the identity service (OIDC authorization code flow, redirect `…/login` of the portal, scope `openid cars profile`, `prompt=login`). | confirmed (up to the login page, all five brands, December 2026) | [#768](https://github.com/Gr33ndev/OpenAmpere/issues/768); evcc-io/evcc#37280 |
| Host and form of the login page differ per brand: Volkswagen `identity.vwgroup.io` with the older form `emailPasswordForm`, SEAT and CUPRA the same host with the newer page `/u/login`, Audi and Škoda `/u/login` at `group.identity.vwgroup.io`. | confirmed (login pages only, December 2026) | [#768](https://github.com/Gr33ndev/OpenAmpere/issues/768) |
| The older form takes the e-mail, then a page with the script object `window._IDK` gives the values for the password step. The newer page takes `state`, `username` and `password` in one step. | derived | evcc-io/evcc `vehicle/vw/eudataact` (evcc-io/evcc#36333, evcc-io/evcc#37280) |
| The redirects end on a page of the portal (`/content/euda/<country>/<language>/user.html`) with the session cookies set. | derived | evcc-io/evcc#37257, evcc-io/evcc#37280 |
| After the login the identity service sometimes shows a marketing consent page (`/consent/marketing/…`). Its `callback` parameter continues the login without consenting. The newer login shows pages under `/v2/login/ui/` instead (country, terms, consent, marketing). | derived | evcc-io/evcc (vwidentity; evcc-io/evcc#29760, evcc-io/evcc#35994) |
| Before the owner gave consent in the portal, the login ends on a sign-in, consent or error page instead of the user page. | derived | evcc-io/evcc `vehicle/vw/eudataact` |
| The login starts with "Anmelden" ("Log in"), then the choice of the brand; Volkswagen is listed there as "Volkswagen Personenkraftwagen", on the English page as "Volkswagen Passenger Cars". | confirmed (public pages, December 2026) | [#772](https://github.com/Gr33ndev/OpenAmpere/issues/772) |
| The portal shows a car only to its primary user, and the data is free. | documented | the portal's public FAQ (December 2026) |
| After the login the portal shows "Fahrzeugübersicht" (the linked cars). The way to the request: "Fahrzeugdetails" of the car, "Benutzerdefinierte Daten anfragen", confirm the agreement under Article 4 of the EU Data Act, "All Data" or single data clusters and a name for the data package, frequency ("Alle 15 Minuten", "Täglich", "Wöchentlich", "Monatlich") and duration ("Kein Enddatum", "Ein Monat", "Datum auswählen"), summary, "Anfrage abschicken". | confirmed | owner's step-by-step report with screenshots of a German Volkswagen account in [#772](https://github.com/Gr33ndev/OpenAmpere/issues/772) |
| The portal's menu also has a page "Data Clusters". It is not the way to the car's request, as this page and the guide said up to 0.48.1. | confirmed | menu on the public pages; owner's report in [#772](https://github.com/Gr33ndev/OpenAmpere/issues/772) |
| The English pages name the two buttons "Vehicle details" and "Request customised data". | derived | WulfgarW/ha_get_euda_data (README) |
| The data package is then listed on "Fahrzeugdetails" under "Ihre Dateien"; the first file came after about 15 minutes and was a `…_no_content_found.zip` without data. | confirmed | owner's step-by-step report with screenshots of a German Volkswagen account in [#772](https://github.com/Gr33ndev/OpenAmpere/issues/772) |
| The portal keeps files for at most 7 days and at most 30 files per package (at one file every 15 minutes about 7.5 hours). It ends the request when the owner does not fetch the files within 7 days. | documented | text of the portal, shown in the owner's step-by-step report with screenshots of a German Volkswagen account in [#772](https://github.com/Gr33ndev/OpenAmpere/issues/772) |
| The portal sends no notification when data arrives. | derived | WulfgarW/ha_get_euda_data (README) |
| At Volkswagen the consent per car is also in the account (Volkswagen ID): "Einwilligungen", "Fahrzeuge", the car, "EU DATA ACT". | confirmed | owner's step-by-step report with screenshots of a German Volkswagen account in [#772](https://github.com/Gr33ndev/OpenAmpere/issues/772) |
| Only one customised request can be active at a time; a pending one-time request blocks a new one for up to a day. First data after some hours, sometimes one to three days; the car has to send data first. | derived; one customised request at a time: documented | TommiG1/HA_VAG-EU-Data-Act (README, troubleshooting); text of the portal in [#772](https://github.com/Gr33ndev/OpenAmpere/issues/772) |
| `GET /proxy_api/consent/me/vehicles` lists the linked cars with VIN and nickname or model, as a list or under `vehicles`. | derived | evcc-io/evcc `vehicle/vw/eudataact` |
| `GET /proxy_api/euda-apim/datarequest/vehicles/<VIN>/metadata/partial` gives the `Identifier` of the data request; 404 while none was started. | derived | evcc-io/evcc `vehicle/vw/eudataact` |
| `GET …/datadelivery/vehicles/<VIN>/<identifier>/list` (header `type: partial`) lists the datasets with `name` and `createdOn`; 404 ("No files available") until the first one was delivered. `…/download` with the header `filename` gives the zip archive. | derived | evcc-io/evcc `vehicle/vw/eudataact` |
| While the car sleeps the portal stores placeholders named `…_no_content_found.zip`. | derived | evcc-io/evcc `vehicle/vw/eudataact` |
| A dataset is a JSON document `{"vin": …, "Data": [{"key", "dataFieldName", "value", "timestampUtc"}]}`. `key` is a GUID, `dataFieldName` a name or something generic like `value`. The `timestampUtc` of the points is not reliable; the time of the dataset counts. | derived | evcc-io/evcc `vehicle/vw/eudataact` (types.go, store.go) |
| State of charge: `battery_level_HV.value`, `state_of_charge`, `hv_soc` (plug-in hybrids), for the ID.3 the GUID `506cb83e-f99f-3af3-bbeb-0429b69a78d9`, for the Enyaq `0a18a053-b4b0-3db1-be44-a6c5dba629b1`. | derived | evcc-io/evcc `vehicle/vw/eudataact` |
| Range: `cruising_range_secondary_engine`, `cruising_range_primary_engine`, `cruising_range_combined`, for the ID.3 the GUID `0ca40e18-0564-3eda-bcc0-7aee9ef44f04`. Odometer: `mileage`, `mileage.value`. | derived | evcc-io/evcc `vehicle/vw/eudataact` |
| Plug: `plug_state`, `charging_plug1_connectionstate` (`connected`). Charging: `charging_state` / `charging_state_report.current_charge_state` (`charging`, `conservationCharging`, `…CHARGING_HV…`); `charging_state_report.charging_scenario` ending in `_ACTIVE` (charging) or `_FINISHED` (plugged in, not charging). | derived | evcc-io/evcc `vehicle/vw/eudataact` |
| Target state of charge: `settings.target_soc`; on some Audi models `battery_care_mode.charge_bcam_threshold`, but only while `setting.bcam_activation` is `BCAM_ACTIVATION_ACTIVATED`. | derived | evcc-io/evcc `vehicle/vw/eudataact` (#32520 there) |
| Owners report datasets without content for hours, a long delay of the state of charge on some models and a service outage in June 2026. | derived | evcc-io/evcc#30362, WulfgarW/ha_get_euda_data |

## Decisions in OpenAmpere

| Decision | Why | Issue/PR |
|---|---|---|
| Read the portal at all, with the owner's login, as an optional, read-only source. | The owner's own data through the channel the EU Data Act gives them; an AC wallbox cannot know the state of charge. Decided as an exception to "cloud-free". | [#401](https://github.com/Gr33ndev/OpenAmpere/issues/401) |
| Keep the password encrypted with `secret.key` (a backup holds it encrypted, unreadable without `secret.key`, which OpenAmpere's own backups do not contain; a Home Assistant backup of the app holds both, as for every stored secret), never show it; the VIN only as its last four characters in the app and not in reports or logs. | The portal has no lasting token; the VIN identifies the car and its owner. | [#401](https://github.com/Gr33ndev/OpenAmpere/issues/401) |
| Follow login redirects only between the two hosts of the identity service and the portal, and accept addresses the portal or the login page names (start, form action, password step) only on the identity service; never fetch the portal's page after the login or the older marketing page, give no consent. | Credentials and cookies go nowhere else; consent is the owner's decision. | [#401](https://github.com/Gr33ndev/OpenAmpere/issues/401), [#768](https://github.com/Gr33ndev/OpenAmpere/issues/768) |
| When the newer login asks something first (terms, marketing), ask the owner to answer it once in a browser instead of sending the page's "not now". | Its form also carries values for existing agreements; what they agree to is the owner's decision. | [#768](https://github.com/Gr33ndev/OpenAmpere/issues/768) |
| Look again a minute after the next dataset is due (its time + 16 minutes), at least 2 minutes apart; every 10 minutes when it is overdue, every 30 minutes before the first one, hourly while the owner still has a step to do in the portal. Download only datasets newer than the last one, at most a day at once; eight at the first look. | Goes easy on the portal while new values arrive soon after they are there. | [#401](https://github.com/Gr33ndev/OpenAmpere/issues/401) |
| After the portal refused the login, do not retry by itself until the login is changed or the owner asks for the data. | Repeated failed logins could lock the owner's account. | [#401](https://github.com/Gr33ndev/OpenAmpere/issues/401) |
| Store every delivery in OpenAmpere's own database and take the state of charge at plug-in and the odometer of a charge from it when they are shown: the last value up to 12 hours before the plug-in, otherwise the first up to 45 minutes after it; at the end the last value up to the unplugging, otherwise the first after it. | The portal delivers late and keeps data only for a while; a parked car keeps its state of charge. | [#401](https://github.com/Gr33ndev/OpenAmpere/issues/401) |
| Keep the deliveries 90 days (about 100 rows a day); an ended charge keeps its state of charge at plug-in and at the end and its odometer (settled a day after it ended, when late deliveries are in) until the car is removed; the data of cars no longer set up is deleted; never log the car's name, login or VIN (the log is part of the diagnostics report), and pseudonymise them in reports through `privacy.py`. | The analysis takes the state of charge at plug-in and the odometer from them; the log is shared in issues. | [#401](https://github.com/Gr33ndev/OpenAmpere/issues/401) |
| A charge is a plug-in at the wallbox OpenAmpere controls and that is linked to the car; its energy is what the wallbox counts. The wallbox control does not use the car's values. | Only reading for now; control by state of charge would be its own, safety-relevant issue. | [#401](https://github.com/Gr33ndev/OpenAmpere/issues/401) |
| Send an honest user agent that names OpenAmpere. | As for the grid meter portal. | [#174](https://github.com/Gr33ndev/OpenAmpere/issues/174) |
| Take only facts from other projects, no code. | License and own words; credited in [NOTICE](../../../NOTICE). | [#401](https://github.com/Gr33ndev/OpenAmpere/issues/401) |

## Open questions

- Only the start of the login was checked against the real portal, not the steps after the password. A report from an owner with a car of the
  group is needed: does the login work as described, which data points does their model deliver, how late are they?
- Whether empty files count as not fetched: OpenAmpere skips `…_no_content_found.zip` without downloading it. If a car
  sends nothing for 7 days, the portal might end the request although OpenAmpere asks for the list all the time
  ([#772](https://github.com/Gr33ndev/OpenAmpere/issues/772)).
- Whether a request with "Kein Enddatum" really runs without an end: WulfgarW/ha_get_euda_data says it is unlimited,
  TommiG1/HA_VAG-EU-Data-Act that it has to be renewed about every 12 months.
- The names on the pages after the login for the other brands and on the English pages.
- Whether the portal turns away clients that do not look like a browser after the login; up to the login page it
  accepts the honest user agent ([#768](https://github.com/Gr33ndev/OpenAmpere/issues/768)).
- Whether a car charged somewhere else should be told apart from a guest car at the same wallbox (today every
  plug-in at the linked wallbox counts as this car).
