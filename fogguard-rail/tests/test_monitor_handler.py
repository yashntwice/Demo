import json
import unittest
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch

from botocore.exceptions import ClientError

from monitor_handler import CURSOR_KEY, _poll_trip, lambda_handler, poll_trips
from risk_engine import trip_risk_fields


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime.now(UTC)
        self.trip = {
            "trip_id": "demo",
            "leg1": {"train_no": "12001", "junction": "CNB", "scheduled_arrival_iso": "2026-12-17T08:00:00+05:30"},
            "leg2": {"train_no": "22436", "junction": "CNB", "scheduled_departure_iso": "2026-12-17T08:45:00+05:30"},
            "base_transfer_mins": 15,
            "fog_margin_mins": 5,
            "last_feed_timestamp": (self.now - timedelta(minutes=20)).isoformat(),
        }
        self.trip.update(trip_risk_fields(self.trip, 0))
        self.sns = Mock()
        self.sns.publish.return_value = {"MessageId": "message-1"}
        self.enterContext(patch.dict("os.environ", {"EXTERNAL_FEED_URL": ""}))
        self.enterContext(patch("monitor_handler._write_trip", side_effect=self.save_trip))

    def save_trip(self, table, snapshot, fields, *, observation=False, remove_pending=False):
        if snapshot.get("monitor_revision") != self.trip.get("monitor_revision"):
            return None
        if observation and snapshot.get("last_feed_timestamp") != self.trip.get("last_feed_timestamp"):
            return None
        self.trip.update(deepcopy(fields), monitor_revision=snapshot.get("monitor_revision", 0) + 1)
        if remove_pending:
            del self.trip["pending_alert"]
        return deepcopy(self.trip)

    def set_mock(self, delay, age):
        self.trip["mock_feed"] = {
            "delay_mins": delay,
            "feed_timestamp_iso": (self.now - timedelta(minutes=age)).isoformat(),
            "fog_severity": "DENSE",
        }

    def poll(self, snapshot=None):
        return _poll_trip(None, self.sns, "topic", deepcopy(self.trip if snapshot is None else snapshot))

    def test_stale_preserves_accepted_delay_risk_and_timestamp(self):
        self.trip.update(trip_risk_fields(self.trip, 10))
        timestamp = self.trip["last_feed_timestamp"]
        self.set_mock(35, 26)
        for _ in range(2):
            self.assertEqual(self.poll(), "STALE_FEED_HELD")
        self.assertEqual(self.trip["current_delay_mins"], 10)
        self.assertEqual(self.trip["risk_state"], "AT_RISK")
        self.assertEqual(self.trip["last_feed_timestamp"], timestamp)
        self.assertEqual(self.trip["data_freshness"], "STALE")
        self.assertEqual(len(self.trip["alert_history"]), 1)
        event = self.trip["alert_history"][0]
        self.assertEqual((event["event_type"], event["reason"]), ("SUPPRESSED", "STALE_FEED_HELD"))
        self.assertEqual((event["delay_mins"], event["observed_delay_mins"]), (10, 35))
        self.sns.publish.assert_not_called()

    def test_out_of_order_observation_preserves_state(self):
        self.set_mock(35, 22)
        self.assertEqual(self.poll(), "OUT_OF_ORDER_FEED_HELD")
        self.assertEqual(self.trip["current_delay_mins"], 0)
        self.sns.publish.assert_not_called()

    def test_jitter_keeps_risk_stable_and_audits_suppression(self):
        self.trip.update(trip_risk_fields(self.trip, 8))
        self.trip["alert_history"] = [{"alert_id": str(i)} for i in range(10)]
        self.set_mock(10, 5)
        for _ in range(2):
            self.assertEqual(self.poll(), "JITTER_SUPPRESSED")
        self.assertEqual((self.trip["current_delay_mins"], self.trip["risk_state"]), (8, "SAFE"))
        self.assertEqual(self.trip["effective_buffer_mins"], 17)
        self.assertEqual(self.trip["last_feed_timestamp"], self.trip["mock_feed"]["feed_timestamp_iso"])
        self.assertEqual(self.trip["monitor_reason"], "JITTER_SUPPRESSED")
        self.assertEqual(len(self.trip["alert_history"]), 10)
        self.assertEqual(self.trip["alert_history"][0]["alert_id"], "1")
        self.assertEqual(self.trip["alert_history"][-1]["observed_delay_mins"], 10)
        self.set_mock(8, 4)
        self.assertEqual(self.poll(), "JITTER_SUPPRESSED")
        self.assertEqual(self.trip["risk_state"], "SAFE")
        self.sns.publish.assert_not_called()
        self.set_mock(12, 3)
        self.assertEqual(self.poll(), "ALERT_PUBLISHED")
        self.assertEqual(self.trip["risk_state"], "AT_RISK")

    def test_escalations_recovery_and_history_cap(self):
        self.trip["alert_history"] = [{"alert_id": str(i)} for i in range(10)]
        for delay, age, risk in [(10, 6, "AT_RISK"), (26, 4, "LIKELY_MISSED"), (0, 2, "SAFE")]:
            self.set_mock(delay, age)
            self.assertEqual(self.poll(), "ALERT_PUBLISHED")
            self.assertEqual(self.trip["risk_state"], risk)
            self.assertEqual(self.trip["last_alert_state"], risk)
            self.assertIn("last_alert_timestamp", self.trip)
        self.assertEqual(self.sns.publish.call_count, 3)
        self.assertEqual(len(self.trip["alert_history"]), 10)
        self.assertEqual(self.trip["alert_history"][0]["alert_id"], "3")
        self.assertEqual(self.trip["alert_history"][-1]["reason"], "RECOVERED_TO_SAFE")

    def test_repeated_and_overlapping_polls_publish_once(self):
        self.set_mock(10, 5)
        older_snapshot = deepcopy(self.trip)
        self.assertEqual(self.poll(), "ALERT_PUBLISHED")
        self.assertEqual(self.poll(older_snapshot), "CONCURRENT_UPDATE")
        self.assertEqual(self.poll(), "JITTER_SUPPRESSED")
        self.assertEqual(self.poll(), "JITTER_SUPPRESSED")
        self.sns.publish.assert_called_once()
        history = self.trip["alert_history"]
        self.assertEqual([event["event_type"] for event in history], ["PUBLISHED", "SUPPRESSED"])
        self.assertEqual(history[-1]["reason"], "JITTER_SUPPRESSED")

    def test_failed_publish_leaves_alert_for_retry(self):
        self.set_mock(10, 5)
        failure = ClientError({"Error": {"Code": "ServiceUnavailable"}}, "Publish")
        self.sns.publish.side_effect = [failure, {"MessageId": "retried"}]
        with self.assertRaises(ClientError):
            self.poll()
        self.assertNotIn("last_alert_state", self.trip)
        pending_id = self.trip["pending_alert"]["alert_id"]
        self.assertEqual(self.poll(), "ALERT_IN_PROGRESS")
        self.trip["pending_alert"]["lease_until"] = self.now.isoformat()
        self.assertEqual(self.poll(), "ALERT_PUBLISHED")
        self.assertEqual(self.trip["alert_history"][0]["alert_id"], pending_id)
        self.assertNotIn("pending_alert", self.trip)

    def test_expired_pending_alert_is_discarded(self):
        self.trip["pending_alert"] = {"feed_timestamp_iso": (self.now - timedelta(minutes=26)).isoformat(), "delay_mins": 30}
        self.assertEqual(self.poll(), "STALE_FEED_HELD")
        self.assertNotIn("pending_alert", self.trip)
        self.sns.publish.assert_not_called()


