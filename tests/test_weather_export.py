from datetime import datetime, timedelta, timezone

import pytest
import requests

from urban_analytics import weather_export
from urban_analytics.weather_export import (
    AIR_QUALITY_FIELDS,
    LOCATIONS,
    WEATHER_FIELDS,
    aqi_category,
    build_points,
    comfort,
    fetch_with_retry,
    line_protocol,
    weather_group,
    write_lines,
)

FIRST_HOUR = 1764849600
SECOND_HOUR = FIRST_HOUR + 3600
NOW = datetime.fromtimestamp(FIRST_HOUR + 1800, tz=timezone.utc)


def hourly(fields: dict, values: dict) -> dict:
    return {"hourly": {"time": [FIRST_HOUR, SECOND_HOUR], **{source: values[source] for source in fields}}}


def weather_payload():
    values = {source: [1, 1] for source in WEATHER_FIELDS}
    values.update({"temperature_2m": [4, 4.5], "apparent_temperature": [-1.2, 0.0], "weather_code": [63, 0],
                   "precipitation": [0.8, 0.0]})
    return [hourly(WEATHER_FIELDS, values) for _ in LOCATIONS]


def air_payload():
    values = {source: [10.0, 10.0] for source in AIR_QUALITY_FIELDS}
    values.update({"pm2_5": [30.0, 3.0], "us_aqi": [87, 12]})
    return [hourly(AIR_QUALITY_FIELDS, values) for _ in LOCATIONS]


def test_categories():
    assert weather_group(63) == "rain"
    assert weather_group(2) == "cloudy"
    assert weather_group(None) is None
    assert aqi_category(50) == "good"
    assert aqi_category(87) == "moderate"
    assert aqi_category(420) == "hazardous"
    assert comfort(-1.2) == "freezing"
    assert comfort(22) == "comfortable"
    assert comfort(35) == "hot"


def test_points_skip_future_hours_and_enrich():
    points = build_points(weather_payload(), air_payload(), NOW)

    assert len(points) == len(LOCATIONS)
    fields = points[0]["fields"]
    assert fields["temperature_c"] == 4.0
    assert isinstance(fields["temperature_c"], float)
    assert fields["humidity_pct"] == 1
    assert fields["weather_group"] == "rain"
    assert fields["is_precipitating"] == 1
    assert fields["aqi_category"] == "moderate"
    assert fields["pm25_who_ratio"] == 2.0
    assert fields["feels_like_delta_c"] == -5.2
    assert fields["local_hour"] == 7
    assert fields["local_weekday"] == "Thu"


def test_line_protocol_escapes_tags_and_types_fields():
    points = build_points(weather_payload(), air_payload(), NOW)
    staten_island = next(point for point in points if point["location"].borough == "Staten Island")

    line = line_protocol(staten_island)

    assert line.startswith("nyc_weather,location=st_george,borough=Staten\\ Island ")
    assert "temperature_c=4.0," in line
    assert "us_aqi=87i" in line
    assert 'weather_group="rain"' in line
    assert line.endswith(f" {FIRST_HOUR}")


def test_write_lines_batches_requests(monkeypatch):
    monkeypatch.setattr(weather_export, "WRITE_BATCH_LINES", 2)
    calls = []

    class Response:
        ok = True

    def post(url, params, headers, data, timeout):
        calls.append((url, params, headers["Authorization"], data.decode().count("\n") + 1))
        return Response()

    write_lines(["a 1", "b 2", "c 3"], "https://influx.example/", "secret", "weather", post=post)

    assert [call[3] for call in calls] == [2, 1]
    assert calls[0][0] == "https://influx.example/api/v2/write"
    assert calls[0][1] == {"bucket": "weather", "precision": "s"}
    assert calls[0][2] == "Token secret"


class JsonResponse:
    def __init__(self, status, payload=None):
        self.status_code = status
        self.payload = payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)

    def json(self):
        return self.payload


def test_fetch_retries_timeouts_and_server_errors():
    answers = [requests.Timeout("handshake timed out"), JsonResponse(503), JsonResponse(200, {"ok": True})]
    delays = []

    def get(url, params, headers, timeout):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    assert fetch_with_retry(get, "https://api.example", {}, sleep=delays.append) == {"ok": True}
    assert delays == [15, 30]


def test_fetch_does_not_retry_client_errors():
    def get(url, params, headers, timeout):
        return JsonResponse(400)

    with pytest.raises(requests.HTTPError):
        fetch_with_retry(get, "https://api.example", {}, sleep=lambda seconds: None)


def test_points_older_than_retention_are_skipped():
    later = datetime.fromtimestamp(SECOND_HOUR + 1800, tz=timezone.utc)

    points = build_points(weather_payload(), air_payload(), later, retention=timedelta(hours=3))

    assert {point["time"] for point in points} == {SECOND_HOUR}


def test_write_error_contains_influx_message():
    class Rejected:
        ok = False
        status_code = 400
        text = '{"code":"invalid","message":"partial write: points beyond retention policy dropped=1"}'

    with pytest.raises(requests.HTTPError, match="beyond retention"):
        write_lines(["a 1"], "https://influx.example", "secret", "weather", post=lambda *args, **kwargs: Rejected())
