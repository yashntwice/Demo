"""Read a train observation from an optional HTTP feed or stored trip data."""

import json
import os
from decimal import Decimal
from http.client import HTTPException
from urllib.error import URLError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

from risk_engine import parse_timestamp


FOG_SEVERITIES = ("LOW", "MODERATE", "DENSE")
MAX_FEED_BYTES = 16_384


def normalize_observation(value):
    """Validate the shared HTTP and mock observation shape."""
    if not isinstance(value, dict):
        raise ValueError("Feed observation must be an object")
    delay = value.get("delay_mins")
    if isinstance(delay, Decimal) and delay.is_finite() and delay == delay.to_integral_value():
        delay = int(delay)
    if type(delay) is not int:
        raise ValueError("delay_mins must be an integer")
    timestamp = value.get("feed_timestamp_iso")
    if not isinstance(timestamp, str):
        raise ValueError("feed_timestamp_iso must be an ISO date-time with a UTC offset")
    severity = value.get("fog_severity")
    if severity not in FOG_SEVERITIES:
        raise ValueError("fog_severity must be LOW, MODERATE, or DENSE")
    return {
        "delay_mins": delay,
        "feed_timestamp_iso": parse_timestamp(timestamp).isoformat(),
        "fog_severity": severity,
    }


def _external_observation(url, trip):
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("EXTERNAL_FEED_URL must be an HTTP(S) URL")
    query = [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
             if key not in ("trip_id", "train_no", "junction")]
    query.extend([
        ("trip_id", trip["trip_id"]),
        ("train_no", trip["leg1"]["train_no"]),
        ("junction", trip["leg1"]["junction"]),
    ])
    request = Request(urlunsplit(parts._replace(query=urlencode(query), fragment="")),
                      headers={"Accept": "application/json"})
    with urlopen(request, timeout=2) as response:
        body = response.read(MAX_FEED_BYTES + 1)
    if len(body) > MAX_FEED_BYTES:
        raise ValueError("Feed response is too large")
    return normalize_observation(json.loads(body))


def get_feed(trip):
    """Return a normalized observation without inventing a new feed timestamp."""
    if url := os.environ.get("EXTERNAL_FEED_URL"):
        try:
            return {**_external_observation(url, trip), "source": "external"}
        except (URLError, OSError, HTTPException, ValueError, OverflowError):
            pass
    if "mock_feed" in trip:
        try:
            return {**normalize_observation(trip["mock_feed"]), "source": "mock"}
        except (ValueError, OverflowError):
            pass
    return {
        "delay_mins": int(trip.get("current_delay_mins", 0)),
        "feed_timestamp_iso": trip.get("last_feed_timestamp") or "",
        "fog_severity": trip.get("fog_severity", "LOW"),
        "source": "current_state",
    }
