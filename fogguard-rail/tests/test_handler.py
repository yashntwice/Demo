import json
import unittest
from unittest.mock import patch

import boto3
from boto3.dynamodb.types import TypeSerializer
from botocore.stub import ANY, Stubber

from handler import lambda_handler


TRIP_ID = "winter-connection"
TRIP_KEY = {"trip_id": TRIP_ID}
CREATE_BODY = {
    **TRIP_KEY,
    "leg1": {"train_no": "12301", "origin": "HWH", "junction": "ndls", "scheduled_arrival_iso": "2026-12-17T08:00:00+05:30"},
    "leg2": {"train_no": "12952", "junction": "NDLS", "destination": "BCT", "scheduled_departure_iso": "2026-12-17T08:45:00+05:30"},
    "fog_margin_mins": 5,
}
STORED_TRIP = {
    **CREATE_BODY,
    "leg1": {**CREATE_BODY["leg1"], "junction": "NDLS", "scheduled_arrival_iso": "2026-12-17T02:30:00+00:00"},
    "leg2": {**CREATE_BODY["leg2"], "scheduled_departure_iso": "2026-12-17T03:15:00+00:00"},
    "transfer_profile": "standard",
    "base_transfer_mins": 15,
    "current_delay_mins": 0,
    "predicted_arrival_iso": "2026-12-17T02:30:00+00:00",
    "effective_buffer_mins": 25,
    "risk_state": "SAFE",
}
FEED = {"current_delay_mins": 26, "last_feed_timestamp": "2026-12-17T02:20:00Z"}
UPDATED_TRIP = {
    **STORED_TRIP,
    "last_feed_timestamp": "2026-12-17T02:20:00+00:00",
    "current_delay_mins": 26,
    "predicted_arrival_iso": "2026-12-17T02:56:00+00:00",
    "effective_buffer_mins": -1,
    "risk_state": "LIKELY_MISSED",
}


def wire_item(item):
    serializer = TypeSerializer()
    return {key: serializer.serialize(value) for key, value in item.items()}


