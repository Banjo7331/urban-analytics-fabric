from datetime import date

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("great_expectations")

from urban_analytics.quality import datasets, runner
from urban_analytics.quality.datasets import Dataset
from urban_analytics.quality.report import html_report, telegram_summary
from urban_analytics.quality.runner import run_checks

ROWS = 1_200_000


def synthetic_trips(month: str, data_dir) -> pd.DataFrame:
    generator = np.random.default_rng(7)
    pickup = pd.Timestamp(f"{month}-01") + pd.to_timedelta(generator.integers(0, 30 * 86400, ROWS), unit="s")
    city_fare = generator.gamma(2.0, 5.0, ROWS) + 4
    fare = np.round(np.where(generator.random(ROWS) < 0.08, 70.0, city_fare), 2)
    frame = pd.DataFrame({
        "VendorID": generator.choice([1, 2], ROWS),
        "tpep_pickup_datetime": pickup,
        "tpep_dropoff_datetime": pickup + pd.to_timedelta(generator.integers(120, 3600, ROWS), unit="s"),
        "passenger_count": generator.choice([1, 1, 1, 2, 3], ROWS).astype(float),
        "trip_distance": np.round(generator.gamma(1.5, 1.3, ROWS), 2),
        "RatecodeID": 1.0,
        "PULocationID": generator.integers(1, 266, ROWS),
        "DOLocationID": generator.integers(1, 266, ROWS),
        "payment_type": generator.choice([1, 2], ROWS),
        "fare_amount": fare,
        "tip_amount": np.round(fare * 0.18, 2),
        "total_amount": np.round(fare * 1.3, 2),
    })
    frame.loc[:99, "fare_amount"] = -5.0
    frame.loc[100:109, "tpep_pickup_datetime"] = pd.Timestamp("2009-01-01")
    return frame


def synthetic_weather(month: str, data_dir) -> pd.DataFrame:
    days = pd.date_range(f"{month}-01", periods=31)
    return pd.DataFrame({
        "weather_date": days,
        "temperature_max_c": 5.0, "temperature_min_c": -2.0, "temperature_mean_c": 1.5,
        "precipitation_mm": 0.0, "wind_speed_max_kmh": 20.0,
    })


@pytest.fixture()
def fake_datasets(monkeypatch):
    monkeypatch.setitem(datasets.DATASETS, "taxi_trips", Dataset("taxi_trips", "Taxi trips", synthetic_trips))
    monkeypatch.setitem(datasets.DATASETS, "weather", Dataset("weather", "Weather", synthetic_weather))


def test_taxi_checks_find_seeded_problems(fake_datasets, tmp_path):
    result = run_checks("taxi_trips", "2024-01", tmp_path / "data", tmp_path)

    failed = {outcome.description for outcome in result.failures}
    assert failed == {"Fare is between 0 and 1000 USD", "Pickups belong to 2024-01"}
    fare = next(outcome for outcome in result.failures if outcome.column == "fare_amount")
    assert fare.unexpected_count == 100
    assert result.docs_url.startswith("file://")
    assert "❌" in telegram_summary(result)


def test_weather_checks_pass_and_rerun_is_stable(fake_datasets, tmp_path):
    first = run_checks("weather", "2024-01", tmp_path / "data", tmp_path)
    second = run_checks("weather", "2024-01", tmp_path / "data", tmp_path)

    assert first.success and second.success
    assert len(first.outcomes) == len(second.outcomes)
    assert "<table>" in html_report([first, second])


def test_month_window_covers_whole_month():
    window = datasets.month_window("2024-02")
    assert (window.start, window.end) == (date(2024, 2, 1), date(2024, 2, 29))
