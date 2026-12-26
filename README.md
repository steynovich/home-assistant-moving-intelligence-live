# Moving Intelligence Live for Home Assistant

Shows the live location of vehicles with a [Moving Intelligence](https://movingintelligence.com)
tracker in Home Assistant. Positions are pushed by the server while you drive,
so there is no polling delay.

> [!IMPORTANT]
> This is an unofficial integration. It is not made or supported by Moving
> Intelligence, and it uses the undocumented API of their web app. A change on
> their side can break it at any time.

Built to meet the Platinum rules of Home Assistant's Integration Quality Scale (self-assessed, not reviewed by Home Assistant)

## What you get

One device per vehicle, named after its brand and model, for example
"Volvo XC40". If only one of the two is known, that is the name, and if neither
is known it is "Vehicle". If several vehicles in your account have the same name,
each of them gets its Moving Intelligence ID added, for example
"Volvo XC40 (1234821)" and "Volvo XC40 (1234822)". The ID goes away again when
the name is no longer shared. A name that you gave a device yourself is kept.

| Entity | On by default | Updated | Notes |
| --- | --- | --- | --- |
| Device tracker | Yes | Live | The location of the vehicle and its accuracy, see [Location accuracy](#location-accuracy) |
| Speed | Yes | Live | |
| Heading | No | Live | Compass direction in degrees: 0 is north, 90 is east. Keeps the last direction when the vehicle stands still. See [below](#sensors-that-are-off-by-default) to turn it on |
| Engine | Yes | Live | On or off |
| Address | Yes | Live | Road, house number, postal code, city and country, see [Address](#address). Can be turned off in the [options](#options) |
| Last trip start | Yes | Live | When the current or last trip started |
| Last trip end | Yes | Live | When the last trip ended. Unknown while the engine is on |
| Last position | No | Live | When the tracker last reported its position. An old time can mean the vehicle is parked, or that the tracker has no reception. See [below](#sensors-that-are-off-by-default) to turn it on |
| Mileage | Yes | Every hour | Only if your subscription and permissions allow it |
| License plate | No | Every hour | Turn it on in the [options](#options). Only for vehicles that have one |
| Battery voltage | Yes | On request, or at your own interval | Unknown until the first reading. Periodic readings are off by default, see [Options](#options) |
| Read battery voltage | Yes | | Button that reads the battery voltage once |
| Battery health | Yes | After every reading | "Problem" after a reading of 12.0 V or lower, see [Battery health](#battery-health) |

There is also a device for the account, named "Moving Intelligence". It has
two buttons that apply to all vehicles, both on by default:

| Button | What it does |
| --- | --- |
| Refresh vehicles | Gets the list of vehicles and their mileage now, instead of at the next hourly refresh |
| Reconnect | Replaces the live connection, or retries right away if it is down |

Entity IDs are based on the device name, for example `sensor.volvo_xc40_speed`.
If you assign the device to an area, Home Assistant may put the area first, for
example `device_tracker.garage_volvo_xc40`. Check the entity IDs of your vehicle
before you use them in automations.

Entity IDs don't change when the name of a device changes, so they can still
contain an ID, such as `sensor.volvo_xc40_1234821_speed`. To get new ones, go to
**Settings > Devices & services > Devices**, select the device, and choose
**Recreate entity IDs** in the menu.

> [!WARNING]
> Automations, scripts and dashboards that use the old entity IDs stop working
> until you change them to the new ones.

Vehicles that are added to or removed from your account are added to or removed
from Home Assistant within an hour. The exception is when no vehicles are
left: an empty list is more likely a glitch than an account without any, so it is
ignored. If the last vehicle leaves your account, delete it by hand, and any others
that left at the same time:

1. Press **Refresh vehicles** on the Moving Intelligence device, or wait for the
   hourly refresh.
2. Go to **Settings > Devices & services > Devices** and select the vehicle.
3. Choose **Delete** in the menu.

A vehicle that Moving Intelligence still returns can't be deleted. A deleted
vehicle that returns to your account is added again.

### Sensors that are off by default

Heading and Last position can change with every position, and few people need them,
so they are off for newly added vehicles. To turn one on, go to
**Settings > Devices & services > Devices**, select the vehicle, choose the sensor
in the list of entities that are not shown, open its settings, and turn on
**Enabled**. It appears after about 30 seconds.

## Use cases

- See on the map where your vehicles are, and where a parked one was left.
- Get a message or run an automation when a vehicle leaves or arrives.
- Get a message when the engine starts while nobody should be driving.
- Keep an eye on the battery of a vehicle that stands still for a long time.
- Follow the mileage, for example to plan maintenance.

See [Examples](#examples) for automations.

## Supported vehicles

Any vehicle that you can see in the
[Moving Intelligence web app](https://app.movingintelligence.com) should work. It
is tested with cars. Motorcycles, boats and trailers should work too, but are
untested.

If you use it with another kind of vehicle, or if yours doesn't work, please open an
[issue](https://github.com/steynovich/home-assistant-moving-intelligence-live/issues).

## Data updates

- **Live:** Moving Intelligence pushes every new position over the live connection.
  How often that happens depends on the tracker. After every connection, the
  integration asks for the latest position of each vehicle.
- **Every hour:** the refresh gets the list of vehicles, their license plates and
  their mileage. Press **Refresh vehicles** to do it right away.
- **Battery voltage:** when you press **Read battery voltage** or use the action
  `homeassistant.update_entity`, or at the interval in the [options](#options).
  With periodic readings on, the voltage is also read when Home Assistant starts,
  when the options change and when the vehicle is added, unless the readings are
  [paused](#battery-health).

## Location accuracy

The device tracker has the attribute `gps_accuracy`, in metres. It is normally 0,
which means that the location comes from GPS. A higher number means that it is an
estimate, for example because the vehicle is in a garage without GPS reception.
The vehicle can then be about that many metres away from the location shown, and
the map draws a circle of that size around it.

> [!NOTE]
> By default, Home Assistant considers a vehicle to be in a zone as soon as this
> circle touches the zone. A large estimate can therefore wrongly show a vehicle
> as home, and trigger automations.

To prevent that, you can turn on **Improved zone presence detection** in
**Settings > System > Labs**. A vehicle then only enters a zone when the whole
circle fits inside it. This applies to all your persons and device trackers.

## Address

The state of the Address sensor is the road and house number, the postal code and
city, and the country, for example `Dorpsstraat 12, 3512 AB Utrecht, Nederland`.
Parts that Moving Intelligence doesn't send are left out. The order is the same
for every country, so it doesn't always follow local conventions. The country is
shown as Moving Intelligence sends it, which is not necessarily in your language.

Every part is also an attribute of the sensor. A part that is unknown is `null`.

| Attribute | Example |
| --- | --- |
| `road` | `Dorpsstraat` |
| `house_number` | `12` |
| `postal_code` | `3512 AB` |
| `city` | `Utrecht` |
| `country` | `Nederland` |
| `alias` | `Office`, the name of the place. It is not part of the state |

To use one part, for example the city, in an automation or template:

```yaml
{{ state_attr("sensor.volvo_xc40_address", "city") }}
```

The separate City and Country sensors of earlier versions are removed. Use the
`city` and `country` attributes instead.

With a template you can put the parts in another order, for example
`12 Dorpsstraat, Utrecht 3512 AB, Nederland`:

```yaml
{% set address = "sensor.volvo_xc40_address" %}
{{ [
  [state_attr(address, "house_number"), state_attr(address, "road")] | select | join(" "),
  [state_attr(address, "city"), state_attr(address, "postal_code")] | select | join(" "),
  state_attr(address, "country"),
] | select | join(", ") }}
```

## Installation

You need Home Assistant 2026.12 or newer, and the email address and password
you use for the [Moving Intelligence web app](https://app.movingintelligence.com).

1. In HACS, open the menu, choose **Custom repositories**, and add
   `https://github.com/steynovich/home-assistant-moving-intelligence-live` as an
   **Integration**.
2. Download **Moving Intelligence Live** and restart Home Assistant.
3. Go to **Settings > Devices & services > Add integration** and choose
   **Moving Intelligence Live**.
4. Enter your login details:

| Field | Description |
| --- | --- |
| Email | The email address of your Moving Intelligence account |
| Password | The password of your Moving Intelligence account |

Home Assistant stores the password unencrypted, like it does for other
integrations, so it can log in again when the session expires (after about 30
days). If you change your password, Home Assistant asks for the new one.

## Options

Choose **Configure** on the integration, then pick a vehicle. Every vehicle has
its own settings:

| Option | Default | Description |
| --- | --- | --- |
| Show address | On | Adds the address sensor. Turning it off removes it |
| Show license plate | Off | Adds the license plate sensor. Turning it off removes it |
| Read battery voltage periodically | Off | When off, the voltage is only read when you press the button |
| Interval | 60 minutes | Time between readings, from 1 to 1440 minutes (24 hours) |

> [!WARNING]
> A voltage reading may contact the tracker in the vehicle. A short interval can
> drain the battery of a parked vehicle.

The last voltage is not kept after a restart or a change to the options. See
[Data updates](#data-updates) for when it is read.

The battery voltage sensor has the attribute `last_read` ("Last read"): the time
Home Assistant received the voltage it shows. Moving Intelligence does not say when
the voltage was measured, so the tracker may have measured it earlier. The
attribute is not kept in the history, where the time of each state shows
practically the same. An automation that triggers on any change of the sensor also
runs when only `last_read` changes.

## Battery health

Every vehicle has a diagnostic sensor "Battery health" that shows "OK" or
"Problem", also when periodic readings are off. Its attribute `battery_low`
("Battery low") gives the reason.

| Last reading | Battery health | `battery_low` |
| --- | --- | --- |
| None yet | Unknown | `null` |
| 12.0 V or lower | Problem | `true` |
| Above 12.0 V | OK | `false` |

A failed reading, or one without a value, changes nothing. The last result is
kept after a restart, and if a vehicle leaves your account and returns.

After one reading of 12.0 V or lower, the periodic readings of that vehicle
pause, so they don't drain the battery further. The pause stays after a restart,
a reload and a change to the options, also when you turn periodic readings off and
on.

To resume, press **Read battery voltage** when the battery is good again: a
result above 12.0 V resumes the periodic readings at your interval, if they are
turned on. A low result keeps them paused. The action
`homeassistant.update_entity` on the battery voltage sensor reads the voltage
too, and counts the same as the button. Starting the engine does not resume them,
because charging raises the voltage and can make a weak battery look fine.

A low voltage does not always mean a bad battery: a good battery that is empty
gives the same result. The limit is made for 12 V batteries, see
[Known limitations](#known-limitations).

For example, to get a message when there is a problem:

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.volvo_xc40_battery_health
    to: "on"
actions:
  - action: notify.notify
    data:
      message: "Check the battery of the vehicle: its voltage is 12.0 V or lower."
```

## Languages

The integration is available in English, Dutch, German, Danish, Finnish, French,
Italian, Norwegian (Bokmål), Polish, Portuguese, Spanish and Swedish, and follows
the language of Home Assistant. Technical details in error messages are always in
English.

> [!NOTE]
> The Danish, Finnish, French, Italian, Norwegian, Polish, Portuguese, Spanish and
> Swedish translations were made with AI and have not been checked by a fluent
> speaker. Corrections are welcome.

If a translation is wrong or unclear, please open an
[issue](https://github.com/steynovich/home-assistant-moving-intelligence-live/issues).

This README uses the English entity names and IDs. Entities that are added while
the system language of Home Assistant is one of the other languages get entity IDs
in that language, for example `sensor.volvo_xc40_accuspanning` in Dutch or
`sensor.volvo_xc40_batteriespannung` in German instead of
`sensor.volvo_xc40_battery_voltage`.
Existing entity IDs do not change when you change the language.

## Actions, triggers and conditions

The integration does not add its own actions, triggers or conditions. You can
use its entities in automations, as in the examples below.

## Examples

Replace the entity IDs with those of your vehicle. There is another example under
[Battery health](#battery-health).

Get a message when a vehicle leaves home:

```yaml
triggers:
  - trigger: state
    entity_id: device_tracker.volvo_xc40
    from: "home"
actions:
  - action: notify.notify
    data:
      message: "The vehicle left home."
```

Get a message when the engine starts while nobody is home. The state of a zone is
the number of persons in it:

```yaml
triggers:
  - trigger: state
    entity_id: binary_sensor.volvo_xc40_engine
    from: "off"
    to: "on"
conditions:
  - condition: state
    entity_id: zone.home
    state: "0"
actions:
  - action: notify.notify
    data:
      message: "The engine started while nobody is home."
```

Get a message when a vehicle has not reported its position for two days. This needs
the Last position sensor, which you have to
[turn on](#sensors-that-are-off-by-default) first. A parked vehicle may report
rarely, so choose a time that fits yours:

```yaml
triggers:
  - trigger: template
    value_template: >
      {{ now() - states("sensor.volvo_xc40_last_position") | as_datetime(now())
         > timedelta(days=2) }}
actions:
  - action: notify.notify
    data:
      message: "The vehicle has not reported its position for two days."
```

## Privacy

The license plate is stored in Home Assistant only if **Show license plate** is on
for the vehicle; it is off by default. Home Assistant keeps it in its history, and
license plates that are already there stay until Home Assistant clears them. The
chassis number is never stored.

Coordinates and addresses are stored. Home Assistant keeps them in its history, by
default for 10 days. That includes the attributes of the address sensor, such as
the postal code and the name of a place. To prevent that, exclude the device
tracker and the address sensor from the [recorder](https://www.home-assistant.io/integrations/recorder/).
You can also turn off **Show address** in the [options](#options) of a vehicle.
Addresses that are already in the history stay there until Home Assistant clears
them.

Locations and addresses are never part of the log messages of this integration
or its diagnostics.

## Troubleshooting

- **Entities are unavailable.** Live entities become unavailable when the
  connection is lost for more than a minute, and return by themselves. A vehicle
  that has never reported a position stays unavailable.
- **No mileage sensor.** The server does not allow reading the mileage of this
  vehicle with your account. If that changes, the sensor appears within an hour.
- **Battery voltage is unavailable.** The tracker may be offline or not support
  it. With periodic readings on, Home Assistant tries again after the interval you
  chose. Otherwise, or while the readings are [paused](#battery-health), press the
  button to try again.
- **"Temporarily blocked logins".** There were too many failed logins. Wait at
  least 15 minutes.

When you report a problem, please add the diagnostics: open the integration,
choose the menu next to the account, and then **Download diagnostics**. The part
that comes from this integration contains no login details, locations, vehicle
IDs or personal details. Home Assistant adds general information about your
installation, such as its version and your custom integrations.

### Debug logging

1. Go to **Settings > Devices & services > Moving Intelligence Live** and choose
   **Enable debug logging** in the menu.
2. Wait until the problem happens again.
3. Choose **Disable debug logging**. Your browser downloads the log.

The log shows logins, requests, the live connection, and when positions arrive.
Messages of this integration contain no locations, addresses, login details or vehicle IDs;
vehicles are called "vehicle_1" and so on, the same as in the diagnostics. The
file also contains messages of Home Assistant itself and other integrations,
which can include entity names. Read it before you share it publicly.

## Known limitations

- The integration relies on live data. Positions sent while Home Assistant is
  offline, or while the live connection is down, are not added later. Once
  connected again, you get the latest position of each vehicle, but trips in
  between are missing from the history and do not trigger automations.
- If two of your accounts share a vehicle, only one of them can add it to the
  same Home Assistant.
- Periodic readings pause at 12.0 V or lower, for every vehicle. A vehicle with a
  24 V battery is therefore not protected in time.

## Removal

1. Go to **Settings > Devices & services > Moving Intelligence Live**.
2. Choose **Delete** in the menu next to the account.
3. Remove the download in HACS and restart Home Assistant.

## Development

```shell
uv sync
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest -n auto --cov
```

The tests run against a fake server; they never contact Moving Intelligence.
