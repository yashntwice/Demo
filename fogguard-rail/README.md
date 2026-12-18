# FogGuard Rail

FogGuard Rail tracks two-leg railway itineraries, recalculates missed-connection risk, and serves stored backup services by junction. Phase 2 polls train observations every five minutes and sends Amazon SNS alerts for meaningful risk changes. The SAM stack uses Python 3.12 Lambda functions, API Gateway HTTP API, DynamoDB, EventBridge, and SNS.

## Deploy to Mumbai

Install Python 3.12, the AWS SAM CLI, and the AWS CLI. Configure AWS credentials with permission to deploy the stack. Run the following from the project root. [AWS SAM deployment reference](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/sam-cli-command-reference-sam-deploy.html)

```powershell
sam validate --lint --region ap-south-1
sam build
sam deploy --stack-name fogguard-rail --region ap-south-1 --resolve-s3 --capabilities CAPABILITY_IAM --parameter-overrides AlertEmail=you@example.com
```

For a guided deployment, add `--guided` to the deploy command. `AlertEmail` is optional and defaults to an empty string. To enable the HTTP feed, include `ExternalFeedUrl=https://feed.example.com/train` in the same `--parameter-overrides` argument list. The monitor runs every five minutes using an EventBridge rule. [AWS SAM schedule events](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/sam-property-function-schedule.html)

The package uses the Lambda runtime's copy of `boto3`. The stack outputs `ApiUrl`, `TripsTableName`, `CorridorAlternativesTableName`, and `FogAlertsTopicArn`. DynamoDB physical names are generated per stack. [AWS Lambda Python dependencies](https://docs.aws.amazon.com/lambda/latest/dg/python-package.html)

### Confirm the SNS email subscription

