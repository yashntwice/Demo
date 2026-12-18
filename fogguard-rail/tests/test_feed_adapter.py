import io
import json
import unittest
from decimal import Decimal
from unittest.mock import patch
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

from feed_adapter import get_feed


OBSERVATION = {"delay_mins": 21, "feed_timestamp_iso": "2026-12-17T08:03:00+05:30", "fog_severity": "DENSE"}
TRIP = {"trip_id": "demo", "leg1": {"train_no": "12001", "junction": "CNB"},
        "current_delay_mins": Decimal(17), "last_feed_timestamp": "2026-12-17T02:30:00+00:00"}


class FeedAdapterTests(unittest.TestCase):
    @patch.dict("os.environ", {"EXTERNAL_FEED_URL": "https://example.com/train?region=IN"})
    @patch("feed_adapter.urlopen")
    def test_external_observation_and_query(self, urlopen):
        urlopen.return_value = io.BytesIO(json.dumps(OBSERVATION).encode())
        result = get_feed(TRIP)
        self.assertEqual(result, {**OBSERVATION, "source": "external", "feed_timestamp_iso": "2026-12-17T02:33:00+00:00"})
        request = urlopen.call_args.args[0]
        self.assertEqual(parse_qs(urlsplit(request.full_url).query),
                         {"region": ["IN"], "trip_id": ["demo"], "train_no": ["12001"], "junction": ["CNB"]})

    @patch.dict("os.environ", {"EXTERNAL_FEED_URL": "https://example.com/train"})
    @patch("feed_adapter.urlopen", side_effect=URLError("offline"))
    def test_unreachable_feed_uses_mock_then_existing_state(self, urlopen):
        mock = {**OBSERVATION, "delay_mins": Decimal(21)}
        self.assertEqual(get_feed({**TRIP, "mock_feed": mock})["source"], "mock")
        result = get_feed({**TRIP, "mock_feed": {"delay_mins": 0}})
        self.assertEqual(result, {"delay_mins": 17, "feed_timestamp_iso": TRIP["last_feed_timestamp"],
                                  "fog_severity": "LOW", "source": "current_state"})

    @patch.dict("os.environ", {"EXTERNAL_FEED_URL": ""})
    def test_missing_timestamp_is_never_fabricated(self):
        result = get_feed({"current_delay_mins": 17})
        self.assertEqual(result["feed_timestamp_iso"], "")
        self.assertEqual(result["delay_mins"], 17)
