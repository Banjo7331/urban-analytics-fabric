import calendar
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable

import pandas as pd
import requests

from urban_analytics.api_sources import fetch_weather
from urban_analytics.platform import Window

TLC_TRIPS_URL = "https://d37ci6vzurychx.cloudfront.net/trip-data/yellow_tripdata_{month}.parquet"
TLC_ZONES_URL = "https://d37ci6vzurychx.cloudfront.net/misc/taxi_zone_lookup.csv"
DOWNLOAD_CHUNK_BYTES = 1 << 20
TIMEOUT_SECONDS = 120


@dataclass(frozen=True)
class Dataset:
    name: str
    title: str
    load: Callable[[str, Path], pd.DataFrame]


def month_window(month: str) -> Window:
    year, number = (int(part) for part in month.split("-"))
    return Window(date(year, number, 1), date(year, number, calendar.monthrange(year, number)[1]))


def download(url: str, target: Path) -> Path:
    if target.exists():
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(target.suffix + ".part")
    with requests.get(url, stream=True, timeout=TIMEOUT_SECONDS) as response:
        response.raise_for_status()
        with partial.open("wb") as file:
            for chunk in response.iter_content(DOWNLOAD_CHUNK_BYTES):
                file.write(chunk)
    partial.rename(target)
    return target


def load_taxi_trips(month: str, data_dir: Path) -> pd.DataFrame:
    path = download(TLC_TRIPS_URL.format(month=month), data_dir / f"yellow_tripdata_{month}.parquet")
    return pd.read_parquet(path)


def load_taxi_zones(month: str, data_dir: Path) -> pd.DataFrame:
    return pd.read_csv(download(TLC_ZONES_URL, data_dir / "taxi_zone_lookup.csv"), keep_default_na=False, na_values=[""])


def load_weather(month: str, data_dir: Path) -> pd.DataFrame:
    frame = pd.DataFrame(fetch_weather(month_window(month)))
    frame["weather_date"] = pd.to_datetime(frame["weather_date"])
    return frame


DATASETS = {
    dataset.name: dataset
    for dataset in (
        Dataset("taxi_trips", "NYC yellow taxi trips", load_taxi_trips),
        Dataset("taxi_zones", "Taxi zone lookup", load_taxi_zones),
        Dataset("weather", "Daily weather (Open-Meteo)", load_weather),
    )
}
