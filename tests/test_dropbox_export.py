import json
from datetime import datetime, timezone

from urban_analytics.dropbox_export import export_document, upload
from urban_analytics.weather_export import LOCATIONS

CREATED = datetime(2026, 12, 7, 9, 30, tzinfo=timezone.utc)


def point(location, stamp, temperature, aqi, raining):
    fields = {"temperature_c": temperature, "us_aqi": aqi, "is_precipitating": raining, "weather_group": "rain"}
    return {"location": location, "time": stamp, "fields": fields}


def test_document_is_sorted_newest_first_with_summary():
    points = [
        point(LOCATIONS[0], 1765094400, 2.0, 40, 1),
        point(LOCATIONS[1], 1765098000, -1.5, 75, 0),
    ]

    document = export_document(points, CREATED)

    assert document["row_count"] == 2
    assert document["period"] == {"from": "2025-12-07T08:00:00Z", "to": "2025-12-07T09:00:00Z"}
    assert document["rows"][0]["location"] == LOCATIONS[1].name
    assert document["rows"][0]["borough"] == "Brooklyn"
    assert document["summary"] == {"min_temperature_c": -1.5, "max_temperature_c": 2.0, "max_us_aqi": 75,
                                   "hours_with_precipitation": 1}
    assert json.dumps(document)


def test_upload_sends_dropbox_api_arguments():
    sent = {}

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"path_display": "/exports/a.json", "size": 3}

    def post(url, headers, data, timeout):
        sent.update(url=url, headers=headers, data=data)
        return Response()

    upload(b"{}\n", "/exports/a.json", "token", post=post)

    assert sent["url"] == "https://content.dropboxapi.com/2/files/upload"
    assert sent["headers"]["Authorization"] == "Bearer token"
    assert json.loads(sent["headers"]["Dropbox-API-Arg"]) == {"path": "/exports/a.json", "mode": "add", "autorename": True}
