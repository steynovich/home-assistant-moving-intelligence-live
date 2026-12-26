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

Address users like Home Assistant does. That is formal in French ("vous") and Portuguese ("você" forms), and informal in every other language, such as "je" in Dutch and "du" in German. Use the wording of Home Assistant for common texts. Technical error details, the `{error}` placeholder, stay in English, and so does the fallback name "Vehicle".

Portuguese is that of Portugal, and Norwegian is Bokmål. The Danish, Finnish, French, Italian, Norwegian, Polish, Portuguese, Spanish and Swedish translations have not been checked by a fluent speaker.

| English | Dutch | German | Danish | Finnish | Norwegian | Swedish | French | Italian | Polish | Portuguese | Spanish |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Vehicle | Voertuig | Fahrzeug | Køretøj | Ajoneuvo | Kjøretøy | Fordon | Véhicule | Veicolo | Pojazd | Veículo | Vehículo |
| Tracker | Tracker | Tracker | Tracker | Paikannin | Sporer | Spårare | Traceur | Localizzatore | Lokalizator | Localizador | Localizador |
| Position | Positie | Position | Position | Sijainti | Posisjon | Position | Position | Posizione | Pozycja | Posição | Posición |
| Trip | Rit | Fahrt | Tur | Matka | Tur | Resa | Trajet | Viaggio | Podróż | Viagem | Viaje |
| Mileage | Kilometerstand | Kilometerstand | Kilometerstand | Matkamittarin lukema | Kilometerstand | Mätarställning | Kilométrage | Chilometraggio | Przebieg | Quilometragem | Kilometraje |
| Heading | Koers | Kurs | Kurs | Kulkusuunta | Kurs | Kurs | Cap | Direzione | Kurs | Rumo | Rumbo |
| Engine | Motor | Motor | Motor | Moottori | Motor | Motor | Moteur | Motore | Silnik | Motor | Motor |
| Battery voltage | Accuspanning | Batteriespannung | Batterispænding | Akun jännite | Batterispenning | Batterispänning | Tension de la batterie | Tensione della batteria | Napięcie akumulatora | Tensão da bateria | Tensión de la batería |
| Reading (of the voltage) | Meting | Messung | Måling | Mittaus | Måling | Mätning | Mesure | Misurazione | Pomiar | Medição | Medición |
| Refresh | Vernieuwen | Aktualisieren | Opdatere | Päivittää | Oppdatere | Uppdatera | Actualiser | Aggiornare | Odświeżać | Atualizar | Actualizar |
| License plate | Kenteken | Nummernschild | Nummerplade | Rekisterinumero | Registreringsnummer | Registreringsnummer | Plaque d'immatriculation | Targa | Numer rejestracyjny | Matrícula | Matrícula |
| Battery health | Accuconditie | Batteriezustand | Batteritilstand | Akun kunto | Batteritilstand | Batterihälsa | État de la batterie | Stato della batteria | Stan akumulatora | Estado da bateria | Estado de la batería |
