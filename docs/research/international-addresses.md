# Is #3 ready for addresses outside the Netherlands?

Researched 2026-12-26 from public sources and this repo. The Moving Intelligence API was not called and no real vehicle data was looked at.

## Conclusion

**Ready with small changes.** Keep the one fixed format. A per-country formatter is not worth it: the state is for reading, not for posting a letter, and the parts are attributes, so anyone who wants another order can build it with a template.

What the fixed format gets wrong:

| Countries | Local convention | Effect |
| --- | --- | --- |
| NL, BE, DE, PL, DK, CH, AT | street number, postcode city | Order is right |
| FR, GB, IE, LU | number before the street | `Rue des Fleurs 25` instead of `25 Rue des Fleurs` |
| GB, IE | postcode after the town, on its own line | `EC1Y 8SY London` instead of `London EC1Y 8SY` |
| ES, IT | province is part of the address | Left out; no region is among the fields #3 lists |

All of these stay readable. The bigger risks are about data, not layout:

1. It is not established how the server writes a country (which language, name or code), so an automation cannot yet rely on the `country` value.
2. Neither the repo nor the public web app shows that positions carry `postalCode`. #3 says they do.
3. `alias` replaces the whole address in the Moving Intelligence web app; #3 keeps it out of the state. That is a reasonable choice, but it should be a knowing one.

## 1. What the server sends

### Repo

- The fake server sends only `road`, `city` and `country`, with made-up values (`tests/fake_server.py:54-58`). `houseNumber` and `alias` appear only in parser tests (`tests/test_api.py:195-203`). `postalCode` appears nowhere in code or tests.
- Coded values are known for `road` and `city` (`tests/test_api.py:208`). The parser drops the letter, drops `null` and empty parts, joins road parts with `/`, and takes the first part of city and country (`custom_components/moving_intelligence_live/api/models.py:89-113`, `158-162`).
- There is no foreign example: the only real country name in the tests is `Nederland` (`tests/test_api.py:202`).
- The login asks for `languageCode: "en"` (`api/client.py:82`). Whether this changes address text is unknown.

### Public web app

