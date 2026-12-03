import argparse
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import requests

from urban_analytics.weather_export import LOCATIONS, collect_points

DROPBOX_TOKEN_URL = "https://api.dropboxapi.com/oauth2/token"
DROPBOX_UPLOAD_URL = "https://content.dropboxapi.com/2/files/upload"
TIMEOUT_SECONDS = 60
EXPORTED_FIELDS = (
    "temperature_c", "apparent_temperature_c", "humidity_pct", "precipitation_mm", "wind_speed_kmh",
    "weather_group", "comfort", "pm25_ugm3", "no2_ugm3", "us_aqi", "aqi_category",
)


def iso_utc(stamp: int) -> str:
    return datetime.fromtimestamp(stamp, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def export_document(points: list[dict], created: datetime) -> dict:
    rows = [
        {
            "time": iso_utc(point["time"]),
            "location": point["location"].name,
            "borough": point["location"].borough,
            **{name: point["fields"].get(name) for name in EXPORTED_FIELDS},
        }
        for point in sorted(points, key=lambda item: (item["time"], item["location"].name), reverse=True)
    ]
    temperatures = [row["temperature_c"] for row in rows if row["temperature_c"] is not None]
    aqi = [row["us_aqi"] for row in rows if row["us_aqi"] is not None]
    return {
        "dataset": "nyc_weather_air_quality",
        "generated_at": created.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "period": {"from": rows[-1]["time"], "to": rows[0]["time"]} if rows else None,
        "locations": len(LOCATIONS),
        "row_count": len(rows),
        "summary": {
            "min_temperature_c": min(temperatures, default=None),
            "max_temperature_c": max(temperatures, default=None),
            "max_us_aqi": max(aqi, default=None),
            "hours_with_precipitation": sum(1 for point in points if point["fields"].get("is_precipitating")),
        },
        "rows": rows,
    }


def access_token(post=requests.post) -> str:
    if "DROPBOX_REFRESH_TOKEN" not in os.environ:
        return os.environ["DROPBOX_ACCESS_TOKEN"]
    response = post(
        DROPBOX_TOKEN_URL,
        data={"grant_type": "refresh_token", "refresh_token": os.environ["DROPBOX_REFRESH_TOKEN"]},
        auth=(os.environ["DROPBOX_APP_KEY"], os.environ["DROPBOX_APP_SECRET"]),
        timeout=TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return response.json()["access_token"]


def upload(content: bytes, dropbox_path: str, token: str, post=requests.post) -> dict:
    response = post(
        DROPBOX_UPLOAD_URL,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/octet-stream",
            "Dropbox-API-Arg": json.dumps({"path": dropbox_path, "mode": "add", "autorename": True}),
        },
        data=content,
        timeout=TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return response.json()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Export enriched NYC weather as JSON and upload it to Dropbox")
    parser.add_argument("--days", type=int, default=1)
    parser.add_argument("--folder", default="/exports")
    parser.add_argument("--save-to", type=Path, help="write the JSON locally instead of uploading")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    created = datetime.now(timezone.utc)
    document = export_document(collect_points(args.days, now=created), created)
    content = json.dumps(document, indent=2).encode("utf-8")
    file_name = f"nyc_weather_{created:%Y-%m-%d_%H%M}.json"
    if args.save_to:
        args.save_to.mkdir(parents=True, exist_ok=True)
        (args.save_to / file_name).write_bytes(content)
        logging.info("saved %s with %s rows", args.save_to / file_name, document["row_count"])
        return
    metadata = upload(content, f"{args.folder.rstrip('/')}/{file_name}", access_token())
    logging.info("uploaded %s (%s bytes, %s rows)", metadata["path_display"], metadata["size"], document["row_count"])


if __name__ == "__main__":
    main()
