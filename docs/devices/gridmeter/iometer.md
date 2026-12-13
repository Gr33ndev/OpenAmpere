# IOmeter meter reader

> **Not official information.** Compiled by the OpenAmpere contributors; can be incomplete or wrong. No affiliation
> with the maker of IOmeter, not legal advice. See [Device knowledge](../README.md).

**Applies to:** the IOmeter, a meter reader for the optical interface of German electricity meters, with its "Core"
on the meter and its "Bridge" in the home network · **Sold as:** – · **OpenAmpere:** grid meter provider `iometer`,
`src/openampere/gridmeter/iometer.py` · **Support:** reading the counters for grid import (1.8.0) and feed-in (2.8.0)
and building daily values from them · **Confirmed on a real device:** no (built from the maker's documentation,
[#740](https://github.com/Gr33ndev/OpenAmpere/issues/740))

## Summary

- Local and without a cloud: the Bridge answers HTTP requests in the home network. OpenAmpere needs only its address.
- It reads the meter itself, so it works with any grid operator, also without a smart meter gateway; the meter's
  info interface must be unlocked (PIN from the grid operator) for it to send the counters.
- The meter has no history: OpenAmpere reads the counters every five minutes and builds the daily values itself, from
  the first midnight it was running on.

## Behaviour

| Fact | Status | Source |
|---|---|---|
| The Bridge serves HTTP (not HTTPS) on port 80 under `/v1`; it can be found by mDNS as `_iometer._tcp.local.` | documented | IOmeter's public example repository "iometer-local-api-example", `doc/api.md` |
| `GET /v1/reading` answers JSON: `meter.reading.time` (ISO 8601, UTC) and `meter.reading.registers`, a list of `obis`, `value` and `unit`. The counters are `01-00:01.08.00*ff` (import) and `01-00:02.08.00*ff` (feed-in) in Wh; tariff counters 1.8.1/1.8.2 and powers (W) may be there too. | documented | same |
| A register the meter does not send is left out of the answer. | documented | same |
| The answer contains the meter number (`meter.number`). | documented | same |
| The Bridge serves at most four requests at a time, for all endpoints together, and answers 503 or 408 when it is busy. | documented | same |
| Firmware with the local API: Core 62 and Bridge 69 or newer. | derived | Home Assistant's IOmeter integration documentation |
| A real Bridge answers as documented: `meter.reading.time` in UTC with a `Z` suffix, the counters 1.8.0 and 2.8.0 in `Wh` with a resolution of 0.1 Wh (a meter with the PIN entered). | confirmed | An owner's answer pasted in [#740](https://github.com/Gr33ndev/OpenAmpere/issues/740) |
| The power registers are in W and their OBIS codes use lowercase hex, e.g. `01-00:4c.07.00*ff` next to `10.07.00`, `24.07.00` and `38.07.00`. | confirmed | same |
| The answer also has `__typename` (`iometer.reading.v1`) and an `installationId`. | confirmed | same |

## Decisions in OpenAmpere

| Decision | Why | Issue/PR |
|---|---|---|
| A provider of the grid meter values like a customer portal, with the address of the Bridge instead of a login. | The values serve the same purpose: comparing the advance payments with the meter the operator bills by. | [#740](https://github.com/Gr33ndev/OpenAmpere/issues/740) |
| Read `/v1/reading` every five minutes, one request at a time. | Enough for the midnight counters; leaves the Bridge's few request slots to other clients. | [#740](https://github.com/Gr33ndev/OpenAmpere/issues/740) |
| The counter at midnight is interpolated between the last reading before and the first after it, only if they are at most an hour apart; otherwise the day stays unknown, never 0. A lower counter than before (a new meter) bridges no midnight. | A day's energy is the difference of its two midnight counters; a long gap would spread energy over the wrong day. | [#740](https://github.com/Gr33ndev/OpenAmpere/issues/740) |
| The midnight counters are kept in the database (meta `grid_meter_state_iometer`) for about 400 days; the meter number and the `installationId` are not stored. | Survives restarts; both identify the installation and are not needed. | [#740](https://github.com/Gr33ndev/OpenAmpere/issues/740) |
| Only an address in the home network is accepted; redirects and proxies are not followed. | The Bridge is a local device; OpenAmpere must not be made to fetch from the internet. | [#740](https://github.com/Gr33ndev/OpenAmpere/issues/740) |
| Readings are recorded at OpenAmpere's own time; the Bridge's `time` only tells whether a reading is new. No new reading for over an hour, by OpenAmpere's clock, is shown as an error. | Otherwise every day would stay unknown unnoticed; a Bridge clock that is off or jumps back must neither block fetches, skip readings nor move energy into another day. | [#747](https://github.com/Gr33ndev/OpenAmpere/pull/747) |
| Facts only from the maker's documentation, no code taken over. | Own words. | [#740](https://github.com/Gr33ndev/OpenAmpere/issues/740) |

## Open questions

- Whether OpenAmpere's daily values match the meter on a real system; not yet tested
  ([#740](https://github.com/Gr33ndev/OpenAmpere/issues/740)).
- Whether `meter.reading.time` stays the same while the Core gets no new reading from the meter, or moves on.
- Whether a meter without the PIN entered sends whole kWh only (one meter with the PIN sent 0.1 Wh).

## Sources

- IOmeter, public repository "iometer-local-api-example", `doc/api.md` (local HTTP API). Facts only, in own words.
- Home Assistant, documentation of the IOmeter integration (firmware requirement).
