# AWS IoT ingestion Lambda (S3 and DynamoDB persistence stage)

## Proposed IoT Rule event mapping

Configure the IoT Rule to project the topic and the sensor JSON fields as
top-level Lambda event properties:

```sql
SELECT topic() AS topic, * FROM 'glucose/simulator/+/readings'
```

For example, the Lambda receives:

```json
{
  "topic": "glucose/simulator/SIM-DEVICE-001/readings",
  "reading_id": "READING-SIM-DEVICE-001-20261218T103000Z-000001",
  "device_id": "SIM-DEVICE-001",
  "timestamp": "2026-12-18T10:30:00Z",
  "nir_intensity": 0.72,
  "ppg_red": 0.68,
  "ppg_ir": 0.74,
  "temperature_c": 33.2,
  "motion_x": 0.02,
  "motion_y": -0.01,
  "motion_z": 1.01,
  "contact_pressure": 0.83,
  "signal_quality": 92
}
```

This mapping is a proposed integration decision. It is not inferred from
`data/samples/mqtt_reading.json`, whose `topic`/`qos`/`payload` wrapper is only
a sample format, not a defined AWS Lambda event.

## Handler behavior

Set the Lambda handler to `cloud.lambda_handler.handler` when packaging from
the repository root with the `cloud/` package and `contracts/` directory
included. The handler validates the event using
`contracts/sensor_data.schema.json` with JSON Schema Draft 2020-12 and a
format checker, then canonicalizes the validated timestamp before persistence.
The sensor payload is otherwise unchanged. It returns a `persisted` status
only after both the S3 object and DynamoDB item are created or verified as
identical replays and the reading-window query completes. Validation errors
raise `IngestionValidationError`; configuration and storage errors propagate
separately. Success does not claim that ML inference, prediction storage, or
the complete ingestion pipeline has completed. The returned `ready_windows`
are validated ML-input-shaped data; the Lambda does not invoke or persist
model predictions.

The topic must match `glucose/simulator/<device_id>/readings`, and its device
segment must equal the validated payload `device_id`. The sensor payload must
contain exactly the schema fields. Timestamps must be valid date-times whose
offset denotes UTC (`Z` or a zero offset); a nonzero offset and RFC 3339
unknown offset `-00:00` are rejected. Persisted timestamps use
`YYYY-MM-DDTHH:MM:SS.ffffffZ`; fractional digits beyond the sixth are accepted
only when they are all zero.

The schema's ID pattern and bounds are used unchanged. The handler does not
enforce a more specific ID-generation format.

## S3 behavior

Set the bucket through the `S3_BUCKET_NAME` environment variable or pass an
explicit `bucket_name` in local tests. There is no bucket default. The S3
module accepts a client injection; when omitted, it creates a boto3 S3 client
using the runtime's normal AWS credential provider chain.

The object key follows the storage contract and uses the canonical timestamp:

```text
sensor-history/year=YYYY/month=MM/day=DD/device=<device_id>/<timestamp>/<reading_id>.json
```

Conditional `PutObject` (`IfNoneMatch="*"`) prevents overwriting an existing
key. If S3 reports that the key already exists, the module reads that object:
identical canonical sensor JSON returns `replayed`; different or malformed
content raises `IngestionConflictError`. Other S3 failures propagate so the
invoker can retry. If a put succeeded but its response was lost, retrying the
same event is safe: the conditional put finds the existing object and verifies
its content.

## DynamoDB behavior

The adapter uses the existing `GlucoseOperational` table by default. Set
`DYNAMODB_TABLE_NAME` to select another pre-existing table with the same
`PK` and `SK` key schema. The code does not create tables or indexes. A table
resource can be injected for tests; otherwise the Lambda runtime creates one
through boto3.

Reading keys follow the storage contract exactly:

```text
PK = DEVICE#<device_id>
SK = READING#<timestamp>#<reading_id>
```

The timestamp in the key and item is always `YYYY-MM-DDTHH:MM:SS.ffffffZ`.
The item contains those keys, every validated sensor attribute,
`ingestion_status = "stored"`, and `ttl` as Unix epoch seconds 30 days after
ingestion. The storage adapter does not configure table TTL; the SAM template
enables TTL on `ttl`, while externally managed tables must enable it
separately. Writes use a conditional
`PutItem` that requires the key not to exist. On a
`ConditionalCheckFailedException`, the adapter performs a strongly consistent
read. Matching keys and sensor attributes return `replayed`; mismatches raise
`DynamoDBIngestionConflictError`. TTL and ingestion status are not used to
decide whether the sensor content is identical. Other write/read failures
propagate without automatic retries.