class PollCycleTests(unittest.TestCase):
    @patch("monitor_handler._poll_trip", return_value="NO_ALERT_CHANGE")
    def test_paginates_and_filters_completed_trips(self, process_trip):
        table = Mock()
        table.get_item.return_value = {}
        table.scan.side_effect = [{"Items": [], "LastEvaluatedKey": {"trip_id": "page-1"}},
                                  {"Items": [{"trip_id": "active"}]}]
        summary = poll_trips(table, Mock(), "topic", lambda: 25_000)
        self.assertEqual(summary, {"scan_complete": True, "outcomes": {"NO_ALERT_CHANGE": 1}})
        self.assertEqual(table.scan.call_args.kwargs["ExclusiveStartKey"], {"trip_id": "page-1"})
        self.assertEqual(table.scan.call_args.kwargs["ExpressionAttributeValues"], {":completed": "COMPLETED"})
        process_trip.assert_called_once()

    @patch("monitor_handler._poll_trip", return_value="NO_ALERT_CHANGE")
    def test_persists_checkpoint_before_timeout(self, process_trip):
        table = Mock()
        table.get_item.return_value = {}
        table.scan.return_value = {"Items": [{"trip_id": "first"}, {"trip_id": "second"}]}
        remaining = iter([30_000, 20_000, 10_000])
        summary = poll_trips(table, Mock(), "topic", lambda: next(remaining))
        self.assertFalse(summary["scan_complete"])
        self.assertEqual(table.update_item.call_args.kwargs["Key"], CURSOR_KEY)
        self.assertEqual(table.update_item.call_args.kwargs["ExpressionAttributeValues"][":cursor"], {"trip_id": "first"})
        process_trip.assert_called_once()

    @patch("monitor_handler.poll_trips", return_value={"scan_complete": True, "outcomes": {}})
    @patch("monitor_handler._services", return_value=(None, None, "topic"))
    def test_rest_and_schedule_share_same_poll_cycle(self, services, poll):
        context = Mock()
        scheduled = lambda_handler({"source": "aws.events"}, context)
        response = lambda_handler({"routeKey": "POST /trips/poll-now"}, context)
        self.assertEqual(response["statusCode"], 200)
        self.assertEqual(json.loads(response["body"]), scheduled)
        self.assertEqual(poll.call_count, 2)
