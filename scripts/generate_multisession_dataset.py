import csv
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from simulator import GENERATOR_VERSION
from simulator.export import export_csv, export_json, validate_readings
from simulator.generators.scenarios import SCENARIOS
from simulator.generators.sensor import SensorSimulator


SCENARIO_NAMES = [
    "normal",
    "high",
    "low",
    "motion_artifact",
    "poor_contact",
    "drift",
]
INTERVAL_SECONDS = 5
BASE_SEED = 20261219
BASE_START = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)


def utc_iso(value):
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def export_csv_file(rows, output_path):
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        raise ValueError("Cannot export an empty CSV dataset")
    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def generate_dataset(name, readings_per_session, replicas_per_scenario):
    output_dir = ROOT / "data" / name
    output_dir.mkdir(parents=True, exist_ok=True)

    all_sensors = []
    all_references = []
    session_manifest = []
    reading_manifest = {}
    session_number = 0

    for scenario in SCENARIO_NAMES:
        for replica in range(1, replicas_per_scenario + 1):
            session_number += 1
            session_id = f"SESSION-{scenario.upper()}-{replica:02d}"
            run_id = f"{name}-{session_id}"
            seed = BASE_SEED + session_number * 100
            start = BASE_START + timedelta(seconds=(session_number - 1) * 1800)

            simulator = SensorSimulator(
                device_id="SIM-DEVICE-001",
                seed=seed,
                run_start=start,
                interval_seconds=INTERVAL_SECONDS,
                run_id=run_id,
            )
            sensor_rows, reference_rows = simulator.generate_session(
                readings_per_session,
                scenario,
            )
            validate_readings(sensor_rows, "sensor_data.schema.json")
            validate_readings(reference_rows, "glucose_reference.schema.json")

            sensor_ids = [row["reading_id"] for row in sensor_rows]
            reference_ids = [row["reading_id"] for row in reference_rows]
            if len(sensor_ids) != len(set(sensor_ids)):
                raise RuntimeError(f"Duplicate sensor reading IDs in {session_id}")
            if sensor_ids != reference_ids:
                raise RuntimeError(f"Sensor/reference join mismatch in {session_id}")

            sensor_file = f"{session_id}/sensor_readings.json"
            reference_file = f"{session_id}/glucose_reference.json"
            export_json(sensor_rows, output_dir / sensor_file)
            export_csv_file(sensor_rows, output_dir / f"{session_id}/sensor_readings.csv")
            export_json(reference_rows, output_dir / reference_file)
            export_csv_file(reference_rows, output_dir / f"{session_id}/glucose_reference.csv")

            for reading_id in sensor_ids:
                reading_manifest[reading_id] = {
                    "session_id": session_id,
                    "scenario": scenario,
                }

            all_sensors.extend(sensor_rows)
            all_references.extend(reference_rows)
            session_manifest.append({
                "session_id": session_id,
                "scenario": scenario,
                "device_id": "SIM-DEVICE-001",
                "run_id": run_id,
                "seed": seed,
                "generator_version": GENERATOR_VERSION,
                "sampling_interval_seconds": INTERVAL_SECONDS,
                "reading_count": readings_per_session,
                "start_timestamp": utc_iso(start),
                "end_timestamp": utc_iso(
                    start + timedelta(seconds=(readings_per_session - 1) * INTERVAL_SECONDS)
                ),
                "gaps_injected": False,
                "sensor_file": sensor_file,
                "reference_file": reference_file,
                "reading_ids": sensor_ids,
            })

    if len(all_sensors) != len(set(row["reading_id"] for row in all_sensors)):
        raise RuntimeError("Duplicate reading IDs across the complete dataset")
    if [row["reading_id"] for row in all_sensors] != [
        row["reading_id"] for row in all_references
    ]:
        raise RuntimeError("Combined sensor/reference reading IDs are not one-to-one")

    export_json(all_sensors, output_dir / "sensor_readings.json")
    export_csv_file(all_sensors, output_dir / "sensor_readings.csv")
    export_json(all_references, output_dir / "glucose_reference.json")
    export_csv_file(all_references, output_dir / "glucose_reference.csv")

    metadata = {
        "dataset": name,
        "generator_version": GENERATOR_VERSION,
        "base_seed": BASE_SEED,
        "base_start_timestamp": utc_iso(BASE_START),
        "sampling_interval_seconds": INTERVAL_SECONDS,
        "gaps_injected": False,
        "session_count": len(session_manifest),
        "reading_count": len(all_sensors),
        "scenarios": SCENARIO_NAMES,
        "sensor_schema": "contracts/sensor_data.schema.json",
        "reference_schema": "contracts/glucose_reference.schema.json",
        "sensor_payload_has_reference_glucose": False,
        "synthetic_reference_disclaimer": (
            "All reference glucose values are synthetic labels, not clinical "
            "measurements or real-world glucose estimates."
        ),
    }
    export_json(metadata, output_dir / "dataset_metadata.json")
    export_json(session_manifest, output_dir / "session_manifest.json")
    export_json(reading_manifest, output_dir / "reading_session_manifest.json")
    return metadata, session_manifest


def main():
    dev_metadata, dev_sessions = generate_dataset(
        "multi_session_dev",
        readings_per_session=60,
        replicas_per_scenario=1,
    )
    full_metadata, full_sessions = generate_dataset(
        "multi_session_full",
        readings_per_session=300,
        replicas_per_scenario=3,
    )
    print(
        "Generated "
        f"{dev_metadata['session_count']} dev sessions / "
        f"{dev_metadata['reading_count']} readings and "
        f"{full_metadata['session_count']} full sessions / "
        f"{full_metadata['reading_count']} readings"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