class HandlerTests(unittest.TestCase):
    def setUp(self):
        dynamodb = boto3.resource(
            "dynamodb", region_name="ap-south-1", aws_access_key_id="test", aws_secret_access_key="test"
        )
        self.stub = Stubber(dynamodb.meta.client)
        self.enterContext(self.stub)
        self.addCleanup(self.stub.assert_no_pending_responses)
        self.enterContext(patch("handler.table", side_effect=lambda key: dynamodb.Table(key)))

    def invoke(self, route, params=None, data=None):
        event = {"version": "2.0", "routeKey": route, "pathParameters": params}
        if data is not None:
            event["body"] = json.dumps(data)
        response = lambda_handler(event, None)
        return response["statusCode"], json.loads(response["body"])

    def stub_read(self, item):
        self.stub.add_response(
            "get_item", {"Item": wire_item(item)} if item is not None else {},
            {"TableName": "TRIPS_TABLE", "Key": TRIP_KEY, "ConsistentRead": True},
        )

    def test_create_trip_and_reject_duplicate(self):
        expected = {"TableName": "TRIPS_TABLE", "Item": STORED_TRIP, "ConditionExpression": "attribute_not_exists(trip_id)"}
        self.stub.add_response("put_item", {}, expected)
        self.stub.add_client_error("put_item", "ConditionalCheckFailedException", expected_params=expected)
        status, body = self.invoke("POST /trips", data=CREATE_BODY)
        self.assertEqual((status, body), (201, {**STORED_TRIP, "freshness_status": "STALE"}))
        self.assertEqual(self.invoke("POST /trips", data=CREATE_BODY)[0], 409)

    def test_read_trip_and_missing_trip(self):
        self.stub_read(STORED_TRIP)
        self.stub_read(None)
        status, body = self.invoke("GET /trips/{trip_id}", TRIP_KEY)
        self.assertEqual((status, body), (200, {**STORED_TRIP, "freshness_status": "STALE"}))
        self.assertEqual(self.invoke("GET /trips/{trip_id}", TRIP_KEY)[0], 404)

    def test_update_delay_and_retry_same_observation(self):
        self.stub_read(STORED_TRIP)
        self.stub.add_response("update_item", {"Attributes": wire_item(UPDATED_TRIP)}, {
            "TableName": "TRIPS_TABLE",
            "Key": TRIP_KEY,
            "ConditionExpression": "attribute_exists(trip_id) AND attribute_not_exists(#last_feed_timestamp)",
            "UpdateExpression": "SET #current_delay_mins = :current_delay_mins, "
                                "#predicted_arrival_iso = :predicted_arrival_iso, "
                                "#effective_buffer_mins = :effective_buffer_mins, "
                                "#risk_state = :risk_state, #last_feed_timestamp = :last_feed_timestamp",
            "ExpressionAttributeNames": ANY,
            "ExpressionAttributeValues": {
                f":{key}": value for key, value in UPDATED_TRIP.items() if STORED_TRIP.get(key) != value
            },
            "ReturnValues": "ALL_NEW",
        })
        self.stub_read(UPDATED_TRIP)
        for _ in range(2):
            status, body = self.invoke("PATCH /trips/{trip_id}/delay", TRIP_KEY, FEED)
            self.assertEqual(status, 200)
            self.assertEqual(body["effective_buffer_mins"], -1)
            self.assertEqual(body["risk_state"], "LIKELY_MISSED")

    def test_concurrent_newer_feed_wins_and_conflicts_with_older_feed(self):
        self.stub_read(UPDATED_TRIP)
        self.stub.add_client_error("update_item", "ConditionalCheckFailedException", expected_params={
            "TableName": "TRIPS_TABLE", "Key": TRIP_KEY,
            "ConditionExpression": "attribute_exists(trip_id) AND #last_feed_timestamp = :previous_timestamp",
            "UpdateExpression": ANY, "ExpressionAttributeNames": ANY,
            "ExpressionAttributeValues": ANY, "ReturnValues": "ALL_NEW",
        })
        self.stub_read({**UPDATED_TRIP, "last_feed_timestamp": "2026-12-17T02:22:00+00:00"})
        incoming = {**FEED, "last_feed_timestamp": "2026-12-17T07:51:00+05:30"}
        self.assertEqual(self.invoke("PATCH /trips/{trip_id}/delay", TRIP_KEY, incoming)[0], 409)

    def test_validates_offsets_and_junction_match(self):
        no_offset = {**CREATE_BODY, "leg1": {**CREATE_BODY["leg1"], "scheduled_arrival_iso": "2026-12-17T08:00:00"}}
        wrong_junction = {**CREATE_BODY, "leg2": {**CREATE_BODY["leg2"], "junction": "LKO"}}
        for data in [no_offset, wrong_junction, {**CREATE_BODY, "fog_margin_mins": True}]:
            with self.subTest(data=data):
                self.assertEqual(self.invoke("POST /trips", data=data)[0], 400)

    def test_list_alternatives_including_empty_junction(self):
        option = {
            "option_id": "backup-1", "mode": "train", "service_no": "12345",
            "departure_iso": "2026-12-17T10:00:00+05:30", "arrival_iso": "2026-12-17T12:00:00+05:30",
            "reliability_note": "Example alternative",
        }
        params = {"TableName": "CORRIDOR_ALTERNATIVES_TABLE", "Key": {"junction_code": "NDLS"}, "ConsistentRead": True}
        for options in [[option], []]:
            response = {"Item": wire_item({"junction_code": "NDLS", "backup_options": options})} if options else {}
            self.stub.add_response("get_item", response, params)
            status, body = self.invoke("GET /junctions/{junction_code}/alternatives", {"junction_code": "ndls"})
            self.assertEqual((status, body), (200, {"junction_code": "NDLS", "backup_options": options}))
