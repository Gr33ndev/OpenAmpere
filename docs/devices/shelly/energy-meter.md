# Shelly energy meters (Pro 3EM, Pro EM, 3EM-63 Gen3, EM Gen3, 3EM and EM of the first generation)

> **Not official manufacturer information.** Compiled by the OpenAmpere contributors; can be incomplete or wrong. No
> affiliation with the manufacturers named here, not legal advice. See [Device knowledge](../README.md).

**Applies to:** Shelly energy meters of the second generation and newer with an `EM` or `EM1` component, e.g. a Shelly
Pro 3EM in the supply of a heat pump, and the first-generation Shelly 3EM (SHEM-3) and Shelly EM (SHEM) with their
older HTTP API · **OpenAmpere:** measuring devices, `src/openampere/submeters.py` · **Support:**
read only (power), never switched · **Confirmed on a real device:** partly (a Pro 3EM in the three-phase profile in
front of a heat pump, and two first-generation 3EM; the one-phase profile and the other models not)

## Summary

- OpenAmpere reads the active power of a meter that sits in the supply of one device and shows that device on its own
  in the energy flow, on the devices tab and in the device history.
- The device stays part of the house load the inverter measures: the household is what the devices do not use, so
  nothing is counted twice.
- OpenAmpere only reads the meter. Switching a heat pump (SG Ready) is done with a relay set up as a switched device
  ([topics/consumers.md](../topics/consumers.md)), also when the relay is part of the same Shelly.
- A meter that does not answer counts 0 W and shows an error, never an old value.

## Behaviour

