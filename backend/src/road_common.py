import base64
import json
import os
import re
from datetime import UTC, datetime
from functools import cache

import boto3


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@cache
def table(environment_key):
    return boto3.resource("dynamodb").Table(os.environ[environment_key])


def _body(event):
    raw = event.get("body") or ""
    try:
        if event.get("isBase64Encoded"):
            raw = base64.b64decode(raw, validate=True)
        data = json.loads(raw)
    except ValueError:
        raise ApiError(400, "Request body must be a valid JSON object") from None
    if not isinstance(data, dict):
        raise ApiError(400, "Request body must be a JSON object")
    return data


def _identifier(value, field):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise ApiError(400, f"{field} must use 1–128 letters, digits, underscores, or hyphens")
    return value


def parse_timestamp(value: str | datetime) -> datetime:
    """Read an offset-aware ISO timestamp or datetime and normalize it to UTC."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("timestamp must include a UTC offset")
    return value.astimezone(UTC)
