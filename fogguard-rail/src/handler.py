"""API Gateway HTTP API v2 handler for FogGuard Rail."""

import base64
import json
import os
import re
from datetime import UTC, datetime
from decimal import Decimal
from functools import cache
from uuid import uuid4

import boto3

from feed_adapter import normalize_observation
from risk_engine import freshness_status, parse_timestamp, resolve_base_transfer_mins, trip_risk_fields


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@cache
def table(environment_key):
    return boto3.resource("dynamodb").Table(os.environ[environment_key])


def _json_number(value):
    if isinstance(value, Decimal) and value == value.to_integral_value():
        return int(value)
    raise TypeError(f"Unsupported JSON value type: {type(value).__name__}")


def _response(status, data, headers=None):
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store", **(headers or {})},
        "body": json.dumps(data, default=_json_number),
    }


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


def _text(value, field):
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise ApiError(400, f"{field} must be a nonempty string of at most 128 characters")
    return value.strip()


def _identifier(value, field):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise ApiError(400, f"{field} must use 1–128 letters, digits, underscores, or hyphens")
    return value


def _timestamp(value, field):
    if isinstance(value, str):
        try:
            return parse_timestamp(value).isoformat()
        except (ValueError, OverflowError):
            pass
    raise ApiError(400, f"{field} must be an ISO 8601 date-time with a UTC offset")


def _leg(value, name, station_field, timestamp_field):
    if not isinstance(value, dict):
        raise ApiError(400, f"{name} must be an object")
    return {
        "train_no": _text(value.get("train_no"), f"{name}.train_no"),
        station_field: _text(value.get(station_field), f"{name}.{station_field}"),
        "junction": _identifier(value.get("junction"), f"{name}.junction").upper(),
        timestamp_field: _timestamp(value.get(timestamp_field), f"{name}.{timestamp_field}"),
    }


def _trip_view(trip):
    internal_fields = {"monitor_revision", "pending_alert"}
    fields = {key: value for key, value in trip.items() if key not in internal_fields}
    return {**fields, "freshness_status": freshness_status(trip.get("last_feed_timestamp"), datetime.now(UTC))}


def _create_trip(trips, data):
    trip_id = _identifier(data.get("trip_id", uuid4().hex), "trip_id")
    leg1 = _leg(data.get("leg1"), "leg1", "origin", "scheduled_arrival_iso")
    leg2 = _leg(data.get("leg2"), "leg2", "destination", "scheduled_departure_iso")
    if leg1["junction"] != leg2["junction"]:
        raise ApiError(400, "Both legs must use the same junction")

    profile = data.get("transfer_profile", "standard")
    fog_margin = data.get("fog_margin_mins", 0)
    try:
        if "base_transfer_mins" in data and data["base_transfer_mins"] is None:
            raise ValueError("base_transfer_mins must be a nonnegative integer")
        base_transfer = resolve_base_transfer_mins(profile, data.get("base_transfer_mins"))
        if type(fog_margin) is not int or fog_margin < 0:
            raise ValueError("fog_margin_mins must be a nonnegative integer")
        trip = {
            "trip_id": trip_id,
            "leg1": leg1,
            "leg2": leg2,
            "transfer_profile": profile,
            "base_transfer_mins": base_transfer,
            "fog_margin_mins": fog_margin,
        }
        trip.update(trip_risk_fields(trip, data.get("current_delay_mins", 0)))
    except ValueError as error:
        raise ApiError(400, str(error)) from None
    except OverflowError:
        raise ApiError(400, "Minute values are outside the supported date-time range") from None

    if "last_feed_timestamp" in data:
        trip["last_feed_timestamp"] = _timestamp(data["last_feed_timestamp"], "last_feed_timestamp")
    if "mock_feed" in data:
        try:
            trip["mock_feed"] = normalize_observation(data["mock_feed"])
        except (ValueError, OverflowError) as error:
            raise ApiError(400, f"Invalid mock_feed: {error}") from None
    try:
        trips.put_item(Item=trip, ConditionExpression="attribute_not_exists(trip_id)")
    except trips.meta.client.exceptions.ConditionalCheckFailedException:
        raise ApiError(409, "Trip ID already exists") from None
    return _response(201, _trip_view(trip), {"location": f"/trips/{trip_id}"})


def _read_trip(trips, trip_id):
    item = trips.get_item(Key={"trip_id": trip_id}, ConsistentRead=True).get("Item")
    if item is None:
        raise ApiError(404, "Trip not found")
    return item


def _update_delay(trips, trip_id, data):
    timestamp = _timestamp(data.get("last_feed_timestamp"), "last_feed_timestamp")
    feed_time = parse_timestamp(timestamp)
    delay = data.get("current_delay_mins")

    for _ in range(3):
        trip = _read_trip(trips, trip_id)
        try:
            updates = trip_risk_fields(trip, delay)
        except ValueError as error:
            raise ApiError(400, str(error)) from None
        except OverflowError:
            raise ApiError(400, "Delay is outside the supported date-time range") from None

        previous_timestamp = trip.get("last_feed_timestamp")
        if previous_timestamp is not None:
            previous_time = parse_timestamp(previous_timestamp)
            if feed_time == previous_time and delay == trip["current_delay_mins"]:
                return _response(200, _trip_view(trip))
            if feed_time <= previous_time:
                raise ApiError(409, "Feed timestamp must be newer than the last accepted update")

        updates["last_feed_timestamp"] = timestamp
        names = {f"#{field}": field for field in updates}
        values = {f":{field}": value for field, value in updates.items()}
        assignments = ", ".join(f"#{field} = :{field}" for field in updates)
        if "last_feed_timestamp" in trip:
            feed_condition = "#last_feed_timestamp = :previous_timestamp"
            values[":previous_timestamp"] = previous_timestamp
        else:
            feed_condition = "attribute_not_exists(#last_feed_timestamp)"

        try:
            saved = trips.update_item(
                Key={"trip_id": trip_id},
                UpdateExpression=f"SET {assignments}",
                ConditionExpression=f"attribute_exists(trip_id) AND {feed_condition}",
                ExpressionAttributeNames=names,
                ExpressionAttributeValues=values,
                ReturnValues="ALL_NEW",
            )
        except trips.meta.client.exceptions.ConditionalCheckFailedException:
            continue
        return _response(200, _trip_view(saved["Attributes"]))

    raise ApiError(409, "Trip changed during the update. Retry with the same feed observation")


def lambda_handler(event, context):
    route = event.get("routeKey")
    params = event.get("pathParameters") or {}
    try:
        if route == "POST /trips":
            return _create_trip(table("TRIPS_TABLE"), _body(event))
        if route == "GET /trips/{trip_id}":
            trip_id = _identifier(params.get("trip_id"), "trip_id")
            return _response(200, _trip_view(_read_trip(table("TRIPS_TABLE"), trip_id)))
        if route == "PATCH /trips/{trip_id}/delay":
            trip_id = _identifier(params.get("trip_id"), "trip_id")
            return _update_delay(table("TRIPS_TABLE"), trip_id, _body(event))
        if route == "GET /junctions/{junction_code}/alternatives":
            junction = _identifier(params.get("junction_code"), "junction_code").upper()
            key = {"junction_code": junction}
            found = table("CORRIDOR_ALTERNATIVES_TABLE").get_item(Key=key, ConsistentRead=True)
            return _response(200, {**key, "backup_options": found.get("Item", {}).get("backup_options", [])})
        raise ApiError(404, "Route not found")
    except ApiError as error:
        return _response(error.status, {"error": str(error)})
