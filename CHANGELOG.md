# Changelog

The newest version is at the top.

## 1.0.0-beta.1 (2 January 2027)

- **First beta of version 1.0.** It works every day on a Qashqai e-POWER 2026, and the owner of a Leaf 2026 reports that most sensors work there too. It stays a beta while other cars are tried: [tell us about yours](https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J/issues/new?template=car_report.yml).
- **The integration works exactly as in 0.10.0-beta.19**: only the number changes. You update as usual, with nothing to set up again.
- From now on this fork has its own version numbers. Before, the first part was the version of the original integration, which is still 0.10.0.
- The charge limit and the number of active charge schedules are now confirmed on a Leaf 2026, thanks to [@FirstRulez](https://github.com/FirstRulez) ([#3](https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J/issues/3)). The days and times of a schedule were not seen on a car yet.

## 0.10.0-beta.19 (2 January 2027)

- **Electric cars: reads the charge limit and the charging schedules**, if Nissan gives them for the car. The sensors appear only then. The addresses come from the app and no car has confirmed them yet: the diagnostics file now says what each one answered, without the times. Nothing is sent to the car. If you have an electric Nissan, please tell us whether the two sensors appear, or [send the diagnostics file](https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J/issues).
- Cars without a plug, like the e-POWER ones, do not change.

## 0.10.0-beta.18 (1 January 2027)

- **The change of beta.17 to "Temperature updated" now applies only to the Qashqai J12**, the only model where the problem was seen. All other cars, like the Leaf, show the time sent by Nissan again, as before. If your parked car also shows an old temperature with a new time, please [open an issue](https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J/issues).

## 0.10.0-beta.17 (1 January 2027)

- **"Temperature updated" no longer shows a new time for an old temperature.** With the car parked, *Update data* can bring back the temperature of the last trip with the time of now. On cars without remote climate the time now moves only when the temperature changes.
- Those cars cannot be asked for a new temperature: on a Qashqai e-POWER 2026 Nissan refuses the request.

## 0.10.0-beta.16 (31 December 2026)

- The event `nissan_connect_push` now also has the result of a command, in `actionStatus`: for example `COMPLETED` or `REJECTED`. So an automation can tell you whether the command worked.

## 0.10.0-beta.15 (31 December 2026)

- **Each push message now fires the event `nissan_connect_push`**, for your own automations, for example to be told on the phone. It says the kind of message, never its content. See [Push messages](README.md#push-messages), with an example.

## 0.10.0-beta.14 (31 December 2026)

- **Cars without an engine oil range, like the Leaf 2026, no longer get two wrong sensors.** They send 65534 km for "no value", and the service due mileage was that number added to the odometer. Found in the diagnostics file of [#2](https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J/issues/2).
- If you already have the two sensors on such a car, they stay as "no longer provided" and you can delete them.

## 0.10.0-beta.13 (31 December 2026)

- **First report from a Leaf 2026** (UK), thanks to [@FirstRulez](https://github.com/FirstRulez) ([#2](https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J/issues/2)): most sensors work.
- The service due mileage now follows the setting for miles, like the other distances.
- Electric cars: the daily and monthly efficiency are now shown in km/kWh or mi/kWh, not as a distance in km or miles. Home Assistant may ask what to do with their old statistics, because the unit changes.
- Both also apply to sensors you already have. A unit you chose yourself in the settings of a sensor is kept.

## 0.10.0-beta.12 (31 December 2026)

- **The push messages now need no file**: just turn them on in the options. The option shows for everybody, still off by default and experimental. See [Push messages](README.md#push-messages).
- The file `nissan_connect_push.json` is optional now. If there is one, its values are used.
- The option is translated into all eleven languages.

## 0.10.0-beta.11 (31 December 2026)

**An important step: Home Assistant can now receive the push messages of Nissan**, not only ask for news every few minutes.

- New option, off by default and experimental: when an alert comes or a command ends, the new data is read right away. On a Qashqai e-POWER 2026 it was there 7 seconds after flashing the lights from the app. A real alert was not seen yet.
- In this version it needs a file with the push project of the app. Not any more from beta.12.
- The library it needs installs itself, only when the option is on. It needs Home Assistant 2025.6 or later; the rest of the integration still works on earlier versions.
- Turning the option off, or deleting the integration, removes the registration from your Nissan account.
- The diagnostics file shows whether the connection is open and the kinds of the last messages, never their content.

## 0.10.0-beta.10 (31 December 2026)

- Area limits: only the fields the app uses are sent. Nissan did not keep an area sent by beta.9.
- Two changes of the limits sent together now wait for each other.
- Setting and removing the speed limit, the curfew and an area works on a Qashqai e-POWER 2026.

## 0.10.0-beta.9 (31 December 2026)

- **Set the speed limit, the curfew and the area limits** from Home Assistant, with four new actions: see [Setting the limits](README.md#setting-the-limits).

## 0.10.0-beta.8 (31 December 2026)

- **Lock and unlock the doors**, off by default: see [Remote lock](README.md#remote-lock). Only for the recent cars that do it without the PIN of the app. **Works on a Qashqai e-POWER 2026**, both ways. Not tried on other cars with this integration.

## 0.10.0-beta.7 (31 December 2026)

- Yearly distance, trips, driving time and fuel used. They add up the monthly figures of Nissan since 1 January, because the yearly summary of Nissan stopped halfway on one car.

## 0.10.0-beta.6 (31 December 2026)

- Better support for the other Nissan cars, see [Tested vehicles](README.md#tested-vehicles). Not tested on those cars yet.
- The battery is read from the version of the Nissan service that suits the car, with the others as a fallback. This is for the Leaf 2026 and the Townstar EV.
- Electric cars that list their services with new numbers are recognised as electric, and no longer get empty fuel sensors.
- An unclear charging code is shown as unknown. Before, "Charging" could stay at the previous value.
- Petrol cars that report 0 litres with range left show an unknown quantity, from the work of jmrplens in [#191](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/191).
- New form to report how the integration works on your car.

## 0.10.0-beta.5 (31 December 2026)

- Sensors are now also created after the start, as soon as their data arrives. Before, if Nissan did not answer while Home Assistant was starting, some of them stayed unavailable until the next restart.
- Electric cars: a missing charging or plug status is now unknown, not "not charging".
- The diagnostics file lists the numbers of the active services that the integration does not use, to help with other models.
- These three come from the work of apbarratt in [#170](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/170).

## 0.10.0-beta.4 (31 December 2026)

- New sensor for the hazard lights, from data that was already read.
- API notes: more endpoints tried, with what they answer.

## 0.10.0-beta.3 (31 December 2026)

- New sensors for the four doors and the trunk: open or closed. They use data that was already read, so there are no more requests to Nissan.
- A door the car does not report is now unknown instead of closed.

## 0.10.0-beta.2 (31 December 2026)

- Issues are now open in this repository, and Home Assistant links to them. Nothing else changes from beta.1.

## 0.10.0-beta.1 (31 December 2026)

- First numbered version: updates are now offered only when a new version is published.
- New **Last trip** sensor, with the single trips of the last 10 days.
- When Nissan sends two totals for the same day, the one with most trips is used: one of them can miss trips.
- The limits set in the app are requested only when the car has one of those services active, so there are no more repeated warnings in the log.
- The list of the latest notifications is no longer stored in the Home Assistant database.
- The diagnostics file no longer contains the limits set in the app, which can hold the address of a zone. **Do not share files downloaded with an earlier version of this fork.**
- Tyre pressures and warning lamps now come from a single request to Nissan (suggested by paoloavezzano).
- The names of the new entities are translated into all eleven languages.
- Danish and Norwegian now work: their files had codes that Home Assistant does not use (`dk` and `no` instead of `da` and `nb`).
- API notes extended with reports from two more Qashqai owners.
- The repository has a new name: `HomeAssistant-NissanConnect-Beta-J`. The old address redirects here.

## 25 December 2026

- Tyre pressures and warning lamps are read from version 2 of the Nissan health report, with version 1 as a fallback.

## 22 December 2026

- "Temperature updated" now follows the real changes of the interior temperature.