Open the AWS Notifications email and click **Confirm subscription**. Then check the subscription status with the AWS CLI. A confirmed subscription has an ARN in the `SubscriptionArn` column. If you have the token from the confirmation URL, you can also run `aws sns confirm-subscription --topic-arn $topic --token '<token>' --region ap-south-1`. [AWS SNS email subscription setup](https://docs.aws.amazon.com/sns/latest/dg/sns-email-notifications.html)

```powershell
$stack = aws cloudformation describe-stacks --stack-name fogguard-rail --region ap-south-1 | ConvertFrom-Json
$topic = ($stack.Stacks[0].Outputs | Where-Object OutputKey -eq FogAlertsTopicArn).OutputValue
aws sns list-subscriptions-by-topic --topic-arn $topic --region ap-south-1
```

## HTTP API

All routes require AWS Signature Version 4 credentials with `execute-api:Invoke` for the requested route. The API uses IAM access at the route level, so a caller granted access to trip routes can access any trip through those routes. [AWS SAM IAM authorization](https://docs.aws.amazon.com/serverless-application-model/latest/developerguide/sam-property-httpapi-httpapiauth.html)

| Method and path | Success | Request and response |
| --- | --- | --- |
| `POST /trips` | `201` | Send both leg objects. The response contains the trip and its calculated values. |
| `GET /trips/{trip_id}` | `200` | Returns the trip with freshness evaluated at request time. |
| `PATCH /trips/{trip_id}/delay` | `200` | Send `current_delay_mins` and `last_feed_timestamp`. Returns the updated trip. |
| `POST /trips/poll-now` | `200` | Runs the same poll as the schedule. No body is required. Returns `scan_complete` and outcome counts. |
| `GET /junctions/{junction_code}/alternatives` | `200` | Returns `junction_code` and `backup_options`. Junctions without records return an empty array. |

Trip creation accepts an optional `trip_id` and otherwise generates one. `transfer_profile` defaults to `standard`, `fog_margin_mins` and `current_delay_mins` default to `0`, and `base_transfer_mins` optionally overrides the profile's 10, 15, or 25 minutes. Minute fields take integers. A negative delay represents an early arrival, and transfer and fog times are nonnegative. Junction codes are normalized to uppercase and must match across the legs. Trip IDs and junction codes accept 1–128 ASCII letters, digits, underscores, or hyphens.

Schedule and feed timestamps require an explicit UTC offset, such as `+05:30` or `Z`, and are stored in UTC. A trip may omit the initial `last_feed_timestamp` and reports `STALE` until a feed timestamp is recorded. After that, it reports `FRESH` below 10 minutes, `DELAYED_FEED` from 10 through 25 minutes, and `STALE` above 25 minutes. Risk classification uses the exact time difference. For timestamps with seconds, the integer `effective_buffer_mins` rounds down to the next whole minute, so a buffer of 15 minutes and one second is stored as `15` and classified `SAFE`.

Invalid input returns `400`, an unknown trip returns `404`, and a duplicate trip ID or conflicting feed observation returns `409`. Replaying the most recently accepted timestamp with the same delay returns `200`. An observation with an older timestamp, or with the same timestamp and a different delay, returns `409`. The conditional DynamoDB update commits the observation and risk fields together. [DynamoDB conditional updates](https://docs.aws.amazon.com/amazondynamodb/latest/APIReference/API_UpdateItem.html)

## Monitoring and alerts

The monitor scans trips whose `status` is absent or different from `COMPLETED`. If a scan reaches its time budget, `scan_complete` is `false` and the next invocation resumes the scan. Per-trip errors appear under `outcomes.ERROR` and in the Lambda logs.

The adapter issues an HTTP GET to `ExternalFeedUrl` with `trip_id`, the first leg's `train_no`, and `junction` query parameters. The response uses the same JSON shape as the optional `mock_feed` object accepted by `POST /trips`.

```json
{
  "delay_mins": 10,
  "feed_timestamp_iso": "2026-12-17T08:03:00+05:30",
  "fog_severity": "DENSE"
}
```

Set a current observation timestamp for a demo. Use `LOW`, `MODERATE`, or `DENSE` for `fog_severity`. The adapter falls back to the trip's `mock_feed` when the endpoint is unset, unreachable, or returns invalid data. It then falls back to the current trip state if no valid mock is available. Fallback to current state retains the last accepted delay and timestamp. The monitor records fog severity from accepted observations and uses the trip's configured `fog_margin_mins` for risk calculations.

The monitor holds the accepted delay, buffer, and risk when an observation is stale, out of order, or within three minutes of the accepted delay. A newer jitter observation still updates feed freshness and the latest feed timestamp. Alerts are sent when risk worsens, when a trip remains `AT_RISK` and the delay increases by at least 15 minutes, or when a trip recovers to `SAFE`. The trip's `alert_history` holds the 10 most recent published alerts and suppressed decisions, with `event_type`, `reason`, and the relevant feed and risk values. Repeated polls of the same observation and suppression reason share one entry. `last_alert_state` and `last_alert_timestamp` track SNS publishes. The Phase 1 manual PATCH continues to update trip risk immediately. Alert evaluation runs on observations processed by the monitor.

Conditional writes ensure overlapping polls share a single pending alert. A failed publish stays pending for a later poll until the underlying observation becomes stale. Standard SNS can redeliver, and a publish with an ambiguous outcome can be retried with the same alert ID. [Amazon SNS publish reference](https://docs.aws.amazon.com/sns/latest/api/API_Publish.html)

## Try the deployed API

The PowerShell examples use `curl.exe` with AWS SigV4 support. The caller's AWS CLI profile must have invoke permissions. Replace the example trip ID before a second run.

```powershell
$stack = aws cloudformation describe-stacks --stack-name fogguard-rail --region ap-south-1 | ConvertFrom-Json
$api = ($stack.Stacks[0].Outputs | Where-Object OutputKey -eq ApiUrl).OutputValue
$credentials = aws configure export-credentials --format process | ConvertFrom-Json
$signed = @('--aws-sigv4', 'aws:amz:ap-south-1:execute-api', '--user', "$($credentials.AccessKeyId):$($credentials.SecretAccessKey)", '--fail-with-body')
if ($credentials.SessionToken) {
    $signed += @('--header', "x-amz-security-token: $($credentials.SessionToken)")
}

$create = @'
{
  "trip_id": "fog-demo-01",
  "leg1": {"train_no":"12301","origin":"HWH","junction":"NDLS","scheduled_arrival_iso":"2026-12-17T08:00:00+05:30"},
  "leg2": {"train_no":"12952","junction":"NDLS","destination":"MMCT","scheduled_departure_iso":"2026-12-17T08:45:00+05:30"},
  "transfer_profile": "standard",
  "fog_margin_mins": 5
}
'@
$create | curl.exe @signed --request POST --header 'content-type: application/json' --data-binary '@-' "$api/trips"

$delay = @{current_delay_mins = 26; last_feed_timestamp = [DateTime]::UtcNow.ToString('o')} | ConvertTo-Json -Compress
$delay | curl.exe @signed --request PATCH --header 'content-type: application/json' --data-binary '@-' "$api/trips/fog-demo-01/delay"

curl.exe @signed "$api/trips/fog-demo-01"
curl.exe @signed "$api/junctions/NDLS/alternatives"
```

The sample creates a `SAFE` trip with a 25-minute buffer. The 26-minute delay moves it to `LIKELY_MISSED` with a −1-minute buffer. Example services and schedules are illustrative.

### Trigger a poll and verify an alert

Run this after the subscription is confirmed and the preceding PowerShell variables are set. The demo uses the mock feed, so deploy with `ExternalFeedUrl` unset.

```powershell
$demo = $create | ConvertFrom-Json
$demo.trip_id = "fog-monitor-$([guid]::NewGuid().ToString('N'))"
$demo | Add-Member -NotePropertyName mock_feed -NotePropertyValue @{
    delay_mins = 10
    feed_timestamp_iso = [DateTime]::UtcNow.ToString('o')
    fog_severity = 'DENSE'
}
$demo | ConvertTo-Json -Depth 6 -Compress | curl.exe @signed --request POST --header 'content-type: application/json' --data-binary '@-' "$api/trips"
curl.exe @signed --request POST "$api/trips/poll-now"
curl.exe @signed --request POST "$api/trips/poll-now"
curl.exe @signed "$api/trips/$($demo.trip_id)"
```

The monitor changes this trip from `SAFE` to `AT_RISK` and records a `RISK_WORSENED` alert with a 15-minute buffer. A repeated poll records one `JITTER_SUPPRESSED` decision and sends no additional alert for that observation. The scheduled poll can process the observation before the manual poll runs. In `ap-south-1`, open the `MonitorTripsLambda` resource from the CloudFormation stack and view its CloudWatch logs for the poll outcomes. In EventBridge **Rules**, open the stack's monitor rule to see its five-minute schedule.

### Add junction alternatives

Store one item per uppercase junction code. The options are returned in their stored order. To add the example below, save it as `alternatives.json` and run the AWS CLI command with a principal allowed to write to the alternatives table. `put-item` replaces any existing item for the junction.

```json
{
  "junction_code": {"S": "NDLS"},
  "backup_options": {"L": [{"M": {
    "option_id": {"S": "example-bus-01"},
    "mode": {"S": "bus"},
    "service_no": {"S": "EXAMPLE-01"},
    "departure_iso": {"S": "2026-12-17T10:00:00+05:30"},
    "arrival_iso": {"S": "2026-12-17T14:30:00+05:30"},
    "reliability_note": {"S": "Example entry for development"}
  }}]}
}
```

```powershell
$alternatives = ($stack.Stacks[0].Outputs | Where-Object OutputKey -eq CorridorAlternativesTableName).OutputValue
aws dynamodb put-item --table-name $alternatives --item file://alternatives.json --region ap-south-1
```

## Run tests locally

The tests use `unittest` and stub DynamoDB calls. They need no deployed stack or AWS account credentials.

```powershell
python -m pip install boto3
$env:PYTHONPATH = 'src'
python -m unittest discover -s tests -v
```