The Lambda sequence is validation -> S3 conditional write/replay verification
-> DynamoDB conditional write/replay verification. A DynamoDB failure after an
S3 success propagates. Retrying the event verifies the S3 replay and then
retries DynamoDB without overwriting either record.

## Remaining implementation choices

- The bucket configuration variable is named `S3_BUCKET_NAME`; the bucket
  name itself remains deployment configuration and is not hardcoded.
- The stored body contains only the validated sensor payload, serialized as
  UTF-8 readable JSON with sorted keys, indentation, and a final newline.
  Its timestamp uses the canonical representation above; no ingestion
  metadata is stored.
- Duplicate comparison parses JSON and compares deterministic sorted,
  compact JSON bytes. Object key order and whitespace do not matter; numeric
  values are normalized by the JSON parser before comparison.
- S3 identity is the full object key, including device, timestamp, and
  reading ID. DynamoDB identity is its contract PK/SK, also including
  timestamp. Neither store currently enforces reading-ID uniqueness across
  different timestamps.
- The storage adapters do not retry failed service calls automatically. The
  SAM template configures asynchronous Lambda retry and failure queues.
- DynamoDB defaults to table `GlucoseOperational`, with
  `DYNAMODB_TABLE_NAME` as an override; the table must already exist with the
  contract's key schema.
- Sensor floats are converted to `Decimal` for boto3 DynamoDB resource
  compatibility. Duplicate comparison checks keys and all sensor attributes,
  while ignoring TTL and ingestion status.
- On a failure between S3 and DynamoDB, S3 is not rolled back; a later
  invocation replays S3 and attempts DynamoDB again.

## Contract and deployment decisions still to confirm

- Confirm the IoT Rule SQL and whether Lambda receives this flattened mapping
  or a different explicitly agreed envelope.
- Supply a globally unique bucket name at deployment; it is deliberately not
  selected in source or the SAM template.
- S3 objects currently contain only the validated sensor payload. Confirm
  whether future ingestion metadata is allowed before changing that behavior.
- Duplicate comparison currently uses parsed JSON with sorted compact
  serialization. Confirm that canonicalization if interoperability with
  another writer is introduced.
- Resolve whether reading-ID uniqueness is global or scoped to
  `(device_id, reading_id)`; current storage keys include timestamp and do not
  independently enforce a global ID index.
- The infrastructure currently configures two Lambda async retries, six-hour
  maximum event age, and 14-day failure-queue retention. Confirm these
  operational defaults, redrive ownership, and alert routing.
- The implementation recovers from S3-success/DynamoDB-failure by verifying
  the S3 replay and retrying DynamoDB. Confirm this meets deployment
  operational expectations.
- The flat sensor fields and `signal_quality` attribute are used as the
  DynamoDB reading layout; confirm `signal_quality` is the agreed quality
  score attribute.

No AWS resources, credentials, or storage clients are hardcoded here.

## Phase 1 AWS infrastructure and deployment

`cloud/template.yaml` is an AWS SAM/CloudFormation template. It creates:

- The existing `GlucoseOperational` table with the contract's `PK`/`SK`
  schema, on-demand billing, encryption at rest, and TTL enabled on `ttl`.
- An S3 history bucket whose globally unique name is a required deployment
  parameter. The bucket blocks public access, uses S3-managed encryption, and
  denies insecure transport. The bucket and table are retained when the stack
  is deleted so that cleanup cannot silently erase sensor data.
- The ingestion Lambda, its least-privilege S3/DynamoDB/logging permissions,
  a JSON CloudWatch log group, and a basic Lambda-error alarm.
- An AWS IoT ATS data endpoint, the `glucose/simulator/+/readings` IoT Rule,
  a Lambda invoke permission scoped to that rule, and an IoT policy limited to
  simulator publish topics.
- Separate encrypted SQS queues for IoT Rule action failures and Lambda
  asynchronous invocation failures, with queue-depth alarms.

