import argparse
import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

from urban_analytics.api_sources import Get, fetch_json

FORECAST_API = "https://api.open-meteo.com/v1/forecast"
AIR_QUALITY_API = "https://air-quality-api.open-meteo.com/v1/air-quality"
MEASUREMENT = "nyc_weather"
LOCAL_ZONE = ZoneInfo("America/New_York")
WRITE_BATCH_LINES = 5000
TIMEOUT_SECONDS = 60
MAX_ATTEMPTS = 4
BACKOFF_SECONDS = 15
RETRYABLE_STATUS = (429, 500, 502, 503, 504)
RETENTION_MARGIN = timedelta(hours=2)
WHO_PM25_DAILY_LIMIT = 15.0
INTEGER_FIELDS = {
    "weather_code", "is_day", "humidity_pct", "cloud_cover_pct", "us_aqi",
    "local_hour", "is_weekend", "is_precipitating",
}


@dataclass(frozen=True)
class Location:
    name: str
    borough: str
    latitude: float
    longitude: float


LOCATIONS = (
    Location("midtown", "Manhattan", 40.7549, -73.9840),
    Location("downtown_brooklyn", "Brooklyn", 40.6928, -73.9903),
    Location("astoria", "Queens", 40.7644, -73.9235),
    Location("fordham", "Bronx", 40.8615, -73.8904),
    Location("st_george", "Staten Island", 40.6437, -74.0736),
    Location("jfk_airport", "Queens", 40.6413, -73.7781),
    Location("laguardia_airport", "Queens", 40.7769, -73.8740),
)

WEATHER_FIELDS = {
    "temperature_2m": "temperature_c",
    "apparent_temperature": "apparent_temperature_c",
    "relative_humidity_2m": "humidity_pct",
    "dew_point_2m": "dew_point_c",
    "precipitation": "precipitation_mm",
    "snowfall": "snowfall_cm",
    "cloud_cover": "cloud_cover_pct",
    "pressure_msl": "pressure_hpa",
    "wind_speed_10m": "wind_speed_kmh",
    "wind_gusts_10m": "wind_gusts_kmh",
    "weather_code": "weather_code",
    "is_day": "is_day",
}

AIR_QUALITY_FIELDS = {
    "pm2_5": "pm25_ugm3",
    "pm10": "pm10_ugm3",
    "nitrogen_dioxide": "no2_ugm3",
    "ozone": "o3_ugm3",
    "us_aqi": "us_aqi",
}

WEATHER_GROUPS = (
    ((0,), "clear"),
    ((1, 2, 3), "cloudy"),
    ((45, 48), "fog"),
    ((51, 53, 55, 56, 57), "drizzle"),
    ((61, 63, 65, 66, 67, 80, 81, 82), "rain"),
    ((71, 73, 75, 77, 85, 86), "snow"),
    ((95, 96, 99), "thunderstorm"),
)

AQI_CATEGORIES = (
    (50, "good"),
    (100, "moderate"),
    (150, "unhealthy_for_sensitive"),
    (200, "unhealthy"),
    (300, "very_unhealthy"),
)

COMFORT_BANDS = (
    (0, "freezing"),
    (10, "cold"),
    (18, "cool"),
    (25, "comfortable"),
    (30, "warm"),
)


def weather_group(code: float | None) -> str | None:
    if code is None:
        return None
    for codes, group in WEATHER_GROUPS:
        if int(code) in codes:
            return group
    return "other"


def aqi_category(aqi: float | None) -> str | None:
    if aqi is None:
        return None
    for limit, category in AQI_CATEGORIES:
        if aqi <= limit:
            return category
    return "hazardous"


def comfort(apparent_temperature: float | None) -> str | None:
    if apparent_temperature is None:
        return None
    for limit, band in COMFORT_BANDS:
        if apparent_temperature < limit:
            return band
    return "hot"


def location_params(fields: dict, past_days: int) -> dict:
    return {
        "latitude": ",".join(str(location.latitude) for location in LOCATIONS),
        "longitude": ",".join(str(location.longitude) for location in LOCATIONS),
        "hourly": ",".join(fields),
        "past_days": past_days,
        "forecast_days": 1,
        "timeformat": "unixtime",
        "timezone": "GMT",
    }


def as_list(payload: dict | list) -> list[dict]:
    return payload if isinstance(payload, list) else [payload]


def hourly_by_time(payload: dict, fields: dict) -> dict[int, dict]:
    hourly = payload["hourly"]
    return {
        stamp: {target: hourly[source][index] for source, target in fields.items()}
        for index, stamp in enumerate(hourly["time"])
    }


