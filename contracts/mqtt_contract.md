# MQTT Contract

## Topic

```text
glucose/simulator/<device_id>/readings
```

Example: `glucose/simulator/SIM-DEVICE-001/readings`.

## Payload

Use `contracts/sensor_data.schema.json`. The payload must contain only sensor-reading fields and no synthetic reference glucose label.

Every reading includes `reading_id`, for example `READING-001`. Member 1 generates it before publishing, using a collision-resistant process for one simulator run, such as `<device_id>:<UTC timestamp>:<sequence>` transformed to a stable uppercase identifier such as `READING-SIM-DEVICE-001-20261218T103000Z-000001`. The same ID is reused when the reading is stored and, only offline, joined to its reference label.

`reading_id` is globally unique across devices and timestamps. Lambda storage
must treat a repeated ID with the identical canonical sensor payload as an
idempotent replay and any different payload, device, or timestamp as an
ingestion conflict.

## Delivery

- QoS: 1 for reliable delivery.
- Publishing frequency: one reading every 5 seconds for normal streaming; publishers may send a slower cadence explicitly in configuration.
- Retain: false.
- Timestamp: UTC ISO-8601.
- Client ID: `glucose-simulator-<device_id>-<run_id>`.
- For AWS IoT Core, the client ID must use the connected Thing's device ID
  and a non-empty run ID; clients may not override it to impersonate another
  device. The device certificate must be attached to a Thing whose
  `ThingName` exactly equals `<device_id>`.

## AWS bridge

AWS IoT Core receives the MQTT payload and forwards it through an authorized
IoT Rule to the ingestion Lambda. The Lambda validates the schema, writes the
global reading-ID claim and history record to S3, stores the operational
reading in DynamoDB, and sends any validated completed window to the durable
window queue.
The AWS IoT policy scopes `iot:Connect` and `iot:Publish` to the attached
Thing: a certificate for one Thing may publish only to
`glucose/simulator/<ThingName>/readings`. No wildcard device-topic publishing
is allowed. Local brokers do not require AWS certificates or this Thing
provisioning.

## Failure behavior

- Reconnect with exponential backoff and a maximum delay of 60 seconds.
- Configure a bounded publish retry buffer; log dropped messages after the buffer limit.
- Retry transient AWS/MQTT failures but make duplicate handling idempotent with `reading_id`; `device_id + timestamp` is a fallback consistency check only.
- Return publish and validation errors locally; never fail silently.
- Do not publish real patient or personally identifiable data.