The script served to any visitor, [main-VQP6L5GC.js](https://app.movingintelligence.com/main-VQP6L5GC.js) (file name changes per release; see `getLongLocationWithSplitChar`), formats a location like this:

- A non-empty `alias` is shown **instead of** the address. Live positions and the map use this.
- Otherwise: road, city, country. `houseNumber` and `postalCode` of a location are not read.
- The country is left out when it equals the text `Nederland`. So the server sends the Dutch name for the Netherlands, at least in some sessions.
- Road codes: `j` junction, `e` exit, `r` road; `m` in a city means municipality. Some resellers get those words added.
- A position with a radius above 0 (approximate, such as a beacon) is shown as a region: city and country only.

### Cannot be determined

- Country as name or code for other countries, and in which language. The `Nederland` check suggests a Dutch or local name, not an ISO code, but that is a guess.
- Whether a region or state is ever sent.
- Whether foreign roads are coded the same way, and whether other letters exist.
- Which parts are usually missing abroad.
- Whether `postalCode` and `houseNumber` are sent with live positions, and their type and spacing.

Two checks by someone with an account would settle most of this. The integration's diagnostics list the field names and types of the latest position without values (`api/models.py:116`), which shows whether `postalCode` is there. The history of the current Country sensor, for a vehicle that has been abroad, shows how countries are written.

## 2. Address conventions

Sources: [UPU](https://www.upu.int) country sheets at `https://www.upu.int/UPU/media/upu/PostalEntitiesFiles/addressingUnit/<code>En.pdf`, and Google's libaddressinput data at `https://chromium-i18n.appspot.com/ssl-address/data/<CC>`. Some sheets date from 2011 or 2012.

| Country | Example from the source | Postcode | Region needed | Sheet |
| --- | --- | --- | --- | --- |
| NL | `Drieslag 5-1`, `6832 AM ARNHEM` | before city | no | [nld](https://www.upu.int/UPU/media/upu/PostalEntitiesFiles/addressingUnit/nldEn.pdf) |
| BE | `Rue du Vivier 7`, `1000 Bruxelles` | before | no, not allowed after town | [bel](https://www.upu.int/UPU/media/upu/PostalEntitiesFiles/addressingUnit/belEn.pdf) |
| DE | `Wacholderweg 52a`, `26133 OLDENBURG` | before | no | [deu](https://www.upu.int/UPU/media/upu/PostalEntitiesFiles/addressingUnit/deuEn.pdf) |
| FR | `25 RUE DES FLEURS`, `33500 LIBOURNE` | before | no | [fra](https://www.upu.int/UPU/media/upu/PostalEntitiesFiles/addressingUnit/fraEn.pdf) |
| LU | `71, route de Berlin`, `L-1234 DUDELANGE` | before, with `L-` | no | [lux](https://www.upu.int/UPU/media/upu/PostalEntitiesFiles/addressingUnit/luxEn.pdf) |
| GB | `49 Featherstone Street`, `LONDON`, `EC1Y 8SY` | own line after town | no (county not required) | [gbr](https://www.upu.int/UPU/media/upu/PostalEntitiesFiles/addressingUnit/gbrEn.pdf) |
| IE | `56 BROOMFIELD`, `MACROOM`, `CO. CORK`, `T37 F8HK` | own line, last | county, unless same as town | [irl](https://www.upu.int/UPU/media/upu/PostalEntitiesFiles/addressingUnit/irlEn.pdf) |
| ES | `Plaza de las Descalzas 27`, `45012 TOLEDO`, `TOLEDO` | before | province | [esp](https://www.upu.int/UPU/media/upu/PostalEntitiesFiles/addressingUnit/espEn.pdf) |
| IT | `VIALE EUROPA 22`, `00122 ROMA RM` | before | province code | [ita](https://www.upu.int/UPU/media/upu/PostalEntitiesFiles/addressingUnit/itaEn.pdf) |
| PL | `Ul. Asfaltowa 2`, `05-470 Rudzienko` | before | no | [pol](https://www.upu.int/UPU/media/upu/PostalEntitiesFiles/addressingUnit/polEn.pdf) |
| DK | `Kastanievej 15`, `8660 SKANDERBORG` | before | no | [dnk](https://www.upu.int/UPU/media/upu/PostalEntitiesFiles/addressingUnit/dnkEn.pdf) |
| CH | `Rue du Marché 8`, `1556 CERNIAZ VD` | before | canton only if the town name is not unique | [che](https://www.upu.int/UPU/media/upu/PostalEntitiesFiles/addressingUnit/cheEn.pdf) |
| AT | `Rennbahnweg 25/2/15`, `1220 WIEN` | before | no | [aut](https://www.upu.int/UPU/media/upu/PostalEntitiesFiles/addressingUnit/autEn.pdf) |

## 3. Comparable sources in Home Assistant

- **Companion app, iOS** ([GeocoderSensor.swift](https://github.com/home-assistant/iOS/blob/main/Sources/Shared/API/Webhook/Sensors/GeocoderSensor.swift)): the state is Apple's `CNPostalAddressFormatter` mailing address, so Apple handles the layout. Attributes include Country, ISO Country Code, Administrative Area, Postal Code, Locality, Thoroughfare and Sub Thoroughfare; a missing one is `N/A`. An optional setting, off by default, shows the zone name instead of the address.
- **Companion app, Android** ([GeocodeSensorManager.kt](https://github.com/home-assistant/android/blob/main/app/src/main/kotlin/io/homeassistant/companion/android/sensors/GeocodeSensorManager.kt)): the state is the first address line from Android's geocoder, or unknown. Attributes are snake_case, including `country`, `iso_country_code`, `administrative_area` and `postal_code`.
- **Docs**: [Geocoded location sensor](https://companion.home-assistant.io/docs/core/sensors#geocoded-location-sensor).
- **Traccar Server** (core): the Address sensor shows the server's address text unchanged, and the geofence name is a separate sensor ([sensor.py](https://github.com/home-assistant/core/blob/dev/homeassistant/components/traccar_server/sensor.py)). This was the only core integration checked.

None of these formats per country in Home Assistant itself. The apps also give an ISO country code, which #3 cannot, unless the server sends one.

## 4. Moving Intelligence documentation

No public API documentation was found, and no public page describes the address fields, their language or `alias`.

- Trip registration is advertised with departure and visit address, postcode and house numbers ([factsheet](https://documents.movingintelligence.com/factsheets/factsheet_rittenregistratie.pdf)), at the same price in all of Europe. This is about trip records, not live positions.
- The group lists sites for the Netherlands, Germany and the United Kingdom ([terms page](https://movingintelligence.ai/terms/)).
- Users can name places: a **POI** with a name and a radius ([support](https://movingintelligence.nl/support)). It is likely, but not established, that `alias` is that name.
- The [MiApp manual](https://documents.movingintelligence.com/gebruikershandleiding/gh_miapp.pdf) (2021) does not describe address fields.
- The [help centre](https://movingintelligence.my.site.com/support/s/?language=nl_NL) could not be read: it only returned a loading error without a browser.

If "internal locations" meant these named places: `alias` is planned as an attribute only. A dashboard will then show the street where the web app shows the name. Home Assistant zones already give named places on the device tracker.

## 5. Gaps and proposed criteria

Gaps in #3:

- No statement that the format is one format for all countries, so an implementer or reviewer may wonder.
- "Cleaned text" does not say what city and country do with several parts.
- Unclear whether `house_number` is filled when there is no road.
- Tests have no foreign or `postalCode` example, and `postalCode` and `alias` are not among the private test values.

Proposed changes:

- Change the first criterion to: "The state is road and house number, postal code and city, and country, **in that order for every country**, for example `Dorpsstraat 12, 3512 AB Utrecht, Nederland`."
- Change the attributes criterion to: "Attributes contain the text as Moving Intelligence sends it, without codes: `road` joins its parts as now, `city` and `country` are the first part, as the City and Country sensors are now. Postal code and country are not translated or reformatted. A missing part is `null`. `house_number` is filled even without a road."
- Add: "The README says that the address order does not follow local conventions, and that the country is the name or code as sent, with a template example that changes the order."
- Add to the tests criterion: "including a postal code with a space, a foreign country, and `postalCode` and `alias` among the values that must not leak."
- Before or during the work: check the diagnostics for `postalCode`. If positions never carry it, say so in #3.

Not proposed: a per-country formatter, a region attribute, or ISO country codes. Each needs data that is not known to be sent. Approximate positions (radius above 0) are a separate question, not specific to other countries.
