import csv
import json
import threading
from types import SimpleNamespace
from datetime import datetime, timezone

import jsonschema
import pytest

from simulator.export import validate_readings
from simulator.generators.sensor import ReplayDeduplicator, SensorSimulator
from simulator.generators.scenarios import SCENARIOS


def test_generate_normal_session_has_unique_ids_and_contract_payloads():
    simulator = SensorSimulator(
        device_id="SIM-DEVICE-001",
        seed=7,
        run_start=datetime(2026, 12, 18, 10, 30, tzinfo=timezone.utc),
    )
    sensors, references = simulator.generate_session(60, "normal")

    assert len(sensors) == len(set(row["reading_id"] for row in sensors)) == 60
    assert len(references) == len(set(row["reading_id"] for row in references)) == 60
    assert all(row["reading_id"].startswith("READING-SIM-DEVICE-001-") for row in sensors)
    validate_readings(sensors, "sensor_data.schema.json")
    validate_readings(references, "glucose_reference.schema.json")
    assert all("reference_glucose_mg_dl" not in row for row in sensors)


def test_all_scenarios_generate_in_contract_ranges():
    simulator = SensorSimulator(seed=3)
    for scenario in SCENARIOS:
        sensor, reference = simulator.generate_session(5, scenario)
        validate_readings(sensor, "sensor_data.schema.json")
        validate_readings(reference, "glucose_reference.schema.json")


def test_reference_join_is_exact_and_replay_is_idempotent():
    simulator = SensorSimulator(seed=11)
    sensor_rows, reference_rows = simulator.generate_session(3, "normal")
    assert {row["reading_id"] for row in sensor_rows} == {
        row["reading_id"] for row in reference_rows
    }

    deduplicator = ReplayDeduplicator()
    assert deduplicator.accept(sensor_rows[0]) == "accepted"
    assert deduplicator.accept(sensor_rows[0].copy()) == "duplicate"
    conflict = sensor_rows[0].copy()
    conflict["ppg_red"] = 0.1
    assert deduplicator.accept(conflict) == "conflict"


def test_exports_are_round_trippable(tmp_path):
    from simulator.export import export_csv, export_json

    simulator = SensorSimulator(seed=5)
    sensors, references = simulator.generate_session(4, "high")
    export_json(sensors, tmp_path / "sensor.json")
    export_csv(sensors, tmp_path / "sensor.csv")
    export_json(references, tmp_path / "reference.json")
    export_csv(references, tmp_path / "reference.csv")

    with (tmp_path / "sensor.json").open("r", encoding="utf-8") as handle:
        json_rows = json.load(handle)
    with (tmp_path / "sensor.csv").open("r", encoding="utf-8", newline="") as handle:
        csv_rows = list(csv.DictReader(handle))

    assert len(json_rows) == 4
    assert len(csv_rows) == 4


def test_mqtt_publisher_buffers_payload_when_disconnected():
    from simulator.mqtt_publisher import MQTTPublisher

    simulator = SensorSimulator(seed=17)
    reading = simulator.generate_reading("normal")
    publisher = MQTTPublisher(
        broker="localhost",
        port=1883,
        device_id="SIM-DEVICE-001",
        run_id="test-run",
    )

    assert publisher.publish_reading(reading) is False
    assert list(publisher.publish_buffer) == [reading]


