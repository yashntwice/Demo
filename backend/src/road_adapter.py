"""Open-Meteo model forecasts and OSRM road geometry through standard HTTP."""

import json
import os
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode
from urllib.request import urlopen

from road_common import parse_timestamp
from road_engine import visibility_risk


def read_json(url):
    with urlopen(url, timeout=3) as response:
        raw = response.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("Provider response exceeds size limit")
    return json.loads(raw)


def weather_series(location):
    fields = ["visibility", "temperature_2m", "relative_humidity_2m", "dew_point_2m", "wind_speed_10m", "weather_code"]
    query = urlencode({"latitude": location["latitude"], "longitude": location["longitude"],
                       "hourly": ",".join(fields), "forecast_days": 3, "timezone": "UTC", "wind_speed_unit": "ms"})
    payload = read_json(os.environ.get("WEATHER_API_URL", "https://api.open-meteo.com/v1/forecast") + "?" + query)
    hourly = payload["hourly"]
    rows = []
    for index, stamp in enumerate(hourly["time"]):
        row = {field: hourly.get(field, [None] * len(hourly["time"]))[index] for field in fields}
        row.update(timestamp_iso=parse_timestamp(stamp + "+00:00").isoformat(), source="open-meteo",
                   data_kind="MODEL_FORECAST", fetched_at=datetime.now(UTC).isoformat())
        rows.append(row)
    return rows


def weather_at(rows, when):
    target = parse_timestamp(when)
    eligible = [row for row in rows if parse_timestamp(row["timestamp_iso"]) <= target < parse_timestamp(row["timestamp_iso"]) + timedelta(hours=1)]
    if not eligible:
        return {"risk_state": "INSUFFICIENT_DATA", "reason": "FORECAST_UNAVAILABLE", "timestamp_iso": target.isoformat()}
    row = eligible[-1]
    return {**row, "risk_state": visibility_risk(row.get("visibility"))}


def road_routes(origin, destination):
    coords = f"{origin['longitude']},{origin['latitude']};{destination['longitude']},{destination['latitude']}"
    base = os.environ.get("ROUTING_API_URL", "https://router.project-osrm.org").rstrip("/")
    payload = read_json(f"{base}/route/v1/driving/{coords}?alternatives=true&overview=full&geometries=geojson")
    if payload.get("code") != "Ok" or not payload.get("routes"):
        raise ValueError("Routing provider could not find a road route")
    return payload["routes"][:3]