| Fact | Status | Source |
|---|---|---|
| In the three-phase profile (the default of the Pro 3EM) `GET http://<address>/rpc/EM.GetStatus?id=<id>` answers with `total_act_power`, the active power of all phases in W. | documented | Shelly Gen2 API documentation, components EM and Pro 3EM |
| In the one-phase profile there is one `EM1` component per channel; `GET http://<address>/rpc/EM1.GetStatus?id=<id>` answers with `act_power` in W. | documented | Shelly Gen2 API documentation, components EM1 and Pro 3EM |
| `EMData.GetStatus` holds the energy counters (`total_act`, `total_act_ret` in Wh). | documented | Shelly Gen2 API documentation, component EMData; tested by the owner in [discussion #741](https://github.com/Gr33ndev/OpenAmpere/discussions/741) |
| `EM.GetStatus?id=0` and `EMData.GetStatus?id=0` answer locally without a login on a Pro 3EM in front of a heat pump. | confirmed | Owner's test described in [discussion #741](https://github.com/Gr33ndev/OpenAmpere/discussions/741) |
| OpenAmpere 0.48.0 reads a Pro 3EM in the three-phase profile (`EM`, channel 0) in front of a heat pump: the power in the energy flow matched the manufacturer's app, and the history is stored. | confirmed | Owner's report in [discussion #741](https://github.com/Gr33ndev/OpenAmpere/discussions/741), [#761](https://github.com/Gr33ndev/OpenAmpere/issues/761) |
| The first generation has no RPC API: a Shelly 3EM (SHEM-3) answers OpenAmpere's request for `EM.GetStatus` with HTTP 404. | confirmed | Owner's report in [#778](https://github.com/Gr33ndev/OpenAmpere/issues/778) |
| OpenAmpere 0.49.0 reads a first-generation Shelly 3EM; one of the two owners has it in front of a heat pump. | confirmed (two devices) | Owners' reports in [discussion #741](https://github.com/Gr33ndev/OpenAmpere/discussions/741) |
| On a first-generation Shelly 3EM `GET http://<address>/status` holds `total_power`, the sum of its three channels in W, and `emeters`, one entry per channel. The Shelly EM has two channels and no `total_power`. | documented | Shelly Gen1 API documentation, Shelly 3EM and Shelly EM |
| `GET http://<address>/emeter/<n>` answers with `power` (W), `voltage`, `is_valid` (whether the channel measures properly) and the energy counters `total` and `total_returned` (Wh). The parameter `reset_totals` clears the counters; OpenAmpere never sends it. | documented | Shelly Gen1 API documentation, Shelly 3EM and Shelly EM |

## Decisions in OpenAmpere

| Decision | Why | Issue/PR |
|---|---|---|
| Measuring devices are a list of their own, apart from the switched devices; nothing in that list is ever switched, and it has no place in the surplus order. | A meter must not become a switch by mistake, e.g. the SG Ready relay of the same Shelly. | [#751](https://github.com/Gr33ndev/OpenAmpere/issues/751) |
| The power is read with every check of the surplus (every 5 to 15 s) and recorded like the power of the other devices; the energy of a day comes from those records, not from the meter's counters. | One way for all devices, and the history shows the device like a wallbox or heating rod. | [#751](https://github.com/Gr33ndev/OpenAmpere/issues/751) |
| A failed reading, a reading older than 2 minutes and a negative power count 0 W. | No old value is shown as current; a device in the house load draws power, it does not feed in. | [#751](https://github.com/Gr33ndev/OpenAmpere/issues/751) |
| A meter can be linked to the switched device it measures (e.g. the SG Ready relay of the same heat pump). That device then shows the measured power instead of the entered one, and the meter is not listed again; without a fresh reading the entered power counts and that device's card shows the meter's error. A meter linked to a disabled or removed switched device is listed on its own again (the history then has it under the meter's name). The surplus control still calculates with the entered power. | The relay and the meter in front of the same heat pump would otherwise both be subtracted from the house load, and the history would count the heat pump twice. | [#751](https://github.com/Gr33ndev/OpenAmpere/issues/751) |
| Measured devices come first in the device list, so the energy flow (which shows at most four devices) includes them. | The heat pump in the energy flow is the point of the feature. | [#751](https://github.com/Gr33ndev/OpenAmpere/issues/751) |
| A Shelly that asks for a password (HTTP 401) is reported with a hint to switch the password protection off; OpenAmpere sends no credentials. | Read only, nothing to protect against OpenAmpere; no password to store. | [#751](https://github.com/Gr33ndev/OpenAmpere/issues/751) |
| Only a host name or an IP address is accepted (port 80); errors are shown in fixed words, without the address. | The address becomes part of the URL that is read. | [#751](https://github.com/Gr33ndev/OpenAmpere/issues/751) |
| The owner chooses the generation; OpenAmpere does not guess it. When a device does not know the request (HTTP 404), the message names the entries for the first generation. | One request per reading and no second one to a device that is something else. | [#778](https://github.com/Gr33ndev/OpenAmpere/issues/778) |
| When a first-generation Shelly marks a channel as not valid, that is an error, also for the sum of a 3EM. | The sum would be too low without a sign of it. | [#778](https://github.com/Gr33ndev/OpenAmpere/issues/778) |

## Open questions

- The one-phase profile (`EM1`) and the Pro EM, 3EM-63 Gen3 and EM Gen3 have not been confirmed with OpenAmpere on a
  real system yet ([#761](https://github.com/Gr33ndev/OpenAmpere/issues/761)).
- Whether a Shelly with a login set up (digest authentication) needs to be supported.
- The first-generation Shelly EM is built from the documentation and not confirmed on a real device yet
  ([#778](https://github.com/Gr33ndev/OpenAmpere/issues/778)). Also open: whether a channel without a clamp is marked as not valid.

## Sources

- Shelly's public Gen2 API documentation: components EM, EM1, EMData and the device page of the Pro 3EM.
- Shelly's public Gen1 API documentation: Shelly 3EM and Shelly EM, `/status` and `/emeter/{index}`.
- [Discussion #741](https://github.com/Gr33ndev/OpenAmpere/discussions/741) and
  [#751](https://github.com/Gr33ndev/OpenAmpere/issues/751).
