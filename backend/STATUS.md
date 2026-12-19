# FogSafe road backend status

The root README defines the five product modules. BACKEND.md documents the seven IAM-protected API routes and Sydney deployment commands.

| Module | Implemented | Pending |
| --- | --- | --- |
| Location monitoring | Open-Meteo current and hourly visibility, temperature, humidity, wind, dew point and weather code. Lambda stores current estimates in DynamoDB. | Field validation against road observations. |
| Route detection | OSRM road geometry, distance and travel time, eight samples per route with arrival-time visibility and an insufficient-data state. Checkpoints favor mapped driving maneuvers, and other samples are marked as forecast points. | Coverage evaluation. |
| Prediction | 24-hour visibility forecast classified with the README thresholds, including deterioration and improvement indicators. | Labeled historical data, trained Random Forest and accuracy evaluation. |
| Alerts | Pre-journey warnings, upcoming zones, weather deterioration and possible departure improvements. Position updates trigger checks. DynamoDB records advisories and SNS publishes them. A live pre-journey advisory reached a confirmed SQS subscriber. | Road background polling, voice or browser notifications, email delivery and duplicate-delivery checks. |
| Journey planning | Route alternatives, coverage, estimated fog exposure, stored journeys and GPS progress. | Frontend comparison and end-to-end driving demo. |

On 2026-12-19, all 17 local tests passed and the separate `fogsafe-road-live` stack reached `CREATE_COMPLETE` in `ap-southeast-2`. The IAM-protected [road API](https://emc997a1a8.execute-api.ap-southeast-2.amazonaws.com) retrieved Delhi weather and a 24-hour forecast from Open-Meteo. A Sacramento-area comparison returned two routes with Open-Meteo coverage at all eight checkpoints on each route. The smoke test read back weather, journey and advisory records from DynamoDB and matched the pre-journey SNS message ID to the message received by a confirmed temporary SQS subscriber. The test subscription and queue were removed afterward.

The live deployment used a locally translated SAM template and the `fogsafe-road-cloudformation` service role after CloudFormation rejected the CLI session token during resource creation. The earlier `fogsafe-road` attempt rolled back. Use `fogsafe-road-live` for the road deployment.
