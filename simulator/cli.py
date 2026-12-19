import argparse
from datetime import datetime, timezone
from pathlib import Path
import uuid

from .export import export_csv, export_json, validate_readings
from .generators.sensor import SensorSimulator
from .generators.scenarios import SCENARIOS


def build_parser():
    parser = argparse.ArgumentParser(
        description="Generate and optionally publish synthetic glucose sensor readings"
    )
    parser.add_argument("--count", type=int, default=12)
    parser.add_argument("--scenario", choices=sorted(SCENARIOS), default="normal")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--device-id", default="SIM-DEVICE-001")
    parser.add_argument("--interval", type=int, default=5)
    parser.add_argument("--output-dir", default="data/samples/generated")
    parser.add_argument(
        "--run-id",
        default=None,
        help="Stable run ID used for reproducible reading ID generation",
    )
    parser.add_argument("--broker")
    parser.add_argument("--port", type=int, default=1883)
    parser.add_argument("--mqtt", action="store_true")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.count < 1:
        raise SystemExit("--count must be at least 1")

    run_start = datetime.now(timezone.utc)
    simulator = SensorSimulator(
        device_id=args.device_id,
        seed=args.seed,
        run_start=run_start,
        interval_seconds=args.interval,
        run_id=args.run_id,
    )
    sensor_rows, reference_rows = simulator.generate_session(
        args.count, args.scenario
    )
    validate_readings(sensor_rows, "sensor_data.schema.json")
    validate_readings(reference_rows, "glucose_reference.schema.json")

    output_dir = Path(args.output_dir)
    export_json(sensor_rows, output_dir / "sensor_readings.json")
    export_csv(sensor_rows, output_dir / "sensor_readings.csv")
    export_json(reference_rows, output_dir / "glucose_reference.json")
    export_csv(reference_rows, output_dir / "glucose_reference.csv")

    print(
        f"Generated {args.count} validated {args.scenario} readings in "
        f"{output_dir}"
    )

    if args.mqtt:
        if not args.broker:
            raise SystemExit("--broker is required with --mqtt")
        from .mqtt_publisher import MQTTPublisher

        run_id = uuid.uuid4().hex[:12]
        publisher = MQTTPublisher(
            broker=args.broker,
            port=args.port,
            device_id=args.device_id,
            run_id=run_id,
        )
        publisher.connect()
        if not publisher.wait_for_connection(timeout=10.0):
            publisher.close(timeout=1.0)
            raise SystemExit(
                f"Could not connect to MQTT broker {args.broker}:{args.port}"
            )
        publisher.publish_session(sensor_rows, args.interval)
        publisher.close()

    return 0
