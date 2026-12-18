"""Poll active trips and deliver notifications from a DynamoDB outbox."""

import json
import logging
import os
from collections import Counter
from datetime import UTC, datetime, timedelta
from functools import cache
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from alert_engine import format_alert, is_minor_jitter, should_send_alert
from feed_adapter import get_feed
from risk_engine import freshness_status, parse_timestamp, trip_risk_fields


LOGGER = logging.getLogger(__name__)
LOGGER.setLevel(logging.INFO)
CURSOR_KEY = {"trip_id": "#monitor-cursor"}  # Outside the public trip ID alphabet.
SDK_CONFIG = Config(connect_timeout=1, read_timeout=2, retries={"total_max_attempts": 1})
POLL_RESERVE_MS = 17_000


@cache
def _services():
    trips = boto3.resource("dynamodb", config=SDK_CONFIG).Table(os.environ["TRIPS_TABLE"])
    return trips, boto3.client("sns", config=SDK_CONFIG), os.environ["FOG_ALERTS_TOPIC_ARN"]


def _observation_updates(trip, observation, now):
    previous_delay = int(trip["current_delay_mins"])
    previous_timestamp = trip.get("last_feed_timestamp")
    timestamp = observation["feed_timestamp_iso"] or None
    freshness = freshness_status(timestamp, now)
    updates = {"data_freshness": freshness, "feed_source": observation["source"], "delay_trend": "STABLE"}
    if freshness == "STALE":
        return updates, False, "STALE_FEED_HELD"

    incoming = parse_timestamp(timestamp)
    previous = parse_timestamp(previous_timestamp) if previous_timestamp else None
    delay = observation["delay_mins"]
    jitter = is_minor_jitter(previous_delay, delay)
    if previous is not None and incoming <= previous:
        if incoming == previous and jitter:
            return updates, False, "JITTER_SUPPRESSED"
        updates["data_freshness"] = freshness_status(previous, now)
        return updates, False, "OUT_OF_ORDER_FEED_HELD"

    updates["last_feed_timestamp"] = incoming.isoformat()
    updates["fog_severity"] = observation["fog_severity"]
    if jitter:
        return updates, False, "JITTER_SUPPRESSED"

    updates.update(trip_risk_fields(trip, delay))
    updates["delay_trend"] = "INCREASING" if delay > previous_delay else "DECREASING"
    send, reason = should_send_alert(trip["risk_state"], updates["risk_state"], previous_delay, delay, incoming, now)
    return updates, send, reason


def _record_suppression(trip, updates, reason, observation_timestamp, observed_delay, now):
    history = trip.get("alert_history", [])
    decision = {
        "event_type": "SUPPRESSED",
        "reason": reason,
        "feed_timestamp_iso": observation_timestamp or None,
        "observed_delay_mins": observed_delay,
    }
    if any(all(entry.get(key) == value for key, value in decision.items()) for entry in history):
        return
    updates["alert_history"] = [*history[-9:], {
        **decision,
        "timestamp": now.isoformat(),
        "delay_mins": trip["current_delay_mins"],
        "effective_buffer_mins": trip["effective_buffer_mins"],
        "risk_state": trip["risk_state"],
        "data_freshness": updates["data_freshness"],
    }]


def _write_trip(trips, snapshot, fields, *, observation=False, remove_pending=False):
    """Compare monitor revisions and guard observations against the Phase 1 PATCH route."""
    updates = {**fields, "monitor_revision": snapshot.get("monitor_revision", 0) + 1}
    names = {f"#{name}": name for name in updates}
    values = {f":{name}": value for name, value in updates.items()}
    assignments = ", ".join(f"#{name} = :{name}" for name in updates)
    conditions = ["attribute_exists(trip_id)"]
    compare_fields = ["monitor_revision"]
    if observation:
        names["#status"] = "status"
        values[":completed"] = "COMPLETED"
        conditions.append("(attribute_not_exists(#status) OR #status <> :completed)")
        compare_fields.append("last_feed_timestamp")
    for field in compare_fields:
        names[f"#{field}"] = field
        if field in snapshot:
            values[f":previous_{field}"] = snapshot[field]
            conditions.append(f"#{field} = :previous_{field}")
        else:
            conditions.append(f"attribute_not_exists(#{field})")

    expression = f"SET {assignments}"
    if remove_pending:
        names["#pending_alert"] = "pending_alert"
        expression += " REMOVE #pending_alert"
    try:
        result = trips.update_item(
            Key={"trip_id": snapshot["trip_id"]},
            UpdateExpression=expression,
            ConditionExpression=" AND ".join(conditions),
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=values,
            ReturnValues="ALL_NEW",
        )
    except trips.meta.client.exceptions.ConditionalCheckFailedException:
        return None
    return result["Attributes"]


