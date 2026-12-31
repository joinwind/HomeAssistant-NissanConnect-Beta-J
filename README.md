# NissanConnect for Home Assistant (Beta J)

An unofficial integration for NissanConnect vehicles in Europe. This is a **personal beta fork** of [dan-r/HomeAssistant-NissanConnect](https://github.com/dan-r/HomeAssistant-NissanConnect), version 0.10.0, with extra sensors and support for recent cars.

Most of the additions are open as pull requests to the original project. **If you do not need them, use the [original integration](https://github.com/dan-r/HomeAssistant-NissanConnect).**

Neither project has any affiliation with Nissan. Nothing in the Nissan API is officially documented, so it can change without notice.

_This integration is only for vehicles that use the NissanConnect Services / MyNISSAN app in Europe, not NissanConnect EV or any other app. North America uses a completely different API and is not supported._

## What this fork adds

| Addition | Pull request |
|---|---|
| **Recent cars** that list their services with new numbers (for example the Qashqai 2026): location, locks, horn and lights, temperature and trips are detected | [#180](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/180) |
| **Tyre pressures** and tyre pressure warning | [#181](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/181) |
| **Windows, lock of each door, trunk lock** and **engine oil range** | [#182](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/182) |
| **Speed limit, curfew and area limits** set in the app | [#183](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/183) |
| **Last notification** sent by the car | [#184](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/184) |
| **Warning lamps** and **engine hood** | [#185](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/185) |
| **Notes on the Nissan API**: servers, service numbers, endpoints | [#186](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/186) |
| **When the interior temperature really changed** | [#188](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/188) |
| **The complete trip total** when Nissan sends more than one for the same period | [#194](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/194) |
| **Last trip**: real end time and distance of each trip of the last 10 days | only here; similar to [#192](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/192) and [#193](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/193) by other authors |
| **Driving time, fuel used, consumption and average speed**, per day and per month | only here |
| **Doors and trunk** open or closed, **hazard lights** | only here; similar to [#170](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/170) by another author |
| **Lock and unlock the doors** on recent cars, off by default | only here; similar to [#111](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/111) by another author, which works on a Patrol Y63 |
| **Set the speed limit, curfew and area limits** from Home Assistant | only here |
| **Service due mileage**, climate control state, times of the latest location and door data | only here |

[#189](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/189) fixes the unit tests of the original project.

### Latest news

**31 December 2026, version 0.10.0-beta.10**
- Area limits: only the fields the app uses are sent. Nissan did not keep an area sent by beta.9.
- Two changes of the limits sent together now wait for each other.
- Setting the speed limit, the curfew and an area works on a Qashqai e-POWER 2026. Removing a limit was not tried yet.

**31 December 2026, version 0.10.0-beta.9**
- **Set the speed limit, the curfew and the area limits** from Home Assistant, with four new actions: see [Setting the limits](#setting-the-limits).

**31 December 2026, version 0.10.0-beta.8**
- **Lock and unlock the doors**, off by default: see [Remote lock](#remote-lock). Only for the recent cars that do it without the PIN of the app. **Works on a Qashqai e-POWER 2026**, both ways. Not tried on other cars with this integration.

**31 December 2026, version 0.10.0-beta.7**
- Yearly distance, trips, driving time and fuel used. They add up the monthly figures of Nissan since 1 January, because the yearly summary of Nissan stopped halfway on one car.

**31 December 2026, version 0.10.0-beta.6**
- Better support for the other Nissan cars, see [Tested vehicles](#tested-vehicles). Not tested on those cars yet.
- The battery is read from the version of the Nissan service that suits the car, with the others as a fallback. This is for the Leaf 2026 and the Townstar EV.
- Electric cars that list their services with new numbers are recognised as electric, and no longer get empty fuel sensors.
- An unclear charging code is shown as unknown. Before, "Charging" could stay at the previous value.
- Petrol cars that report 0 litres with range left show an unknown quantity, from the work of jmrplens in [#191](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/191).
- New form to report how the integration works on your car.

**31 December 2026, version 0.10.0-beta.5**
- Sensors are now also created after the start, as soon as their data arrives. Before, if Nissan did not answer while Home Assistant was starting, some of them stayed unavailable until the next restart.
- Electric cars: a missing charging or plug status is now unknown, not "not charging".
- The diagnostics file lists the numbers of the active services that the integration does not use, to help with other models.
- These three come from the work of apbarratt in [#170](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/170).

**31 December 2026, version 0.10.0-beta.4**
- New sensor for the hazard lights, from data that was already read.
- API notes: more endpoints tried, with what they answer.

**31 December 2026, version 0.10.0-beta.3**
- New sensors for the four doors and the trunk: open or closed. They use data that was already read, so there are no more requests to Nissan.
- A door the car does not report is now unknown instead of closed.

**31 December 2026, version 0.10.0-beta.2**
- Issues are now open in this repository, and Home Assistant links to them. Nothing else changes from beta.1.

**31 December 2026, version 0.10.0-beta.1**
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

**25 December 2026**
- Tyre pressures and warning lamps are read from version 2 of the Nissan health report, with version 1 as a fallback.

**22 December 2026**
- "Temperature updated" now follows the real changes of the interior temperature.

## Tested vehicles

The integration is for the Nissan cars that work with the MyNISSAN app in Europe, not for one model. It reads the services that your car lists and creates only the sensors your car has data for.

I own **one car**, so I cannot test the others. This is what is known today:

| Car | State in this fork |
|---|---|
| Qashqai J12 e-POWER, 2026 (Nissan lists it as model year 2025) | **Tested** every day |
| Qashqai J12 petrol 2021, Qashqai e-POWER 2023 | **Partly tested**: their owners checked parts of the same data, see the [differences between the cars](docs/nissan-eu-api.md#differences-between-cars) |
| Leaf 2022, Ariya, X-Trail 2024, Juke 2021, Micra EV 2025 | Tested by others with the **original integration**, not with this fork |
| Leaf 2026 | **Expected, not tested**: battery level, range and charging, from the reports in [#137](https://github.com/dan-r/HomeAssistant-NissanConnect/issues/137) and [#170](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/170) |
| Townstar EV | **Expected, not tested**: battery level, range and charging, from [#110](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/110) |
| Other recent cars with renumbered services (other Qashqai, Ariya 2025 or later, Patrol Y63) | **Expected, not tested**: location, locks, trips. The climate command of the Patrol is not included |

Known limit: on the Micra EV "Charging" can stay unknown, because Nissan sends the same code while the car charges and while it does not ([#187](https://github.com/dan-r/HomeAssistant-NissanConnect/issues/187)).

**Do you have another Nissan?** [Report your car](https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J/issues/new?template=car_report.yml), also if everything works.

## Installation

> [!WARNING]
> **This fork and the original integration cannot be installed together.** To Home Assistant they are the same integration (`nissan_connect`) and use the same folder. If you already have the original one, follow [Switching from the original integration](#switching-from-the-original-integration).

### With the Marketplace (HACS)

[![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=joinwind&repository=HomeAssistant-NissanConnect-Beta-J&category=integration)

This button needs Home Assistant 2026.11 or later, where HACS became the built-in Marketplace. On earlier versions [use this link](https://my.home-assistant.io/redirect/hacs_repository/?owner=joinwind&repository=HomeAssistant-NissanConnect-Beta-J&category=integration). Both offer to add this repository. To do it by hand:

1. In the Marketplace choose **Add from link** (in HACS: menu ⋮ > **Custom repositories**), and add this address as an **Integration**:

   ```text
   https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J
   ```
2. Install **NissanConnect [EU]** by joinwind.
3. Restart Home Assistant.

The versions are the [releases](https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J/releases) of this fork. The first part of the number is the version of the original integration it is based on.

### Switching from the original integration

HACS does not replace one with the other, so the integration has to be deleted and added again. Tested on Home Assistant 2026.12.4 on 31 December 2026: all 49 entities came back with the same IDs, and the history was kept.

1. Make a backup of Home Assistant. Take note of the intervals in the options of the integration.
2. In *Settings > Devices & services*, open NissanConnect and delete it (⋮ > **Delete**).
3. In HACS, remove the original NissanConnect.
4. Install this fork as above, and restart Home Assistant.
5. Add NissanConnect again **with the same email address**: this is what lets the entities find their old IDs.
6. Set the intervals again in the options.

To go back to the original, follow the same steps the other way round. The entities added by this fork will then no longer be available.

### Manual

1. Make a backup of Home Assistant.
2. Download the source code (zip) of the [latest release](https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J/releases/latest).
3. Copy the `custom_components/nissan_connect` folder into `<config directory>/custom_components`, replacing the files of the original one if present.
4. Restart Home Assistant.

If you copy the files by hand over an original integration installed with HACS, HACS keeps following the original. Do not install its updates: they overwrite this version.

## Setup

From *Settings > Devices & services*, add the **NissanConnect** integration and sign in with your app account.

### Update times

- **Polling** wakes up the car, which then sends new data. It is off by default (0); set an interval in the options to turn it on.
- **Update** only fetches from Nissan what it already has. The car is not woken up.

| Option | Default |
|---|---|
| Polling interval | 0 (off) |
| Polling interval while charging | 15 minutes |
| Update interval | 10 minutes |
| Daily, monthly and yearly statistics, and the last trip | 60 minutes |

With the climate control on, polling is once per minute. To spare the 12 V battery, an electric car that stays plugged in without charging goes back to the normal polling interval after 4 updates.

## Entities

An entity appears only if your car sends that data. **★** marks the ones added by this fork.

### Sensors

| Group | Entities |
|---|---|
| Fuel and range | Fuel range, fuel quantity (combustion only), fuel level, range with AC on / off |
| Electric cars | Battery level, charge time (3 kW, 6 kW or adaptive), daily and monthly efficiency |
| Trips | Daily and monthly distance and number of trips; **★** the same for the year, and last trip |
| Trip figures (not on electric cars) | **★** Daily and monthly driving time, fuel used, average consumption, average speed; driving time and fuel used of the year |
| Maintenance | Odometer; **★** engine oil range (distance left to the next service), service due mileage (odometer reading when it is due) |
| Tyres | **★** Pressure of each of the four tyres, in bar |
| Temperature | Internal, external |
| Limits set in the app | **★** Speed limit, curfew, area limits |
| Times | Last updated; **★** location, doors and temperature updated, last notification |

### Binary sensors

| Group | Entities |
|---|---|
| Doors | Doors locked; **★** lock of each door and of the trunk |
| Openings | **★** Four doors, trunk, four windows, engine hood |
| Warnings | **★** Warning lamps, tyre pressure warning, hazard lights |
| Climate | **★** Climate control running |
| Electric cars | Plugged in, charging |

### Other entities

- **Climate**, if the car has remote climate control.
- **Device tracker** with the position of the car.
- **Buttons**: update data, flash lights, honk horn, start charge.
- **★ Lock** of the doors, only if you turn it on.

### Remote lock

Turn on *Lock and unlock the doors* in the options of the integration. The lock appears only if the car is on the newest connected platform (`ccsGen` 1 in the diagnostics file) and has services 878 and 886. Older cars need the PIN of the app and are not supported here: for those, see [#122](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/122).

- **Whoever controls your Home Assistant can open the car.** Turn it on only if you need it, and think twice before you expose the lock to voice assistants or put unlocking in an automation.
- **Unlock code**, optional: Home Assistant asks for it to unlock. It protects the button, not the server: an administrator of Home Assistant can change it.
- In the app, a phone must be registered by email before it can unlock. The command itself does not carry the phone on these cars, so the integration does not register anything. On a Qashqai e-POWER 2026 Nissan accepted both commands this way; on another car it could refuse them.
- Expect to wait: on that car the confirmation took 30 seconds to unlock and 7 to lock.
- A command is sent once and never repeated. The lock shows the state that Nissan reports, and gives an error if the car refuses or does not confirm.

### Setting the limits

For the cars that have the speed, curfew and area alerts of the app. The actions are in *Developer tools > Actions*, and can be used in scripts and automations:

| Action | What it sets |
|---|---|
| `nissan_connect.set_speed_limit` | 5 to 200 km/h, in steps of 5. Up to three limits |
| `nissan_connect.set_curfew` | The hours in which driving is **allowed**: the alert comes when the car is driven outside of them. One curfew |
| `nissan_connect.set_area_limit` | A circle of 1 to 650 km around a zone of Home Assistant, with an alert outside or inside of it. Up to three areas |
| `nissan_connect.remove_limit` | Removes one of them |

- An existing limit with the same number is replaced, also when it was made in the app.
- The change is read back from Nissan. If it does not show within a minute and a half, the action gives an error.
- Nissan keeps the hours of the curfew in UTC, so they may move by one hour when daylight saving time changes. Set the curfew again then.
- For an area, Nissan receives the position and the name of the zone, as when you set it in the app.
- The alerts themselves are sent by Nissan to the app.
- Tried on a Qashqai e-POWER 2026: Nissan listed each of the three limits 25 to 35 seconds later. Removing a limit was not tried yet.

### Good to know

- **Internal temperature** is the last one the car measured, not the current one. On a Qashqai e-POWER 2026 it changes during a trip, and when you press *Update data*: with the car parked, the new value came about 20 seconds later. Locking or unlocking does not refresh it, and the car can send other data without it. So look at **Temperature updated** for its time, not at *Last updated*. Other cars may behave differently.
- **Last trip** shows when the latest trip ended. Its `recent` attribute lists the trips of the last 10 days with end time and distance, useful for a trip diary. Nissan does not send the start, the fuel or the position of a single trip, and now and then a trip of 0 km appears.
- **Last notification** shows only the kind and the time of the messages, never their text, which can hold addresses.
- **Area limits** has the position and the address of each zone as attributes. Pull request #183 leaves them out; here they are kept. Mind this when you share your screen or your data.
- **Fuel quantity** can be 0 or missing on some cars even with fuel in the tank.
- Remote engine start is not available.

## Documentation

- [Notes on the NissanConnect EU API](docs/nissan-eu-api.md)
- How this fork is organised, for whoever continues the work: [English](docs/HANDOFF.en.md), [Italian](docs/HANDOFF.md)

## Reporting problems

- **A question, an idea, or a dashboard to show:** use the [Discussions](https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J/discussions).
- **Something added by this fork:** open an [issue here](https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J/issues).
- **Something that also happens with the original integration:** open an [issue in the original project](https://github.com/dan-r/HomeAssistant-NissanConnect/issues). Please do not report there problems that you only see with this fork.

It helps to attach the diagnostics: *Settings > Devices & services > NissanConnect > ⋮ > Download diagnostics*. Your email address, password, VIN, registration, nickname, location and the limits set in the app are removed from the file.

## Translations

English, Danish, Dutch, French, German, Italian, Norwegian, Polish, Portuguese, Russian and Spanish.

Except for English and Italian, the names of the entities added by this fork were translated with the help of an AI assistant and not yet checked by native speakers. If something sounds wrong, please say so.

## Credits

- [dan-r](https://github.com/dan-r), author of the [original integration](https://github.com/dan-r/HomeAssistant-NissanConnect), and everyone who contributed to it.
- [mitchellrj](https://github.com/mitchellrj/kamereon-python) and [tobiaswk](https://github.com/Tobiaswk/dartnissanconnect), whose work the original is based on.
- [jmrplens](https://github.com/jmrplens), who found the list of single trips, and [paoloavezzano](https://github.com/paoloavezzano): they both tested the additions on their cars.
- [apbarratt](https://github.com/apbarratt), whose work for the Leaf 2026 gave this fork the late creation of sensors.
- [jonbevtrt](https://github.com/jonbevtrt), whose work for the Townstar showed how its battery is read.
- The additions were written with the help of [Claude Code](https://claude.com/claude-code).

License: see [LICENSE.md](LICENSE.md).
