import unittest
from datetime import UTC, datetime, timedelta

from alert_engine import format_alert, should_send_alert


NOW = datetime(2026, 12, 17, 3, tzinfo=UTC)


class AlertEngineTests(unittest.TestCase):
    def test_jitter_suppresses_even_a_risk_transition(self):
        for change in (-3, 0, 3):
            with self.subTest(change=change):
                self.assertEqual(should_send_alert("SAFE", "AT_RISK", 10, 10 + change, NOW, NOW),
                                 (False, "JITTER_SUPPRESSED"))

    def test_stale_has_priority_over_jitter_and_escalation(self):
        old = NOW - timedelta(minutes=25, seconds=1)
        for delay in (11, 35):
            self.assertEqual(should_send_alert("SAFE", "LIKELY_MISSED", 10, delay, old, NOW),
                             (False, "STALE_FEED_HELD"))

    def test_escalation_and_recovery(self):
        for previous, current, reason in [
            ("SAFE", "AT_RISK", "RISK_WORSENED"),
            ("SAFE", "LIKELY_MISSED", "RISK_WORSENED"),
            ("AT_RISK", "LIKELY_MISSED", "RISK_WORSENED"),
            ("AT_RISK", "SAFE", "RECOVERED_TO_SAFE"),
            ("LIKELY_MISSED", "SAFE", "RECOVERED_TO_SAFE"),
        ]:
            with self.subTest(previous=previous, current=current):
                delay = 0 if current == "SAFE" else 30
                self.assertEqual(should_send_alert(previous, current, 15, delay, NOW, NOW), (True, reason))

    def test_same_risk_delay_threshold_and_partial_recovery(self):
        self.assertEqual(should_send_alert("AT_RISK", "AT_RISK", 10, 25, NOW, NOW),
                         (True, "AT_RISK_DELAY_INCREASED"))
        for previous, current, delay in [
            ("AT_RISK", "AT_RISK", 24), ("LIKELY_MISSED", "AT_RISK", 0), ("SAFE", "SAFE", 26),
        ]:
            self.assertEqual(should_send_alert(previous, current, 10, delay, NOW, NOW),
                             (False, "NO_ALERT_CHANGE"))

    def test_message_contains_all_alert_details(self):
        trip = {"trip_id": "demo", "leg1": {"train_no": "12001", "junction": "CNB"}, "leg2": {"train_no": "22436"}}
        alert = {"risk_state": "AT_RISK", "delay_mins": 22, "effective_buffer_mins": 8,
                 "data_freshness": "DELAYED_FEED", "reason": "RISK_WORSENED", "alert_id": "test"}
        subject, message = format_alert(trip, alert)
        self.assertLess(len(subject), 100)
        for text in ("12001 -> 22436", "CNB", "22 min", "8 min", "AT_RISK", "DELAYED_FEED", "Risk worsened"):
            self.assertIn(text, message)
