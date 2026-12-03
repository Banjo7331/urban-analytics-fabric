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

Each run reloads the last two days; points are keyed by location and hour, so re-runs overwrite instead of duplicating.

Setup:

1. InfluxDB Cloud Serverless (free plan): bucket `weather`, API token with write and read on it.
2. GitHub → Settings → Secrets and variables → Actions: `INFLUX_URL` (e.g. `https://us-east-1-1.aws.cloud2.influxdata.com`), `INFLUX_TOKEN`, `INFLUX_BUCKET`.
3. Actions → weather export → Run workflow with `past_days = 30` once to load history.
4. Grafana Cloud: Connections → Data sources → InfluxDB, query language SQL, URL as above, database `weather`, the token.
5. Dashboards → New → Import → `integrations/grafana/nyc_weather_dashboard.json`, pick the data source.

Local run: `python -m urban_analytics.weather_export --dry-run`.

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

## Power Automate

`python -m urban_analytics.dropbox_export --days 1` builds a JSON file with the enriched hourly weather of the last day (newest rows first, with a summary block) and uploads it to Dropbox through the API (`/2/files/upload`). Credentials: `DROPBOX_ACCESS_TOKEN`, or `DROPBOX_APP_KEY`, `DROPBOX_APP_SECRET` and `DROPBOX_REFRESH_TOKEN`. `--save-to <folder>` writes the file locally instead.

Cloud flow:

1. **Dropbox – When a file is created**, folder `/Apps/<app name>/exports`.
2. **Parse JSON**, content `json(base64ToString(triggerBody()?['$content']))`, schema `integrations/power_automate/parse_json_schema.json`.
3. **Select** from `take(body('Parse_JSON')?['rows'], 5)`: time, location, temperature, weather, AQI.
4. **Create HTML table** from the Select output.
5. **Gmail – Send email (V2)** to the admins, subject `NYC weather export @{formatDateTime(body('Parse_JSON')?['generated_at'], 'yyyy-MM-dd HH:mm')} UTC`, body with the summary and the table.
6. **Notifications – Send me a mobile notification** with the file name, row count and max AQI.