def _deliver_pending(trips, sns, topic, trip):
    pending = trip["pending_alert"]
    now = datetime.now(UTC)
    if pending.get("lease_until") and parse_timestamp(pending["lease_until"]) > now:
        return "ALERT_IN_PROGRESS"
    if freshness_status(pending["feed_timestamp_iso"], now) == "STALE":
        updates = {"monitor_reason": "STALE_FEED_HELD", "data_freshness": "STALE"}
        _record_suppression(trip, updates, "STALE_FEED_HELD", pending["feed_timestamp_iso"], pending["delay_mins"], now)
        updates["data_freshness"] = freshness_status(trip.get("last_feed_timestamp"), now)
        saved = _write_trip(trips, trip, updates, observation=True, remove_pending=True)
        return "STALE_FEED_HELD" if saved is not None else "CONCURRENT_UPDATE"

    # The lease outlives a Lambda invocation, so only one invocation can publish at a time.
    claimed = _write_trip(trips, trip, {"pending_alert": {**pending, "lease_until": (now + timedelta(seconds=45)).isoformat()}})
    if claimed is None:
        return "CONCURRENT_UPDATE"

    subject, message = format_alert(claimed, pending)
    response = sns.publish(TopicArn=topic, Subject=subject, Message=message)
    published_at = datetime.now(UTC).isoformat()
    event = {key: value for key, value in pending.items() if key != "lease_until"}
    event.update(event_type="PUBLISHED", timestamp=published_at, sns_message_id=response["MessageId"])
    saved = _write_trip(trips, claimed, {
        "last_alert_state": event["risk_state"],
        "last_alert_timestamp": published_at,
        "alert_history": [*claimed.get("alert_history", [])[-9:], event],
    }, remove_pending=True)
    if saved is None:
        raise RuntimeError("SNS accepted an alert but its delivery record could not be finalized")
    return "ALERT_PUBLISHED"


def _poll_trip(trips, sns, topic, trip):
    if trip.get("pending_alert"):
        return _deliver_pending(trips, sns, topic, trip)

    observation = get_feed(trip)
    now = datetime.now(UTC)
    updates, send, reason = _observation_updates(trip, observation, now)
    updates["monitor_reason"] = reason
    if send:
        updates["pending_alert"] = {
            "alert_id": uuid4().hex,
            "delay_mins": updates["current_delay_mins"],
            "effective_buffer_mins": updates["effective_buffer_mins"],
            "risk_state": updates["risk_state"],
            "data_freshness": updates["data_freshness"],
            "feed_timestamp_iso": updates["last_feed_timestamp"],
            "reason": reason,
        }
    elif reason in {"JITTER_SUPPRESSED", "STALE_FEED_HELD", "OUT_OF_ORDER_FEED_HELD"}:
        _record_suppression(trip, updates, reason, observation["feed_timestamp_iso"], observation["delay_mins"], now)
    if all(trip.get(key) == value for key, value in updates.items()):
        return reason
    saved = _write_trip(trips, trip, updates, observation=True)
    if saved is None:
        return "CONCURRENT_UPDATE"
    if send:
        return _deliver_pending(trips, sns, topic, saved)
    return reason


def _save_cursor(trips, previous, cursor):
    if previous == cursor:
        return
    try:
        trips.update_item(
            Key=CURSOR_KEY,
            UpdateExpression="SET #status = :completed, next_trip_key = :cursor",
            ConditionExpression="attribute_not_exists(next_trip_key) OR next_trip_key = :previous",
            ExpressionAttributeNames={"#status": "status"},
            ExpressionAttributeValues={":completed": "COMPLETED", ":cursor": cursor, ":previous": previous},
        )
    except trips.meta.client.exceptions.ConditionalCheckFailedException:
        # Another invocation already advanced the shared scan.
        pass


def poll_trips(trips, sns, topic, remaining_millis):
    cursor_record = trips.get_item(Key=CURSOR_KEY, ConsistentRead=True).get("Item", {})
    start_cursor = cursor_record.get("next_trip_key")
    cursor = start_cursor
    counts = Counter()
    complete = False
    # Leave time for the current trip's writes and for saving the scan checkpoint.
    while remaining_millis() > POLL_RESERVE_MS:
        scan = {
            "Limit": 25,
            "ConsistentRead": True,
            "FilterExpression": "attribute_not_exists(#status) OR #status <> :completed",
            "ExpressionAttributeNames": {"#status": "status"},
            "ExpressionAttributeValues": {":completed": "COMPLETED"},
        }
        if cursor:
            scan["ExclusiveStartKey"] = cursor
        page = trips.scan(**scan)
        for trip in page.get("Items", []):
            if remaining_millis() <= POLL_RESERVE_MS:
                _save_cursor(trips, start_cursor, cursor)
                return {"scan_complete": False, "outcomes": dict(counts)}
            try:
                outcome = _poll_trip(trips, sns, topic, trip)
            except (BotoCoreError, ClientError, KeyError, ValueError, OverflowError, RuntimeError):
                LOGGER.exception("Trip poll failed for %s", trip["trip_id"])
                outcome = "ERROR"
            counts[outcome] += 1
            cursor = {"trip_id": trip["trip_id"]}
        cursor = page.get("LastEvaluatedKey")
        if not cursor:
            complete = True
            break
    _save_cursor(trips, start_cursor, cursor)
    return {"scan_complete": complete, "outcomes": dict(counts)}


def lambda_handler(event, context):
    summary = poll_trips(*_services(), context.get_remaining_time_in_millis)
    LOGGER.info("Monitor poll summary: %s", summary)
    if event.get("routeKey") == "POST /trips/poll-now":
        return {"statusCode": 200, "headers": {"content-type": "application/json"}, "body": json.dumps(summary)}
    return summary
