# MQTT Contract

## Topic

```text
glucose/simulator/<device_id>/readings
```

Example: `glucose/simulator/SIM-DEVICE-001/readings`.

## Payload

Use `contracts/sensor_data.schema.json`. The payload must contain only sensor-reading fields and no synthetic reference glucose label.

Every reading includes `reading_id`, for example `READING-001`. Member 1 generates it before publishing, using a collision-resistant process for one simulator run, such as `<device_id>:<UTC timestamp>:<sequence>` transformed to a stable uppercase identifier such as `READING-SIM-DEVICE-001-20261218T103000Z-000001`. The same ID is reused when the reading is stored and, only offline, joined to its reference label.

For duplicate detection, validate on `(device_id, reading_id)` or, for replay safety, require `reading_id` to be unique globally within the simulator dataset. Lambda storage and DynamoDB consumers must treat a repeated `reading_id` with the same payload as an idempotent replay and a conflicting payload as an ingestion error.

## Delivery

- QoS: 1 for reliable delivery.
- Publishing frequency: one reading every 5 seconds for normal streaming; publishers may send a slower cadence explicitly in configuration.
- Retain: false.
- Timestamp: UTC ISO-8601.
- Client ID: `glucose-simulator-<device_id>-<run_id>`.

## AWS bridge

AWS IoT Core receives the MQTT payload and forwards it through an authorized IoT Rule to the ingestion Lambda. The Lambda validates the schema, writes raw/history records to S3, and updates latest state in DynamoDB.

## Failure behavior

- Reconnect with exponential backoff and a maximum delay of 60 seconds.
- Configure a bounded publish retry buffer; log dropped messages after the buffer limit.
- Retry transient AWS/MQTT failures but make duplicate handling idempotent with `reading_id`; `device_id + timestamp` is a fallback consistency check only.
- Return publish and validation errors locally; never fail silently.
- Do not publish real patient or personally identifiable data.

