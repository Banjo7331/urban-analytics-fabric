# Integrations

| Integration | Code | Runs on |
|---|---|---|
| Grafana | `urban_analytics/weather_export.py`, `integrations/grafana/` | GitHub Actions (hourly) → InfluxDB Cloud → Grafana Cloud |
| Great Expectations | `urban_analytics/quality/` | Telegram bot (`python -m urban_analytics.quality.bot`) |
| Power Automate | `urban_analytics/dropbox_export.py`, `integrations/power_automate/` | script → Dropbox API → Power Automate cloud flow |

## Grafana

An hourly GitHub Actions job (`.github/workflows/weather_export.yml`) reads hourly weather and air quality from Open-Meteo for seven NYC points (one per borough and both airports), enriches every hour and writes it to InfluxDB Cloud Serverless as measurement `nyc_weather`:

| Enrichment | Rule |
|---|---|
| `weather_group` | WMO weather code → clear, cloudy, fog, drizzle, rain, snow, thunderstorm |
| `comfort` | feels-like temperature → freezing, cold, cool, comfortable, warm, hot |
| `aqi_category` | US AQI → good … hazardous (EPA bands) |
| `feels_like_delta_c`, `temperature_f` | feels-like minus air temperature, Fahrenheit |
| `pm25_who_ratio` | PM2.5 / WHO daily guideline (15 µg/m³) |
| `is_precipitating`, `local_hour`, `local_weekday`, `is_weekend` | New York local time, for daily profiles |

Each run reloads the last two days; points are keyed by location and hour, so re-runs overwrite instead of duplicating. GitHub delays or skips scheduled runs under load, and the two-day reload fills those gaps on the next run.

Setup:

1. InfluxDB Cloud Serverless (free plan): bucket `weather`, API token with write and read on it.
2. GitHub → Settings → Secrets and variables → Actions: `INFLUX_URL` (e.g. `https://us-east-1-1.aws.cloud2.influxdata.com`), `INFLUX_TOKEN`, `INFLUX_BUCKET`.
3. Actions → weather export → Run workflow with `past_days = 30` once to load history.
4. Grafana Cloud: Connections → Data sources → InfluxDB, query language SQL, URL as above, database `weather`, the token.
5. Dashboards → New → Import → `integrations/grafana/nyc_weather_dashboard.json`, pick the data source.

Local run: `python -m urban_analytics.weather_export --dry-run`.

![Grafana dashboard](../docs/images/integrations/grafana_dashboard.png)

![Scheduled runs in GitHub Actions](../docs/images/integrations/weather_export_actions.png)

## Great Expectations

Suites in `urban_analytics/quality/suites.py` check the raw sources of the project for one month:

- **Taxi trips** (TLC Parquet): row count, required columns, nulls, known zones and codes, pickups inside the month, dropoff after pickup, fare range, and distributions (mean, median, standard deviation, 5th/50th/95th percentile of fare, most common passenger count).
- **Taxi zones**: 265 unique zones, valid boroughs.
- **Weather** (Open-Meteo): one row per day, no nulls, min ≤ mean ≤ max, plausible ranges.

The Telegram bot runs a checkpoint when asked and replies with a summary per dataset and an HTML report; the full Great Expectations Data Docs are written to `gx/uncommitted/data_docs/local_site/index.html`.

```bash
pip install -e ".[quality]"
export TELEGRAM_BOT_TOKEN=...            # from @BotFather
export TELEGRAM_ALLOWED_CHAT_IDS=...     # shown by /start
python -m urban_analytics.quality.bot
```

In Telegram: `/check` → choose a dataset, or `/check 2024-03` for another month.

The taxi suite fails on real TLC data, and each failure is a known issue that silver already rejects:

| Check | January 2024 | Cause |
|---|---|---|
| Fare between 0 and 1000 USD | 37,455 rows (1.26 %) | refunds and corrections are stored as trips with negative amounts |
| Total amount covers the fare | 35,339 rows (1.19 %) | the same reversals, surcharges are negative too |
| Pickups belong to the month | 18 rows | trips that started before midnight on 31 December |
| passenger_count filled in | 140,162 nulls (4.73 %) | the field is missing for part of the trips |

<img src="../docs/images/integrations/telegram_check_all.png" alt="Telegram bot" width="480">

![Great Expectations Data Docs](../docs/images/integrations/gx_data_docs.png)

## Power Automate

`python -m urban_analytics.dropbox_export --days 1` builds a JSON file with the enriched hourly weather of the last day (newest rows first, with a summary block) and uploads it to Dropbox through the API (`/2/files/upload`). Credentials: `DROPBOX_ACCESS_TOKEN`, or `DROPBOX_APP_KEY`, `DROPBOX_APP_SECRET` and `DROPBOX_REFRESH_TOKEN`. `--save-to <folder>` writes the file locally instead.

Cloud flow `Weather export notification`:

1. **Dropbox – When a file is created**, folder `/Apps/<app name>/exports`.
2. **Parse JSON**, content `json(base64ToString(triggerBody()?['$content']))`, schema `integrations/power_automate/parse_json_schema.json`.
3. **Select** from `take(body('Parse_JSON')?['rows'], 5)`: time, location, temperature, weather, AQI.
4. **Create HTML table** from the Select output.
5. **SMTP – Send Email (V3)** through `smtp.gmail.com:587` with a Google app password, subject `NYC weather export <date> UTC`, HTML body with the summary and the table.
6. **Microsoft Teams – Post message in a chat or channel** (Flow bot), which reaches the admin's phone as a Teams push notification.

Two deviations from the brief, both forced by the platform:

- The Gmail connector on a consumer @gmail.com account may only be combined with Google services and a short list of Microsoft ones; a flow that also uses Dropbox is saved disabled. The email is therefore sent from the same Gmail account over SMTP.
- The Power Automate mobile app was retired on 31 August 2026, so *Send me a mobile notification* no longer delivers anything. Microsoft's suggested replacement, a Teams message from the Flow bot, is used instead.

![Flow run](../docs/images/integrations/power_automate_run.png)

| Email | Teams notification |
|---|---|
| ![Email](../docs/images/integrations/power_automate_email.png) | ![Teams](../docs/images/integrations/power_automate_teams.png) |
