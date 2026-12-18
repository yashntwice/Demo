import json
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock, patch

from road_adapter import weather_at
from road_engine import coordinate, exposure, sample_geometry, visibility_risk
from road_handler import _outlook, _position, lambda_handler


class RoadTests(unittest.TestCase):
    @patch('road_handler.weather_series')
    def test_outlook_detects_deterioration_and_improvement(self, provider):
        now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
        provider.return_value = [{'timestamp_iso': (now + timedelta(hours=i)).isoformat(), 'visibility': visibility}
                                 for i, visibility in enumerate([600, 150, 1200, 1200, 1200, 1200, 1200])]
        result = _outlook({'latitude': 28, 'longitude': 77})
        self.assertTrue(result['deterioration_next_hour'])
        self.assertEqual(result['potential_improvement_iso'], (now + timedelta(hours=2)).isoformat())

    def test_position_requires_recent_location_near_route(self):
        journey = {'route': {'geometry': {'coordinates': [[77, 28], [78, 28]]}, 'samples': []}}
        for location in [
            {'latitude': 0, 'longitude': 0, 'timestamp_iso': datetime.now(UTC).isoformat()},
            {'latitude': 28, 'longitude': 77, 'timestamp_iso': (datetime.now(UTC) - timedelta(minutes=3)).isoformat()},
        ]:
            with self.assertRaises(ValueError):
                _position(journey, location)

    def test_thresholds_and_missing_visibility(self):
        for value, expected in [(1001, 'LOW'), (1000, 'MODERATE'), (500, 'MODERATE'), (499, 'HIGH'),
                                (200, 'HIGH'), (199, 'VERY_HIGH'), (None, 'INSUFFICIENT_DATA'),
                                (-1, 'INSUFFICIENT_DATA'), (True, 'INSUFFICIENT_DATA')]:
            self.assertEqual(visibility_risk(value), expected)

    def test_unknown_samples_prevent_low_risk(self):
        result = exposure([{'weather': {'risk_state': level}} for level in ['LOW', 'INSUFFICIENT_DATA']])
        self.assertEqual(result['risk_state'], 'INSUFFICIENT_DATA')
        self.assertEqual(result['coverage_fraction'], 0.5)

    def test_geometry_samples_are_along_route(self):
        samples = sample_geometry([[0, 0], [1, 0], [1, 1]], 3)
        self.assertAlmostEqual(samples[1]['longitude'], 1)
        self.assertAlmostEqual(samples[1]['latitude'], 0)
        self.assertGreater(samples[-1]['distance_km'], 220)

    def test_forecast_outside_horizon_is_unknown(self):
        rows = [{'timestamp_iso': '2026-12-18T10:00:00+00:00', 'visibility': 100}]
        self.assertEqual(weather_at(rows, '2026-12-18T10:30:00Z')['risk_state'], 'VERY_HIGH')
        self.assertEqual(weather_at(rows, '2026-12-18T12:00:00Z')['risk_state'], 'INSUFFICIENT_DATA')

    def test_invalid_coordinates_rejected(self):
        for value in [{'latitude': 91, 'longitude': 0}, {'latitude': True, 'longitude': 0}]:
            with self.assertRaises(ValueError):
                coordinate(value)

    @patch('road_handler.table')
    @patch('road_handler.weather_series')
    def test_weather_endpoint_persists_provider_result(self, provider, table):
        provider.return_value = [{'timestamp_iso': datetime.now(UTC).replace(minute=0, second=0, microsecond=0).isoformat(),
                                 'visibility': 120, 'temperature_2m': 8, 'source': 'open-meteo'}]
        result = lambda_handler({'routeKey': 'GET /weather', 'queryStringParameters': {'latitude': '28.6', 'longitude': '77.2'}}, None)
        self.assertEqual(result['statusCode'], 200)
        self.assertEqual(json.loads(result['body'])['weather']['risk_state'], 'VERY_HIGH')
        table.return_value.put_item.assert_called_once()

    @patch('road_handler.road_routes')
    @patch('road_handler._weather', return_value={'risk_state': 'INSUFFICIENT_DATA'})
    def test_route_endpoint_retains_geometry_and_unknown_coverage(self, weather, routes):
        routes.return_value = [{'geometry': {'type': 'LineString', 'coordinates': [[77, 28], [78, 28]]}, 'duration': 3600, 'distance': 100000}]
        result = lambda_handler({'routeKey': 'POST /routes/compare', 'body': json.dumps({
            'origin': {'latitude': 28, 'longitude': 77}, 'destination': {'latitude': 28, 'longitude': 78}})}, None)
        self.assertEqual(result['statusCode'], 200)
        route = json.loads(result['body'])['routes'][0]
        self.assertEqual(route['risk_state'], 'INSUFFICIENT_DATA')
        self.assertEqual(len(route['samples']), 8)
