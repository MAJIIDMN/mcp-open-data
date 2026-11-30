# Data

The server reads live public APIs; nothing is downloaded ahead of time and no dataset is stored in
this repository.

| Source | API | Key | License |
|---|---|---|---|
| World Bank Indicators | `https://api.worldbank.org/v2/` | none | CC BY 4.0 for most series, check `License_Type` per series ([terms](https://datacatalog.worldbank.org/public-licenses)) |
| Eurostat | `https://ec.europa.eu/eurostat/api/dissemination/` | none | Free reuse with acknowledgement, Commission Decision 2011/833/EU ([copyright notice](https://ec.europa.eu/eurostat/help/copyright-notice)) |

`tests/fixtures/` holds small recorded responses (catalogues trimmed to a few hundred entries)
that tests, CI and `make eval` replay offline. Refresh them with `make data`, which calls both
APIs. Every data tool result carries `license` and `attribution` fields to pass on to users.