The function uses Python 3.12. `cloud/build_package.py` builds a minimal
function source tree containing only the runtime modules and sensor/ML input
schemas. SAM installs `cloud/lambda-requirements.txt` into the package using
its Python build method. Build from the repository root:

```powershell
python cloud/build_package.py
sam validate --lint --template-file cloud/template.yaml
sam build --use-container --template-file cloud/template.yaml
sam deploy --guided --resolve-s3 --template-file .aws-sam/build/template.yaml
```

Provide a globally unique `HistoricalBucketName` when prompted. The SAM
deployment artifact bucket created/resolved by `--resolve-s3` is separate
from the historical sensor bucket. Review the change set and IAM/resource
prompts before confirming deployment. The template creates no IoT thing or
device certificate; those are per-device credentials and are intentionally
managed separately. After deployment, record the stack outputs for the IoT
endpoint, publish policy, function, bucket, table, and failure queues.

For each simulator, create and activate a device certificate and private key
in AWS IoT Core, attach the stack's `SimulatorPublishPolicyName` policy, and
download the Amazon Root CA certificate through an approved AWS source. Keep
the private key local and unreadable to other users; never commit or paste
certificate/private-key contents. Configure the simulator environment (for
example in PowerShell) with the endpoint and local file paths:

```powershell
$env:IOT_ENDPOINT = "<IoTDataEndpoint stack output>"
$env:IOT_PORT = "8883"
$env:IOT_CLIENT_ID = "glucose-simulator-SIM-DEVICE-001-local"
$env:IOT_ROOT_CA_PATH = "C:\path\to\AmazonRootCA1.pem"
$env:IOT_CERTIFICATE_PATH = "C:\path\to\device-certificate.pem.crt"
$env:IOT_PRIVATE_KEY_PATH = "C:\path\to\device-private.pem.key"
python -m simulator --count 60 --device-id SIM-DEVICE-001 --aws-iot
```

The publisher requires all four AWS settings, verifies certificate files
exist, uses certificate-verified mutual TLS on port 8883 by default, sets
`retain=false` and QoS 1, and does not log credential contents. Existing
`--mqtt --broker <local-host>` publishing remains available without TLS
credentials. The simulator policy permits connect IDs beginning
`glucose-simulator-` and publish to the simulator topic namespace; use a
device-specific policy if the deployment requires narrower topic isolation.

The Lambda environment receives `S3_BUCKET_NAME` and
`DYNAMODB_TABLE_NAME` from resource references, not source constants. The
deployed IoT Rule projects `topic()` plus top-level sensor fields using the
mapping already described above. The existing validator rejects topic/device
mismatches, invalid schemas, and non-UTC timestamps before persistence.

### Retry and failure behavior

The IoT Rule Lambda action invokes the function asynchronously. The template
configures Lambda asynchronous invocation for up to two retries and a maximum
event age of six hours, then sends a failure-destination record to
`LambdaFailureQueue`. This destination is not the original bare sensor event;
inspect its `requestPayload` before an explicitly authorized redrive. The
IoT Rule's separate `ErrorAction` sends action/invocation failures to
`IoTRuleFailureQueue`. A successful asynchronous invoke acknowledgement does
not mean the function or storage writes succeeded. Queue-depth alarms surface
items requiring review; no automatic SQS consumer/redrive is created.

Validation errors also fail the Lambda invocation and can therefore consume
the configured retries before reaching the failure destination. The current
setup intentionally favors a single uniform retry path over silently
acknowledging invalid payloads. Storage retries are safe because S3 and
DynamoDB use conditional creation and verify identical records on replay.
If S3 succeeds but DynamoDB fails, the invocation fails; a later attempt
verifies the S3 object and then retries DynamoDB. If persistence succeeds but
the later window query fails, the invocation also fails and a retry replays
both stored records before querying again.

### Reading-window orchestration

After both stores report successful creation or verified replay, the handler
queries only that device's existing `DEVICE#<device_id>` partition and a
canonical sort-key range extending 295 seconds on each side of the triggering
reading. The consistent, paginated query supports the maximum possible
60-reading span. The independent `cloud/window_orchestration.py` component
revalidates each stored reading and key, rejects invalid/conflicting records,
deduplicates identical reading IDs, sorts by canonical UTC timestamp, and
builds only exact 60-reading windows with consecutive five-second intervals.
It does not pad, skip invalid readings, cross device boundaries, invoke the
ML model, or persist predictions.