def enrich(location: Location, stamp: int, weather: dict, air: dict) -> dict:
    local = datetime.fromtimestamp(stamp, tz=timezone.utc).astimezone(LOCAL_ZONE)
    temperature = weather.get("temperature_c")
    apparent = weather.get("apparent_temperature_c")
    pm25 = air.get("pm25_ugm3")
    precipitation = weather.get("precipitation_mm")
    return {
        **weather,
        **air,
        "temperature_f": None if temperature is None else round(temperature * 9 / 5 + 32, 1),
        "feels_like_delta_c": None if None in (temperature, apparent) else round(apparent - temperature, 1),
        "is_precipitating": None if precipitation is None else int(precipitation > 0),
        "pm25_who_ratio": None if pm25 is None else round(pm25 / WHO_PM25_DAILY_LIMIT, 2),
        "weather_group": weather_group(weather.get("weather_code")),
        "aqi_category": aqi_category(air.get("us_aqi")),
        "comfort": comfort(apparent),
        "local_hour": local.hour,
        "local_weekday": local.strftime("%a"),
        "is_weekend": int(local.weekday() >= 5),
    }


def build_points(weather_payload, air_payload, now: datetime, retention: timedelta | None = None) -> list[dict]:
    cutoff = int(now.timestamp())
    oldest = int((now - retention + RETENTION_MARGIN).timestamp()) if retention else 0
    points = []
    for location, weather_part, air_part in zip(LOCATIONS, as_list(weather_payload), as_list(air_payload)):
        weather_hours = hourly_by_time(weather_part, WEATHER_FIELDS)
        air_hours = hourly_by_time(air_part, AIR_QUALITY_FIELDS)
        for stamp, weather in sorted(weather_hours.items()):
            if not oldest <= stamp <= cutoff or weather.get("temperature_c") is None:
                continue
            fields = enrich(location, stamp, weather, air_hours.get(stamp, {}))
            typed_fields = {name: typed(name, value) for name, value in fields.items()}
            points.append({"location": location, "time": stamp, "fields": typed_fields})
    return points


def escape_tag(value: str) -> str:
    return value.replace("\\", "\\\\").replace(",", "\\,").replace("=", "\\=").replace(" ", "\\ ")


def format_field(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return f"{value}i"
    if isinstance(value, float):
        return repr(value)
    escaped = str(value).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def line_protocol(point: dict) -> str:
    location = point["location"]
    tags = f"location={escape_tag(location.name)},borough={escape_tag(location.borough)}"
    fields = ",".join(
        f"{name}={format_field(value)}" for name, value in sorted(point["fields"].items()) if value is not None
    )
    return f"{MEASUREMENT},{tags} {fields} {point['time']}"


def typed(name: str, value):
    if value is None or isinstance(value, (str, bool)):
        return value
    return int(value) if name in INTEGER_FIELDS else float(value)


def write_lines(lines: list[str], url: str, token: str, bucket: str, post=requests.post) -> None:
    for start in range(0, len(lines), WRITE_BATCH_LINES):
        response = post(
            f"{url.rstrip('/')}/api/v2/write",
            params={"bucket": bucket, "precision": "s"},
            headers={"Authorization": f"Token {token}", "Content-Type": "text/plain; charset=utf-8"},
            data="\n".join(lines[start:start + WRITE_BATCH_LINES]).encode("utf-8"),
            timeout=TIMEOUT_SECONDS,
        )
        if not response.ok:
            raise requests.HTTPError(f"InfluxDB write failed ({response.status_code}): {response.text}", response=response)


def fetch_with_retry(get: Get, url: str, params: dict, sleep=time.sleep) -> dict:
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            return fetch_json(get, url, params)
        except (requests.ConnectionError, requests.Timeout) as error:
            failure = error
        except requests.HTTPError as error:
            if error.response is None or error.response.status_code not in RETRYABLE_STATUS:
                raise
            failure = error
        if attempt == MAX_ATTEMPTS:
            raise failure
        delay = BACKOFF_SECONDS * 2 ** (attempt - 1)
        logging.warning("%s failed (%s), retry %s/%s in %s s", url, failure, attempt, MAX_ATTEMPTS - 1, delay)
        sleep(delay)


def collect_points(
    past_days: int,
    get: Get = requests.get,
    now: datetime | None = None,
    sleep=time.sleep,
    retention: timedelta | None = None,
) -> list[dict]:
    weather = fetch_with_retry(get, FORECAST_API, location_params(WEATHER_FIELDS, past_days), sleep)
    air = fetch_with_retry(get, AIR_QUALITY_API, location_params(AIR_QUALITY_FIELDS, past_days), sleep)
    return build_points(weather, air, now or datetime.now(timezone.utc), retention)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Export enriched NYC weather to InfluxDB")
    parser.add_argument("--past-days", type=int, default=2)
    parser.add_argument("--retention-days", type=int, default=30)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    points = collect_points(args.past_days, retention=timedelta(days=args.retention_days))
    lines = [line_protocol(point) for point in points]
    logging.info("prepared %s points for %s locations", len(lines), len(LOCATIONS))
    if args.dry_run:
        print("\n".join(lines[:5]))
        return
    write_lines(lines, os.environ["INFLUX_URL"], os.environ["INFLUX_TOKEN"], os.environ["INFLUX_BUCKET"])
    logging.info("written to bucket %s", os.environ["INFLUX_BUCKET"])


if __name__ == "__main__":
    main()
