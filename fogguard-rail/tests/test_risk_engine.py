import unittest
from datetime import UTC, datetime, timedelta

from risk_engine import calculate_risk, freshness_status, resolve_base_transfer_mins


class RiskEngineTests(unittest.TestCase):
    def test_transfer_profiles_and_override(self):
        for profile, expected in {"fast": 10, "standard": 15, "heavy_luggage": 25}.items():
            with self.subTest(profile=profile):
                self.assertEqual(resolve_base_transfer_mins(profile), expected)
                self.assertEqual(resolve_base_transfer_mins(profile, 0), 0)
        with self.assertRaises(ValueError):
            resolve_base_transfer_mins("unknown", 10)
        with self.assertRaises(ValueError):
            resolve_base_transfer_mins("fast", True)

    def test_risk_boundaries_with_fog_and_delay(self):
        arrival = "2026-12-17T08:00:00+05:30"
        predicted = datetime(2026, 12, 17, 2, 50, tzinfo=UTC)
        for minutes, state in [(16, "SAFE"), (15, "AT_RISK"), (0, "AT_RISK"), (-1, "LIKELY_MISSED")]:
            with self.subTest(minutes=minutes):
                departure = predicted + timedelta(minutes=20 + minutes)
                result = calculate_risk(arrival, departure, 20, 15, 5)
                self.assertEqual(result.predicted_arrival, predicted)
                self.assertEqual(result.effective_buffer_mins, minutes)
                self.assertEqual(result.risk_state, state)

    def test_subminute_resolution_and_midnight(self):
        arrival = "2026-12-17T23:59:59Z"
        safe = calculate_risk(arrival, "2026-12-18T00:25:00Z", 0, 10, 0)
        missed = calculate_risk(arrival, "2026-12-18T00:09:58Z", 0, 10, 0)
        self.assertEqual((safe.effective_buffer_mins, safe.risk_state), (15, "SAFE"))
        self.assertEqual((missed.effective_buffer_mins, missed.risk_state), (-1, "LIKELY_MISSED"))

    def test_freshness_boundaries(self):
        now = datetime(2026, 12, 17, 10, tzinfo=UTC)
        cases = [(599, "FRESH"), (600, "DELAYED_FEED"), (1500, "DELAYED_FEED"), (1501, "STALE")]
        for age_seconds, expected in cases:
            with self.subTest(age_seconds=age_seconds):
                feed = (now - timedelta(seconds=age_seconds)).isoformat()
                self.assertEqual(freshness_status(feed, now), expected)
        self.assertEqual(freshness_status(None, now), "STALE")

    def test_negative_delay_is_an_early_arrival(self):
        scheduled = "2026-12-17T10:00:00Z"
        result = calculate_risk(scheduled, scheduled, -10, 10, 0)
        self.assertEqual(result.predicted_arrival, datetime(2026, 12, 17, 9, 50, tzinfo=UTC))
        self.assertEqual((result.effective_buffer_mins, result.risk_state), (0, "AT_RISK"))

    def test_rejects_naive_timestamps_and_invalid_minutes(self):
        utc = "2026-12-17T10:00:00Z"
        with self.assertRaises(ValueError):
            calculate_risk("2026-12-17T08:00", utc, 0, 10, 0)
        for invalid in [True, 2.5, "2"]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                calculate_risk(utc, utc, invalid, 10, 0)
