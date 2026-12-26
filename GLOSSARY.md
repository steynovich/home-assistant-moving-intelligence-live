# Moving Intelligence Live

Brings the live data of vehicles with a Moving Intelligence tracker into Home Assistant.

## Language

**Vehicle**:
Anything with a tracker that is in the account, such as a car, motorcycle, boat or trailer. Moving Intelligence calls this an object.
_Avoid_: Object, car, entity

**Tracker**:
The Moving Intelligence hardware in a vehicle that reports its positions.
_Avoid_: Device, unit

**Device tracker**:
The Home Assistant entity that shows a vehicle's location. Always use the full name.
_Avoid_: Tracker

**Position**:
What a tracker reported about its vehicle at one moment: the location, plus details such as speed, heading and engine state.
_Avoid_: Location update, position event

**Location**:
Where a vehicle is, as coordinates. An address describes a location.
_Avoid_: Position, when only the place is meant

**Trip**:
One journey of a vehicle, from start to end, as recorded by Moving Intelligence. The engine being on doesn't define a trip.
_Avoid_: Route, ride, journey

**Last trip**:
The most recent trip of a vehicle, including one still in progress.

**Live**:
Pushed by Moving Intelligence as soon as a new position arrives there, not fetched at an interval. Live data can still be old, if the tracker hasn't reported for a while.
_Avoid_: Real-time, current

**Live connection**:
The connection from Home Assistant to Moving Intelligence over which positions are pushed. It says nothing about whether a tracker has reception.
_Avoid_: Websocket, stream (outside the code)

**Live entity**:
An entity whose value comes from the latest position, such as the device tracker, speed or engine. Mileage and battery voltage are not live.

**Refresh**:
Getting the account's list of vehicles and their mileage from Moving Intelligence.
_Avoid_: Update, sync, poll

**Reading**:
A request for the battery voltage of one vehicle, which may contact its tracker and use power from the battery.
_Avoid_: Refresh, measurement

**Battery**:
The low-voltage battery that powers a vehicle's electronics, usually 12 V. It is not the drive battery of an electric vehicle.
_Avoid_: Accu, drive battery

**Battery health**:
Whether the last reading of a vehicle showed a problem with its battery. A low voltage is a problem, also when the battery is good but empty.
_Avoid_: Battery state

**License plate**:
The text on the plate of a vehicle that identifies it on the road, as Moving Intelligence has it. Not every vehicle has one. It doesn't identify a vehicle in Home Assistant.
_Avoid_: Registration, number plate

## Translations

These words are only for the translation files. In English, the terms above apply, so "accu" is right in Dutch but still a term to avoid in English.

Address users informally, like Home Assistant does: "je" in Dutch and "du" in German. Use the wording of Home Assistant for common texts. Technical error details, the `{error}` placeholder, stay in English, and so does the fallback name "Vehicle".

| English | Dutch | German |
| --- | --- | --- |
| Vehicle | Voertuig | Fahrzeug |
| Tracker | Tracker | Tracker |
| Position | Positie | Position |
| Trip | Rit | Fahrt |
| Mileage | Kilometerstand | Kilometerstand |
| Heading | Koers | Kurs |
| Engine | Motor | Motor |
| Battery voltage | Accuspanning | Batteriespannung |
| Reading (of the voltage) | Meting | Messung |
| Refresh | Vernieuwen | Aktualisieren |
| License plate | Kenteken | Nummernschild |
| Battery health | Accuconditie | Batteriezustand |
