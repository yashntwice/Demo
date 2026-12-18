# FogSafe road backend status

The root README defines the five product modules. BACKEND.md documents the seven IAM-protected API routes and Sydney deployment commands.

| Module | Implemented | Pending |
| --- | --- | --- |
| Location monitoring | Hourly Open-Meteo visibility, temperature, humidity, wind, dew point and weather code. Lambda stores current estimates in DynamoDB. | Field validation against road observations. |
| Route detection | OSRM road geometry, distance and travel time, eight samples per route with arrival-time visibility and an insufficient-data state. | Frontend map, place-name search and coverage evaluation. |
| Prediction | 24-hour visibility forecast classified with the README thresholds, including deterioration and improvement indicators. | Labeled historical data, trained Random Forest and accuracy evaluation. |
| Alerts | Pre-journey warnings, upcoming zones, weather deterioration and possible departure improvements. Position updates trigger checks. DynamoDB records advisories and SNS publishes them. | Road background polling, voice or browser notifications, real AWS delivery and duplicate-delivery checks. |
| Journey planning | Route alternatives, coverage, estimated fog exposure, stored journeys and GPS progress. | Frontend comparison and end-to-end driving demo. |

Nine road tests cover thresholds, missing data, geometry sampling, GPS validity, forecast timing and API behavior. SAM lint and packaging are checked locally. Prior live provider checks retrieved Delhi weather and Delhi?Agra routing. The road stack has yet to be deployed and smoke-tested. The earlier Sydney deployment verified railway behavior only.

Use a separate fogsafe-road stack for deployment. Updating the earlier railway stack with the road-only template could remove its railway resources and data.