def test_generation_is_temporally_smooth_and_deterministic():
    start = datetime(2026, 12, 18, 10, 30, tzinfo=timezone.utc)
    first = SensorSimulator(seed=42, run_start=start, interval_seconds=5)
    second = SensorSimulator(seed=42, run_start=start, interval_seconds=5)

    first_rows, _ = first.generate_session(20, "normal")
    second_rows, _ = second.generate_session(20, "normal")
    first_payloads = [
        {key: value for key, value in row.items() if key != "reading_id"}
        for row in first_rows
    ]
    second_payloads = [
        {key: value for key, value in row.items() if key != "reading_id"}
        for row in second_rows
    ]
    assert first_payloads == second_payloads

    sensor_rows = first_rows
    nir_values = [row["nir_intensity"] for row in sensor_rows]
    assert max(abs(a - b) for a, b in zip(nir_values, nir_values[1:])) < 0.08

    timestamps = [datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00")) for row in sensor_rows]
    intervals = [(b - a).total_seconds() for a, b in zip(timestamps, timestamps[1:])]
    assert intervals == [5.0] * 19


def test_optical_channels_remain_consistent():
    simulator = SensorSimulator(seed=123)
    rows, _ = simulator.generate_session(30, "normal")

    for row in rows:
        assert abs(row["ppg_red"] - row["nir_intensity"]) < 0.12
        assert abs(row["ppg_ir"] - row["nir_intensity"]) < 0.12


def test_signal_quality_reflects_motion_and_poor_contact():
    normal_simulator = SensorSimulator(seed=321)
    normal_rows, _ = normal_simulator.generate_session(20, "normal")

    motion_simulator = SensorSimulator(seed=321)
    motion_rows, _ = motion_simulator.generate_session(20, "motion_artifact")

    poor_contact_simulator = SensorSimulator(seed=321)
    poor_rows, _ = poor_contact_simulator.generate_session(20, "poor_contact")

    assert sum(row["signal_quality"] for row in normal_rows) / len(normal_rows) > 80
    assert sum(row["signal_quality"] for row in motion_rows) / len(motion_rows) < sum(
        row["signal_quality"] for row in normal_rows
    ) / len(normal_rows)
    assert sum(row["signal_quality"] for row in poor_rows) / len(poor_rows) < 60

    for rows in (normal_rows, motion_rows, poor_rows):
        assert all(isinstance(row["signal_quality"], int) for row in rows)
        assert all(0 <= row["signal_quality"] <= 100 for row in rows)


def test_reference_glucose_has_continuous_scenario_trajectories():
    first = SensorSimulator(seed=42)
    second = SensorSimulator(seed=42)

    first_sensors, first_references = first.generate_session(60, "drift")
    second_sensors, second_references = second.generate_session(60, "drift")

    first_sensor_payloads = [
        {key: value for key, value in row.items() if key != "reading_id"}
        for row in first_sensors
    ]
    second_sensor_payloads = [
        {key: value for key, value in row.items() if key != "reading_id"}
        for row in second_sensors
    ]
    assert first_sensor_payloads == second_sensor_payloads
    assert [
        row["reference_glucose_mg_dl"] for row in first_references
    ] == [
        row["reference_glucose_mg_dl"] for row in second_references
    ]
    assert all(
        40.0 <= row["reference_glucose_mg_dl"] <= 400.0
        for row in first_references
    )

    values = [row["reference_glucose_mg_dl"] for row in first_references]
    assert max(abs(a - b) for a, b in zip(values, values[1:])) < 8.0
    assert abs(values[-1] - values[0]) < 45.0


def test_glucose_scenarios_vary_and_sensor_payload_has_no_label_or_scenario():
    normal = SensorSimulator(seed=8)
    low = SensorSimulator(seed=8)
    high = SensorSimulator(seed=8)

    normal_sensors, normal_refs = normal.generate_session(30, "normal")
    low_sensors, low_refs = low.generate_session(30, "low")
    high_sensors, high_refs = high.generate_session(30, "high")

    normal_mean = sum(r["reference_glucose_mg_dl"] for r in normal_refs) / 30
    low_mean = sum(r["reference_glucose_mg_dl"] for r in low_refs) / 30
    high_mean = sum(r["reference_glucose_mg_dl"] for r in high_refs) / 30
    assert low_mean < normal_mean < high_mean

    for reading in normal_sensors + low_sensors + high_sensors:
        assert "reference_glucose_mg_dl" not in reading
        assert "glucose_source" not in reading
        assert "simulation_scenario" not in reading


def test_motion_artifact_recovers_and_poor_contact_transition_is_smooth():
    motion = SensorSimulator(seed=55)
    motion_rows, _ = motion.generate_session(40, "motion_artifact")

    motion_indices = []
    for index, row in enumerate(motion_rows):
        motion_magnitude = (
            row["motion_x"] ** 2
            + row["motion_y"] ** 2
            + (row["motion_z"] - 1.0) ** 2
        ) ** 0.5
        if motion_magnitude > 0.25:
            motion_indices.append(index)
    assert motion_indices
    assert motion_indices[-1] < len(motion_rows) - 1

    poor = SensorSimulator(seed=55)
    poor_rows, _ = poor.generate_session(40, "poor_contact")
    poor_pressures = [row["contact_pressure"] for row in poor_rows]
    assert min(poor_pressures) < 0.35
    assert max(poor_pressures) > 0.55
    assert max(
        abs(a - b) for a, b in zip(poor_pressures, poor_pressures[1:])
    ) < 0.25


def test_drift_changes_sensors_gradually_without_changing_glucose_as_a_sensor_jump():
    simulator = SensorSimulator(seed=71)
    rows, references = simulator.generate_session(60, "drift")

    nir_values = [row["nir_intensity"] for row in rows]
    glucose_values = [row["reference_glucose_mg_dl"] for row in references]
    assert max(abs(a - b) for a, b in zip(nir_values, nir_values[1:])) < 0.08
    assert max(abs(a - b) for a, b in zip(glucose_values, glucose_values[1:])) < 8.0
    assert nir_values[-1] > nir_values[0]
    assert abs(glucose_values[-1] - glucose_values[0]) < 25.0


def test_reading_ids_do_not_collide_between_runs_at_same_timestamp():
    start = datetime(2026, 12, 18, 10, 30, tzinfo=timezone.utc)
    first = SensorSimulator(seed=42, run_start=start)
    second = SensorSimulator(seed=42, run_start=start)

    first_rows, first_refs = first.generate_session(3, "normal")
    second_rows, second_refs = second.generate_session(3, "normal")

    first_ids = {row["reading_id"] for row in first_rows}
    second_ids = {row["reading_id"] for row in second_rows}
    assert first_ids.isdisjoint(second_ids)
    assert {row["reading_id"] for row in first_refs} == first_ids
    assert {row["reading_id"] for row in second_refs} == second_ids


def test_generate_reference_rejects_unknown_reading():
    simulator = SensorSimulator(seed=42)
    reading = simulator.generate_reading("normal", index=0)
    unknown = reading.copy()
    unknown["reading_id"] = "READING-SIM-DEVICE-001-UNKNOWN"

    try:
        simulator.generate_reference(unknown, "normal")
    except KeyError as error:
        assert "unknown reading" in str(error).lower()
    else:
        raise AssertionError("Expected unknown reading to raise KeyError")


def test_sequential_index_rejects_invalid_repeated_or_out_of_order_generation():
    simulator = SensorSimulator(seed=42)
    simulator.generate_reading("normal", index=0)

    for invalid_index in (True, -1, 0, 2, "1"):
        try:
            simulator.generate_reading("normal", index=invalid_index)
        except (TypeError, ValueError):
            pass
        else:
            raise AssertionError(f"Expected invalid index {invalid_index!r} to fail")


def test_scenario_change_resets_stateful_sensor_conditions():
    simulator = SensorSimulator(seed=42)
    motion_row = simulator.generate_reading("motion_artifact", index=0)
    normal_row = simulator.generate_reading("normal", index=1)

    assert abs(normal_row["motion_x"] - 0.0) < 0.5
    assert abs(normal_row["motion_z"] - 1.0) < 0.5
    assert motion_row["reading_id"] != normal_row["reading_id"]


def test_glucose_trajectories_are_bounded_by_scenario_ranges():
    for scenario, profile in SCENARIOS.items():
        simulator = SensorSimulator(seed=100)
        _, references = simulator.generate_session(120, scenario)
        glucose_values = [
            row["reference_glucose_mg_dl"] for row in references
        ]
        assert min(glucose_values) >= profile["glucose"]["min"]
        assert max(glucose_values) <= profile["glucose"]["max"]


def test_quality_starts_from_scenario_baseline_and_remains_bounded():
    normal = SensorSimulator(seed=202)
    normal_rows, _ = normal.generate_session(30, "normal")
    assert all(0 <= row["signal_quality"] <= 100 for row in normal_rows)
    assert max(row["signal_quality"] for row in normal_rows) <= 92


def test_mqtt_delivery_ack_tracks_broker_status():
    from simulator.mqtt_publisher import MQTTPublisher

    simulator = SensorSimulator(seed=17)
    reading = simulator.generate_reading("normal")
    publisher = MQTTPublisher(
        broker="localhost",
        port=1883,
        device_id="SIM-DEVICE-001",
        run_id="test-run",
    )
    publisher.connected = True
    publisher._inflight[123] = (reading.copy(), reading["reading_id"])
    publisher._delivery_status[reading["reading_id"]] = "broker_pending"

    publisher._on_publish(None, None, 123)
    assert publisher.get_delivery_status(reading["reading_id"]) == "broker_acknowledged"


def test_mqtt_buffer_overflow_drops_explicitly_and_in_order():
    from simulator.mqtt_publisher import MQTTPublisher

    simulator = SensorSimulator(seed=23)
    publisher = MQTTPublisher(
        broker="localhost",
        port=1883,
        device_id="SIM-DEVICE-001",
        run_id="test-run",
        publish_buffer_limit=3,
    )
    rows, _ = simulator.generate_session(5, "normal")
    for row in rows:
        assert publisher.publish_reading(row) is False

    assert publisher.dropped_message_count == 2
    buffered_ids = [
        row["reading_id"] for row in publisher.publish_buffer
    ]
    assert buffered_ids == [
        rows[index]["reading_id"] for index in range(2, 5)
    ]


def test_concurrent_buffer_operations_do_not_corrupt_payloads():
    from simulator.mqtt_publisher import MQTTPublisher

    simulator = SensorSimulator(seed=31)
    rows, _ = simulator.generate_session(20, "normal")
    publisher = MQTTPublisher(
        broker="localhost",
        port=1883,
        device_id="SIM-DEVICE-001",
        run_id="test-run",
        publish_buffer_limit=100,
    )

    threads = [
        threading.Thread(
            target=publisher.publish_reading,
            args=(row,),
        )
        for row in rows
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    buffered_ids = [row["reading_id"] for row in publisher.publish_buffer]
    assert len(buffered_ids) == len(set(buffered_ids)) == len(rows)


def test_mqtt_transient_failure_rebuffers_original_reading():
    from simulator.mqtt_publisher import MQTTPublisher

    simulator = SensorSimulator(seed=29)
    reading = simulator.generate_reading("normal")
    publisher = MQTTPublisher(
        broker="localhost",
        port=1883,
        device_id="SIM-DEVICE-001",
        run_id="test-run",
    )
    publisher.connected = True
    publisher.client.publish = lambda *args, **kwargs: SimpleNamespace(
        rc=-1,
        mid=1,
    )

    assert publisher.publish_reading(reading) is False
    assert list(publisher.publish_buffer) == [reading]
    assert publisher.get_delivery_status(reading["reading_id"]) == "buffered"


def test_mqtt_shutdown_preserves_unacknowledged_payload():
    from simulator.mqtt_publisher import MQTTPublisher

    simulator = SensorSimulator(seed=37)
    reading = simulator.generate_reading("normal")
    publisher = MQTTPublisher(
        broker="localhost",
        port=1883,
        device_id="SIM-DEVICE-001",
        run_id="test-run",
    )
    publisher.connected = True
    publisher._inflight[321] = (reading.copy(), reading["reading_id"])
    publisher._delivery_status[reading["reading_id"]] = "broker_pending"

    publisher.close(timeout=0.05)

    assert list(publisher.publish_buffer) == [reading]
    assert publisher.get_delivery_status(reading["reading_id"]) == "buffered"


def test_reproducible_run_id_and_join_keys():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    first = SensorSimulator(
        seed=20261219,
        run_start=start,
        interval_seconds=5,
        run_id="SESSION-NORMAL-01",
    )
    second = SensorSimulator(
        seed=20261219,
        run_start=start,
        interval_seconds=5,
        run_id="SESSION-NORMAL-01",
    )

    first_sensors, first_refs = first.generate_session(60, "normal")
    second_sensors, second_refs = second.generate_session(60, "normal")

    assert [row["reading_id"] for row in first_sensors] == [
        row["reading_id"] for row in second_sensors
    ]
    assert [row["reading_id"] for row in first_refs] == [
        row["reading_id"] for row in second_refs
    ]


def test_generated_sessions_have_exact_five_second_timestamps_and_one_to_one_join():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for scenario in SCENARIOS:
        simulator = SensorSimulator(
            seed=20261219,
            run_start=start,
            interval_seconds=5,
            run_id=f"SESSION-{scenario}",
        )
        sensors, references = simulator.generate_session(60, scenario)
        timestamps = [
            datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
            for row in sensors
        ]
        intervals = [
            (current - previous).total_seconds()
            for previous, current in zip(timestamps, timestamps[1:])
        ]
        assert intervals == [5.0] * 59
        assert [row["reading_id"] for row in sensors] == [
            row["reading_id"] for row in references
        ]
        assert all(40.0 <= row["reference_glucose_mg_dl"] <= 400.0 for row in references)
        assert all(isinstance(row["signal_quality"], int) for row in sensors)


def test_aws_iot_environment_configures_verified_mutual_tls(monkeypatch, tmp_path):
    import simulator.mqtt_publisher as mqtt_publisher

    class FakeClient:
        def __init__(self, **kwargs):
            self.init_kwargs = kwargs

        def tls_set(self, **kwargs):
            self.tls_kwargs = kwargs

        def tls_insecure_set(self, value):
            self.insecure = value

        def reconnect_delay_set(self, **kwargs):
            self.reconnect_kwargs = kwargs

    monkeypatch.setattr(mqtt_publisher.mqtt, "Client", FakeClient)
    certificate_paths = {
        "IOT_ROOT_CA_PATH": tmp_path / "ca.pem",
        "IOT_CERTIFICATE_PATH": tmp_path / "device.pem",
        "IOT_PRIVATE_KEY_PATH": tmp_path / "device.key",
    }
    for path in certificate_paths.values():
        path.write_text("test-only placeholder", encoding="utf-8")
    monkeypatch.setenv("IOT_ENDPOINT", "example-ats.iot.ap-south-1.amazonaws.com")
    monkeypatch.setenv("IOT_PORT", "8883")
    for name, path in certificate_paths.items():
        monkeypatch.setenv(name, str(path))

    publisher = mqtt_publisher.MQTTPublisher.from_environment(
        "SIM-DEVICE-001",
        "run-1",
        client_id="glucose-simulator-SIM-DEVICE-001-run-1",
        require_aws_iot=True,
    )

    assert publisher.broker == "example-ats.iot.ap-south-1.amazonaws.com"
    assert publisher.port == 8883
    assert publisher.client.init_kwargs["client_id"] == (
        "glucose-simulator-SIM-DEVICE-001-run-1"
    )
    assert publisher.client.tls_kwargs["ca_certs"] == str(
        certificate_paths["IOT_ROOT_CA_PATH"]
    )
    assert publisher.client.tls_kwargs["certfile"] == str(
        certificate_paths["IOT_CERTIFICATE_PATH"]
    )
    assert publisher.client.tls_kwargs["keyfile"] == str(
        certificate_paths["IOT_PRIVATE_KEY_PATH"]
    )
    assert publisher.client.tls_kwargs["cert_reqs"] == mqtt_publisher.ssl.CERT_REQUIRED
    assert publisher.client.insecure is False


@pytest.mark.parametrize(
    "client_id",
    [
        "other-device-run-1",
        "glucose-simulator-SIM-DEVICE-002-run-1",
        "glucose-simulator-SIM-DEVICE-001-",
        "glucose-simulator-SIM-DEVICE-001-run with space",
        "glucose-simulator-SIM-DEVICE-001-" + ("x" * 110),
    ],
)
def test_aws_iot_client_id_must_be_scoped_to_its_device(
    monkeypatch,
    tmp_path,
    client_id,
):
    import simulator.mqtt_publisher as mqtt_publisher

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def tls_set(self, **kwargs):
            pass

        def tls_insecure_set(self, value):
            pass

        def reconnect_delay_set(self, **kwargs):
            pass

    monkeypatch.setattr(mqtt_publisher.mqtt, "Client", FakeClient)
    paths = {
        "IOT_ROOT_CA_PATH": tmp_path / "ca.pem",
        "IOT_CERTIFICATE_PATH": tmp_path / "device.pem",
        "IOT_PRIVATE_KEY_PATH": tmp_path / "device.key",
    }
    for path in paths.values():
        path.write_text("test-only placeholder", encoding="utf-8")
    monkeypatch.setenv("IOT_ENDPOINT", "example-ats.iot.amazonaws.com")
    for name, path in paths.items():
        monkeypatch.setenv(name, str(path))

    with pytest.raises(mqtt_publisher.MQTTConfigurationError, match="client ID"):
        mqtt_publisher.MQTTPublisher.from_environment(
            "SIM-DEVICE-001",
            "run-1",
            client_id=client_id,
            require_aws_iot=True,
        )


@pytest.mark.parametrize("run_id", [None, "", "run with space"])
def test_aws_iot_rejects_invalid_run_ids(monkeypatch, run_id):
    from simulator.mqtt_publisher import (
        MQTTConfigurationError,
        MQTTPublisher,
    )

    monkeypatch.setenv("IOT_ENDPOINT", "example-ats.iot.amazonaws.com")
    monkeypatch.setenv("IOT_ROOT_CA_PATH", "ca.pem")
    monkeypatch.setenv("IOT_CERTIFICATE_PATH", "device.pem")
    monkeypatch.setenv("IOT_PRIVATE_KEY_PATH", "device.key")

    with pytest.raises(MQTTConfigurationError, match="run ID"):
        MQTTPublisher.from_environment(
            "SIM-DEVICE-001",
            run_id,
            require_aws_iot=True,
        )


def test_aws_iot_configuration_rejects_missing_or_invalid_values(monkeypatch):
    from simulator.mqtt_publisher import (
        MQTTConfigurationError,
        MQTTPublisher,
    )

    monkeypatch.delenv("IOT_ENDPOINT", raising=False)
    monkeypatch.delenv("IOT_ROOT_CA_PATH", raising=False)
    monkeypatch.delenv("IOT_CERTIFICATE_PATH", raising=False)
    monkeypatch.delenv("IOT_PRIVATE_KEY_PATH", raising=False)
    with pytest.raises(MQTTConfigurationError, match="requires endpoint"):
        MQTTPublisher.from_environment(
            "SIM-DEVICE-001",
            "run-1",
            require_aws_iot=True,
        )

    monkeypatch.setenv("IOT_ENDPOINT", "https://example.iot.amazonaws.com")
    monkeypatch.setenv("IOT_ROOT_CA_PATH", "ca.pem")
    monkeypatch.setenv("IOT_CERTIFICATE_PATH", "device.pem")
    monkeypatch.setenv("IOT_PRIVATE_KEY_PATH", "device.key")
    with pytest.raises(MQTTConfigurationError, match="without a URL scheme"):
        MQTTPublisher.from_environment(
            "SIM-DEVICE-001",
            "run-1",
            require_aws_iot=True,
        )

    monkeypatch.setenv("IOT_ENDPOINT", "example.iot.amazonaws.com")
    monkeypatch.setenv("IOT_PORT", "70000")
    with pytest.raises(MQTTConfigurationError, match="between 1 and 65535"):
        MQTTPublisher.from_environment(
            "SIM-DEVICE-001",
            "run-1",
            require_aws_iot=True,
        )


def test_mqtt_tls_setup_errors_do_not_expose_private_key_contents(
    monkeypatch,
    tmp_path,
    caplog,
):
    import simulator.mqtt_publisher as mqtt_publisher

    secret = "private-key-material-must-not-be-logged"

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        def tls_set(self, **kwargs):
            raise mqtt_publisher.ssl.SSLError(secret)

        def tls_insecure_set(self, value):
            raise AssertionError("TLS setup should fail first")

        def reconnect_delay_set(self, **kwargs):
            pass

    monkeypatch.setattr(mqtt_publisher.mqtt, "Client", FakeClient)
    paths = [tmp_path / "ca.pem", tmp_path / "cert.pem", tmp_path / "key.pem"]
    for path in paths:
        path.write_text("placeholder", encoding="utf-8")

    with pytest.raises(mqtt_publisher.MQTTConfigurationError) as caught:
        mqtt_publisher.MQTTPublisher(
            broker="example.iot.amazonaws.com",
            port=8883,
            device_id="SIM-DEVICE-001",
            run_id="run-1",
            ca_certificate_path=paths[0],
            certificate_path=paths[1],
            private_key_path=paths[2],
        )

    assert secret not in str(caught.value)
    assert secret not in caplog.text


def test_cli_keeps_local_mqtt_and_adds_aws_iot_options():
    from simulator.cli import build_parser

    parser = build_parser()
    local = parser.parse_args(["--mqtt", "--broker", "localhost"])
    aws = parser.parse_args(["--aws-iot", "--client-id", "sim-client"])

    assert local.mqtt is True
    assert local.aws_iot is False
    assert local.broker == "localhost"
    assert aws.aws_iot is True
    assert aws.client_id == "sim-client"