Windows use a deterministic ID derived from device ID and ordered reading IDs.
Retries therefore reproduce the same logical window ID, but there is no
durable window ledger in the current storage contract; a downstream inference
consumer must be idempotent on `window_id`. Late/out-of-order readings are
reconsidered from DynamoDB and can make previously incomplete windows
available. The Lambda returns ready windows for local integration/testing;
the IoT Rule's asynchronous Lambda action does not route return values to a
downstream consumer. Connecting those windows to Member 2's inference
interface is a later integration step, not inference implemented here.

### Controlled verification procedure

Run local mocked tests first; unit tests do not contact AWS:

```powershell
python -m pytest cloud/ -q
python -m pytest tests/ -q
python -m py_compile cloud/build_package.py cloud/ingestion.py cloud/lambda_handler.py cloud/s3_storage.py cloud/dynamodb_storage.py cloud/window_orchestration.py simulator/mqtt_publisher.py simulator/cli.py
git diff --check
```

For an explicitly approved, isolated staging stack and test device:

1. Publish one schema-valid sensor reading and confirm the Lambda log reports
   persistence only after both S3 and DynamoDB succeed. Confirm the S3 body
   and `READING#...` sort key contain the same canonical timestamp.
2. Publish a schema-invalid reading and a separate valid reading whose topic
   device differs from payload `device_id`. Confirm neither reaches storage
   and inspect the Lambda logs/failure queue.
3. Replay an identical reading ID and payload. Confirm one S3 object and one
   DynamoDB record remain and both stores classify the replay as identical.
4. Reuse an existing ID with a changed sensor attribute. Confirm the
   conditional persistence path reports a conflict and does not overwrite.
5. To test failures, use only a disposable staging stack: temporarily deny
   the Lambda role's S3 `PutObject`, publish a reading, observe failed
   asynchronous attempts and the failure destination, then restore the
   permission. Repeat by temporarily denying DynamoDB `PutItem` after S3 is
   confirmed, restore it, and verify a retry completes without an S3
   duplicate. Remove temporary denies immediately after each test.
6. Publish 60 valid readings at five-second intervals. Confirm no window is
   available before the 60th valid record and the first exact window is
   generated after the 60th. Deliver one reading late/out of order in a
   separate run and verify the resulting window is chronological and has
   exactly 60 unique IDs.
7. Inspect CloudWatch alarms and both SQS queues; manually review and
   redrive only the corrected test events.

Do not perform failure injection against production resources. SAM CLI,
AWS CLI, Docker, deployment permissions, and live AWS verification are
required for these deployment steps; none is run by the local test suite.

### Provisional deployment choices and remaining decisions

- The bucket name is a required `HistoricalBucketName` deployment parameter;
  the template does not invent a globally unique name.
- The IoT Rule SQL uses the flattened event shape proposed in this README;
  confirm it against the deployed AWS IoT Rule behavior before production.
- The publish policy's wildcard device/topic scope supports multiple simulator
  devices. Narrow it to per-device policy resources if required by the
  deployment threat model.
- The template uses S3-managed and DynamoDB-managed encryption keys and
  SQS-managed encryption. Decide whether customer-managed KMS keys and key
  lifecycle controls are required.
- Retry limits are provisionally two Lambda retries, six-hour maximum event
  age, and 14-day SQS retention. Confirm operational limits, alert routing,
  queue redrive ownership, and replay procedures.
- The DynamoDB table is retained on stack deletion, as is the S3 bucket.
  Confirm retention and manual data-removal requirements before cleanup.
- Window IDs are deterministic, but the contract has no durable window
  checkpoint or downstream delivery protocol. Confirm how the future
  inference consumer receives and deduplicates windows.

### Cleanup

After stopping simulator publishers, review and preserve required logs and
failure-queue messages, then delete the SAM stack with
`sam delete --stack-name <stack-name>`. The S3 bucket and DynamoDB table use
`DeletionPolicy: Retain`; they remain after stack deletion. Empty and delete
them manually only after explicit data-retention approval. Remove any
certificate policy attachments and deactivate/delete test certificates
through AWS IoT Core. The SAM deployment artifact bucket may also remain and
must be reviewed separately.
