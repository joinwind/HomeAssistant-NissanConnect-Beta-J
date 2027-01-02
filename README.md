# NissanConnect for Home Assistant (Beta J)

See your Nissan in Home Assistant: fuel or battery, position, doors, tyres, trips, warnings and more. It uses the same account as the MyNISSAN app (NissanConnect Services).

It is made for **all the Nissan cars that use this app in Europe**: petrol, e-POWER and electric, such as Qashqai, Ariya, Leaf, X-Trail, Juke and Micra. It shows only what your car offers. See [which cars were tested](#tested-vehicles).

Short presentation: [English](https://joinwind.github.io/HomeAssistant-NissanConnect-Beta-J/) · [Italiano](https://joinwind.github.io/HomeAssistant-NissanConnect-Beta-J/it.html)

**[Install](#installation)** · **[Set up](#setup)** · **[Does it work with my car?](#tested-vehicles)** · **[What's new](CHANGELOG.md)** · **[Get help](#reporting-problems)**

> [!NOTE]
> - **Europe only**, for cars that use the MyNISSAN app (NissanConnect Services). NissanConnect EV, other apps and North America are not supported.
> - This is a **personal beta fork** of [dan-r/HomeAssistant-NissanConnect](https://github.com/dan-r/HomeAssistant-NissanConnect), with more sensors and support for recent cars. If you do not need them, use the original.
> - It is unofficial and has no affiliation with Nissan. Nissan can change its service without notice.

> [!IMPORTANT]
> **New: push messages.** Until now Home Assistant could only ask Nissan for news every few minutes. It can now be told at once, like the app: on the tested car the new data was there 7 seconds after a command. It is experimental and off by default: [turn it on](#push-messages) in the options.

## What you can do

- **See the state of the car:** fuel or battery, range, odometer, doors, windows, locks, tyre pressures, warning lamps and next service.
- **Follow your trips:** distance, driving time, fuel used and consumption, per day, month and year, and the last trip.
- **Find the car** on the map of Home Assistant.
- **Send commands:** flash the lights, sound the horn and, on recent cars, [lock and unlock the doors](#remote-lock).
- **Set the alerts of the app:** [speed limit, curfew and area](#setting-the-limits).
- **Get the news in seconds** instead of minutes, with the [push messages](#push-messages) (experimental).

What you get depends on the car: see the [full list of entities](#entities).

![Example dashboard with doors, range, odometer, trips and consumption](https://joinwind.github.io/HomeAssistant-NissanConnect-Beta-J/img/dashboard-computer.webp)

<img src="https://joinwind.github.io/HomeAssistant-NissanConnect-Beta-J/img/telefono-auto.webp" width="300" alt="Example on a phone: state, lock and commands">

*Example dashboards, made by the author for a Qashqai, in Italian. They are not included in the integration. Position, dates and times are hidden. To make your own, copy the [ready examples](https://joinwind.github.io/HomeAssistant-NissanConnect-Beta-J/guide.html#dashboard).*

## Installation

> [!WARNING]
> **Do you already have the original NissanConnect integration?** The two cannot be installed together: follow [Switching from the original integration](#switching-from-the-original-integration) instead.

1. Press this button and confirm that you want to add the repository:

   [![Open your Home Assistant instance and open a repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=joinwind&repository=HomeAssistant-NissanConnect-Beta-J&category=integration)

   It needs Home Assistant 2026.11 or later. On earlier versions, with HACS installed, [use this link](https://my.home-assistant.io/redirect/hacs_repository/?owner=joinwind&repository=HomeAssistant-NissanConnect-Beta-J&category=integration).
2. Install **NissanConnect [EU]** by joinwind.
3. Restart Home Assistant.
4. Continue with the [setup](#setup).

Updates then appear in Home Assistant like those of any other integration.

<details>
<summary><b>The button does not work: add the repository by hand</b></summary>

In the Marketplace choose **Add from link** (in HACS: menu ⋮ > **Custom repositories**), and add this address as an **Integration**. Then go on from step 2.

```text
https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J
```

</details>

<details>
<summary><b>Install without the Marketplace or HACS</b></summary>

1. Make a backup of Home Assistant.
2. Download the source code (zip) of the [latest release](https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J/releases/latest).
3. Copy the `custom_components/nissan_connect` folder into `<config directory>/custom_components`, replacing the files of the original one if present.
4. Restart Home Assistant.

If you copy the files by hand over an original integration installed with HACS, HACS keeps following the original. Do not install its updates: they overwrite this version.

</details>

### Switching from the original integration

To Home Assistant the two are the same integration (`nissan_connect`) and use the same folder. HACS does not replace one with the other, so the integration has to be deleted and added again. Tested on Home Assistant 2026.12.4 on 31 December 2026: all 49 entities came back with the same IDs, and the history was kept.

1. Make a backup of Home Assistant. Take note of the intervals in the options of the integration.
2. In *Settings > Devices & services*, open NissanConnect and delete it (⋮ > **Delete**).
3. In HACS, remove the original NissanConnect.
4. Install this fork as above, and restart Home Assistant.
5. Add NissanConnect again **with the same email address**: this is what lets the entities find their old IDs.
6. Set the intervals again in the options.

To go back to the original, follow the same steps the other way round. The entities added by this fork will then no longer be available.

## Setup

1. Go to *Settings > Devices & services* and choose **Add integration**.
2. Search for **NissanConnect** and sign in with the email address and password of your MyNISSAN app.

The car and its entities then appear. In the options of the integration you can change how often they are updated.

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

## Tested vehicles

The integration is for the Nissan cars that work with the MyNISSAN app in Europe, not for one model. It reads the services that your car lists and creates only the sensors your car has data for.

I own **one car**, so I cannot test the others. This is what is known today:

| Car | State in this fork |
|---|---|
| Qashqai J12 e-POWER, 2026 (Nissan lists it as model year 2025) | **Tested** every day |
| Qashqai J12 petrol 2021, Qashqai e-POWER 2023 | **Partly tested**: their owners checked parts of the same data, see the [differences between the cars](docs/nissan-eu-api.md#differences-between-cars) |
| Leaf 2022, Ariya, X-Trail 2024, Juke 2021, Micra EV 2025 | Tested by others with the **original integration**, not with this fork |
| Leaf 2026 | **Partly tested**: its owner reports that most sensors work ([#2](https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J/issues/2)), and so do the charge limit and the number of active charge schedules ([#3](https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J/issues/3)) |
| Townstar EV | **Expected, not tested**: battery level, range and charging, from [#110](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/110) |
| Other recent cars with renumbered services (other Qashqai, Ariya 2025 or later, Patrol Y63) | **Expected, not tested**: location, locks, trips. The climate command of the Patrol is not included |

Known limit: on the Micra EV "Charging" can stay unknown, because Nissan sends the same code while the car charges and while it does not ([#187](https://github.com/dan-r/HomeAssistant-NissanConnect/issues/187)).

**Do you have another Nissan?** [Report your car](https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J/issues/new?template=car_report.yml), also if everything works.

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
- Tried on a Qashqai e-POWER 2026: Nissan listed each of the three limits 25 to 35 seconds later, and removed each one in about 6 seconds.

### Push messages

Nissan sends a message to its app when an alert comes or a command ends. With this option Home Assistant gets it too, and reads the new data right away. The normal updates go on as before, so nothing is lost if the messages stop.

**Tested on one car**, a Qashqai e-POWER 2026: flashing the lights and setting a speed limit were received within seconds. A real speed, curfew or area alert was not seen yet.

**To turn it on**

1. Go to *Settings > Devices & services > NissanConnect* and open its options (**Configure**).
2. Turn on *Receive Nissan's push messages* and confirm. Leave the password empty.

That is all: there is nothing else to install or to write. The library it uses installs itself at that moment. It needs Home Assistant **2025.6 or later**.

The first registration can take a few minutes: Google often refuses the first attempts, and the integration tries again by itself. To check it, download the [diagnostics](#reporting-problems) and look for `"connected": true` under `push`.

**Good to know before you do**

- Home Assistant is added to your Nissan account as another device. The app kept working on the tested phone. Turning the option off, or deleting the integration, removes only that device.
- This is not an official use of the service. The messages travel through Google's Firebase service, and the integration uses the same project identifiers as the MyNISSAN app, which are equal for everybody. Nissan can change them at any time: the messages would stop, and the normal updates go on.
- If that happens, the new values can be put in a file named `nissan_connect_push.json` in the configuration folder, with the fields `project_id`, `app_id`, `api_key`, `messaging_sender_id` and `app_name`. Normally you do not need it.
- The messages hold your VIN and user ID, and pass through Google as they do for the app. The integration uses them only as a bell: it does not store or log their content. The diagnostics file lists the kind of the last messages and the names of their fields.

For your own automations, each message also fires the event `nissan_connect_push`. It says what kind of message it was, in `kinds`, and the names of its fields, never their content. This tells your phone about every message:

```yaml
triggers:
  - trigger: event
    event_type: nissan_connect_push
actions:
  - action: notify.send_message
    target:
      entity_id: notify.your_phone
    data:
      title: Nissan
      message: "{{ trigger.event.data.kinds.values() | join(', ') or 'Message of an unknown kind' }}"
```

One command sends several messages. For a command, `kinds` has its `actionType`, for example `HORN_LIGHTS`, and its `actionStatus`: the app knows `CREATED`, `PENDING`, `COMPLETED`, `REJECTED` and `CANCELLED`, among others.

### Good to know

- **Internal temperature** is the last one the car measured, not the current one. On a Qashqai e-POWER 2026 it changes during a trip. With the car parked, *Update data* brings a new value only sometimes, and Nissan refuses a request for the temperature alone. Locking or unlocking does not refresh it, and the car can send other data without it. So look at **Temperature updated** for its time, not at *Last updated*. Other cars may behave differently.
- **Last trip** shows when the latest trip ended. Its `recent` attribute lists the trips of the last 10 days with end time and distance, useful for a trip diary. Nissan does not send the start, the fuel or the position of a single trip, and now and then a trip of 0 km appears.
- **Last notification** shows only the kind and the time of the messages, never their text, which can hold addresses.
- **Area limits** has the position and the address of each zone as attributes. Pull request #183 leaves them out; here they are kept. Mind this when you share your screen or your data.
- **Fuel quantity** can be 0 or missing on some cars even with fuel in the tank.
- Remote engine start is not available.

## Reporting problems

- **A question, an idea, or a dashboard to show:** use the [Discussions](https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J/discussions).
- **Something added by this fork:** open an [issue here](https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J/issues).
- **Something that also happens with the original integration:** open an [issue in the original project](https://github.com/dan-r/HomeAssistant-NissanConnect/issues). Please do not report there problems that you only see with this fork.

It helps to attach the diagnostics: *Settings > Devices & services > NissanConnect > ⋮ > Download diagnostics*. Your email address, password, VIN, registration, nickname, location and the limits set in the app are removed from the file.

## Differences from the original

Most of the additions are open as pull requests to the original project.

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
| **Push messages**: new data within seconds of an alert or a command | only here |
| **Service due mileage**, climate control state, times of the latest location and door data | only here |

[#189](https://github.com/dan-r/HomeAssistant-NissanConnect/pull/189) fixes the unit tests of the original project.

From 1.0.0 this fork has its own version numbers. It is based on version 0.10.0 of the original integration; until 0.10.0-beta.19 the first part of the number was the version of the original. All versions: [changelog](CHANGELOG.md) and [releases](https://github.com/joinwind/HomeAssistant-NissanConnect-Beta-J/releases).

## Documentation

- [Notes on the NissanConnect EU API](docs/nissan-eu-api.md)
- How this fork is organised, for whoever continues the work: [English](docs/HANDOFF.en.md), [Italian](docs/HANDOFF.md)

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
