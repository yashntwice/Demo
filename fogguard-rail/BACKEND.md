# FogSafe backend API

The repository root README defines the product requirements. Deploy the SAM template from this directory using Python 3.12 and the AWS SAM CLI.

```powershell
sam build
sam deploy --stack-name fogguard-rail --region ap-southeast-2 --resolve-s3 --capabilities CAPABILITY_IAM --parameter-overrides AlertEmail=you@example.com
```

All endpoints use AWS IAM request signing. The existing stack gains RoadWeather, RoadJourneys, RoadAlerts, and a road API Lambda. Road advisory publishing uses the existing SNS topic and its confirmed subscription.

| Endpoint | Input | Result |
| --- | --- | --- |
| GET /weather | latitude and longitude query parameters | Latest hourly model estimate, source, timestamp, visibility, temperature, humidity, dew point, wind speed in m/s, weather code, and prototype risk. Saves the result in RoadWeather. |
| GET /forecast | latitude and longitude query parameters | Next 24 hourly estimates, next-hour deterioration indicator, potential improvement time. |
| POST /routes/analyze | origin, destination, optional departure_iso | Road geometry, route alternatives, distance, duration, eight samples per route, visibility exposure and coverage. |
| POST /routes/compare | Same input | Alternatives for comparison by distance, time, coverage, and fog exposure. |
| POST /journeys | Same input, optional route_index | Stores selected route and issues a pre-journey SNS advisory if sampled visibility is high risk. |
| GET /journeys/{journey_id} | Journey identifier | Stored road journey. |
| POST /journeys/{journey_id}/position | latitude, longitude, timestamp_iso | Refreshes remaining sample weather and issues a deduplicated upcoming-zone advisory. |

Locations use numeric latitude and longitude. Departures use an explicit UTC offset and must fall within the next 48 hours. Position observations must be recent and within 500 metres of route geometry. Distances ahead are estimates along the route to a sampled point.

```json
{
  "origin": {"latitude": 28.6139, "longitude": 77.2090},
  "destination": {"latitude": 27.1767, "longitude": 78.0081}
}
```

Open-Meteo supplies model forecasts, including the latest hourly estimate. Responses identify MODEL_FORECAST when provided by the adapter. OSRM supplies road geometry and available alternatives. Public provider availability and usage terms apply. Configure WEATHER_API_URL and ROUTING_API_URL on the road Lambda for compatible hosted providers. Attribution belongs in the frontend, including Open-Meteo and OpenStreetMap contributors.

Thresholds follow the prototype in the root README. Missing or invalid visibility produces INSUFFICIENT_DATA. Overall road safety requires additional information about traffic, road conditions, and official guidance. Humidity never substitutes for a visibility measurement.

The backend returns rule-based forecast advisories. A trained Random Forest requires labeled historical visibility data and evaluation. Frontend maps, voice delivery, road journey scheduling, and continuous background weather checks remain further integration work. Road zone checks currently run when the frontend posts a position. The existing five-minute schedule processes railway trips.

Road alerts are recorded in RoadAlerts. Repeated advisories share a conditional key. An ambiguous SNS response can produce duplicate delivery on retry. Existing railway APIs remain available for data already created by the Phase 1 and Phase 2 demo.

```powershell
$env:PYTHONPATH = 'src'
uv run --no-project --python 3.12 --with boto3 python -m unittest discover -s tests -v
```
