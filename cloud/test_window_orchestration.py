import copy
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from cloud.dynamodb_storage import build_dynamodb_keys
from cloud.ingestion import validate_iot_event
from cloud.window_orchestration import (
    ReadingConflictError,
    WindowOrchestrationError,
    build_windows,
    orchestrate_windows_for_reading,
    query_readings_for_window,
)


FEATURES = (
    "nir_intensity",
    "ppg_red",
    "ppg_ir",
    "temperature_c",
    "motion_x",
    "motion_y",
    "motion_z",
    "contact_pressure",
    "signal_quality",
)


def make_reading(index, *, device_id="SIM-DEVICE-001", timestamp=None):
    base = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
    reading_timestamp = timestamp or (
        base + timedelta(seconds=index * 5)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    event = {
        "topic": f"glucose/simulator/{device_id}/readings",
        "reading_id": (
            f"READING-{device_id}-20261220T100000Z-{index + 1:06d}"
        ),
        "device_id": device_id,
        "timestamp": reading_timestamp,
        "nir_intensity": 0.72,
        "ppg_red": 0.68,
        "ppg_ir": 0.74,
        "temperature_c": 33.2,
        "motion_x": 0.02,
        "motion_y": -0.01,
        "motion_z": 1.01,
        "contact_pressure": 0.83,
        "signal_quality": 92,
    }
    return validate_iot_event(event)


def stored_record(reading):
    return {
        **build_dynamodb_keys(reading),
        **{
            key: Decimal(str(value)) if isinstance(value, float) else value
            for key, value in reading.items()
        },
        "ttl": 1_900_000_000,
        "ingestion_status": "stored",
    }


class FakeQueryTable:
    def __init__(self, items, *, page_size=None, failure=None):
        self.items = items
        self.page_size = page_size
        self.failure = failure
        self.requests = []

    def query(self, **kwargs):
        self.requests.append(copy.deepcopy(kwargs))
        if self.failure is not None:
            raise self.failure

        values = kwargs["ExpressionAttributeValues"]
        selected = [
            item
            for item in self.items
            if item["PK"] == values[":pk"]
            and values[":start"] <= item["SK"] <= values[":end"]
        ]
        start = 0
        exclusive_start = kwargs.get("ExclusiveStartKey")
        if exclusive_start:
            matching = next(
                (
                    index
                    for index, item in enumerate(selected)
                    if item["PK"] == exclusive_start["PK"]
                    and item["SK"] == exclusive_start["SK"]
                ),
                None,
            )
            if matching is None:
                raise AssertionError("unexpected pagination key")
            start = matching + 1

        page_end = (
            len(selected)
            if self.page_size is None
            else min(start + self.page_size, len(selected))
        )
        if "Limit" in kwargs:
            page_end = min(page_end, start + kwargs["Limit"])
        response = {"Items": selected[start:page_end]}
        if page_end < len(selected):
            last_item = selected[page_end - 1]
            response["LastEvaluatedKey"] = {
                "PK": last_item["PK"],
                "SK": last_item["SK"],
            }
        return response


def test_builds_exact_contract_window_from_chronologically_sorted_readings():
    readings = [make_reading(index) for index in range(60)]
    records = [stored_record(reading) for reading in reversed(readings)]

    windows = build_windows(records)

    assert len(windows) == 1
    window = windows[0]
    assert window["window_start"] == "2026-12-20T10:00:00.000000Z"
    assert window["window_end"] == "2026-12-20T10:04:55.000000Z"
    assert window["sampling_interval_seconds"] == 5
    assert window["reading_ids"] == [
        reading["reading_id"] for reading in readings
    ]
    assert len(set(window["reading_ids"])) == 60
    assert len(window["features"]) == 60
    assert tuple(window["features"][0]) == FEATURES
    assert "reference_glucose_mg_dl" not in window["features"][0]


def test_uses_one_reading_stride_for_rolling_windows():
    records = [stored_record(make_reading(index)) for index in range(61)]

    windows = build_windows(records)

    assert len(windows) == 2
    assert windows[0]["reading_ids"][1:] == windows[1]["reading_ids"][:-1]
    assert windows[0]["window_id"] != windows[1]["window_id"]


def test_trigger_cannot_emit_window_ending_after_trigger_timestamp():
    readings = [make_reading(index) for index in range(61)]
    records = [stored_record(reading) for reading in readings]
    trigger = readings[30]

    windows = build_windows(
        records,
        device_id=trigger["device_id"],
        containing_reading_id=trigger["reading_id"],
        trigger_timestamp=trigger["timestamp"],
    )

    assert windows == []


def test_trigger_accepts_window_ending_exactly_at_trigger_timestamp():
    readings = [make_reading(index) for index in range(61)]
    records = [stored_record(reading) for reading in readings]
    trigger = readings[60]

    windows = build_windows(
        records,
        device_id=trigger["device_id"],
        containing_reading_id=trigger["reading_id"],
        trigger_timestamp=trigger["timestamp"],
    )

    assert len(windows) == 1
    assert windows[0]["window_end"] == trigger["timestamp"]


def test_delayed_event_emits_only_windows_ending_at_or_before_trigger():
    readings = [make_reading(index) for index in range(62)]
    records = [stored_record(reading) for reading in readings]
    trigger = readings[59]

    windows = build_windows(
        records,
        device_id=trigger["device_id"],
        containing_reading_id=trigger["reading_id"],
        trigger_timestamp=trigger["timestamp"],
    )

    assert len(windows) == 1
    assert windows[0]["window_end"] == trigger["timestamp"]
    assert all(
        datetime.fromisoformat(window["window_end"].replace("Z", "+00:00"))
        <= datetime.fromisoformat(trigger["timestamp"].replace("Z", "+00:00"))
        for window in windows
    )


def test_triggered_window_retries_are_deterministic():
    readings = [make_reading(index) for index in range(61)]
    records = [stored_record(reading) for reading in readings]
    trigger = readings[60]
    kwargs = {
        "device_id": trigger["device_id"],
        "containing_reading_id": trigger["reading_id"],
        "trigger_timestamp": trigger["timestamp"],
    }

    first = build_windows(records, **kwargs)
    retried = build_windows(copy.deepcopy(records), **kwargs)

    assert first == retried


def test_incomplete_or_gapped_readings_do_not_produce_padded_windows():
    incomplete = [
        stored_record(make_reading(index))
        for index in range(59)
    ]
    with_gap = [
        stored_record(make_reading(index))
        for index in range(62)
        if index != 30
    ]

    assert build_windows(incomplete) == []
    assert build_windows(with_gap) == []


def test_exact_interval_is_required_for_every_window():
    readings = [make_reading(index) for index in range(60)]
    readings[30] = make_reading(
        30,
        timestamp="2026-12-20T10:02:34Z",
    )
    records = [stored_record(reading) for reading in readings]

    assert build_windows(records) == []


def test_duplicate_reading_ids_are_deduplicated_and_conflicts_are_rejected():
    readings = [make_reading(index) for index in range(60)]
    records = [stored_record(reading) for reading in readings]
    duplicate_records = records + [copy.deepcopy(records[10])]

    assert len(build_windows(duplicate_records)) == 1

    conflicting = copy.deepcopy(records[10])
    conflicting["ppg_red"] = Decimal("0.5")
    with pytest.raises(ReadingConflictError, match="conflicting payloads"):
        build_windows(records + [conflicting])


def test_per_device_isolation_and_invalid_records_are_rejected():
    first_device = [stored_record(make_reading(index)) for index in range(60)]
    other_device = stored_record(make_reading(0, device_id="SIM-DEVICE-002"))

    with pytest.raises(WindowOrchestrationError, match="requested device"):
        build_windows(first_device + [other_device], device_id="SIM-DEVICE-001")
    with pytest.raises(WindowOrchestrationError, match="same device"):
        build_windows(first_device + [other_device])

    invalid = copy.deepcopy(first_device[0])
    invalid["signal_quality"] = 101
    with pytest.raises(WindowOrchestrationError, match="invalid stored"):
        build_windows([invalid])


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("unexpected", "value", "unexpected DynamoDB reading attributes"),
        ("ingestion_status", "pending", "ingestion_status"),
        ("ingestion_status", None, "ingestion_status"),
        ("ttl", True, "ttl must be Unix epoch seconds"),
    ],
)
def test_stored_items_reject_unexpected_or_invalid_metadata(field, value, message):
    record = stored_record(make_reading(0))
    record[field] = value

    with pytest.raises(WindowOrchestrationError, match=message):
        build_windows([record])


def test_stored_decimal_precision_loss_is_rejected():
    record = stored_record(make_reading(0))
    record["ppg_red"] = Decimal("0.1234567890123456789")

    with pytest.raises(WindowOrchestrationError, match="precision loss"):
        build_windows([record])


def test_stored_decimal_epoch_ttl_matches_boto3_number_deserialization():
    record = stored_record(make_reading(0))
    record["ttl"] = Decimal("1900000000")

    assert build_windows([record]) == []


def test_late_arrival_completes_window_after_chronological_sort():
    readings = [make_reading(index) for index in range(60)]
    before_late_arrival = [
        stored_record(reading)
        for index, reading in enumerate(readings)
        if index != 30
    ]
    assert build_windows(before_late_arrival) == []

    after_late_arrival = before_late_arrival + [stored_record(readings[30])]
    windows = build_windows(after_late_arrival)
    assert len(windows) == 1
    assert windows[0]["reading_ids"] == [
        reading["reading_id"] for reading in readings
    ]


def test_equivalent_retries_have_the_same_logical_window_id():
    records = [
        stored_record(make_reading(index))
        for index in range(60)
    ]

    first = build_windows(records)
    retried = build_windows(copy.deepcopy(records))

    assert first[0]["window_id"] == retried[0]["window_id"]


def test_query_uses_existing_partition_and_paginates_consistently():
    records = [
        stored_record(make_reading(index))
        for index in range(60)
    ]
    table = FakeQueryTable(records, page_size=17)
    center = "2026-12-20T10:02:30.000000Z"

    queried = query_readings_for_window(table, "SIM-DEVICE-001", center)

    assert len(queried) == 60
    assert len(table.requests) == 4
    assert table.requests[0]["ConsistentRead"] is True
    assert table.requests[0]["ExpressionAttributeValues"][":pk"] == (
        "DEVICE#SIM-DEVICE-001"
    )
    assert table.requests[0]["ExpressionAttributeValues"][":start"] == (
        "READING#2026-12-20T09:57:35.000000Z#"
    )
    assert table.requests[0]["ExpressionAttributeValues"][":end"] == (
        "READING#2026-12-20T10:07:25.000000Z#\uffff"
    )
    assert "ExclusiveStartKey" not in table.requests[0]
    assert "ExclusiveStartKey" in table.requests[1]
    assert table.requests[0]["Limit"] == 120


def test_query_returns_exact_record_limit_across_multiple_pages():
    records = [
        stored_record(
            make_reading(
                index,
                timestamp=(
                    datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
                    + timedelta(seconds=index)
                ).strftime("%Y-%m-%dT%H:%M:%SZ"),
            )
        )
        for index in range(119)
    ]
    table = FakeQueryTable(records, page_size=40)

    queried = query_readings_for_window(
        table,
        "SIM-DEVICE-001",
        "2026-12-20T10:00:59.000000Z",
    )

    assert len(queried) == 119
    assert len(table.requests) == 3
    assert [request["Limit"] for request in table.requests] == [120, 80, 40]


def test_later_page_exceeding_limit_emits_no_partial_windows(monkeypatch):
    records = [
        stored_record(
            make_reading(
                index,
                timestamp=(
                    datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
                    + timedelta(seconds=index)
                ).strftime("%Y-%m-%dT%H:%M:%SZ"),
            )
        )
        for index in range(120)
    ]
    table = FakeQueryTable(records, page_size=40)
    built_records = []

    def record_build_call(*args, **kwargs):
        built_records.extend(args[0])
        return []

    monkeypatch.setattr(
        "cloud.window_orchestration.build_windows",
        record_build_call,
    )

    with pytest.raises(
        WindowOrchestrationError,
        match="exceeded the 119-record limit",
    ):
        orchestrate_windows_for_reading(
            table,
            make_reading(
                59,
                timestamp="2026-12-20T10:00:59Z",
            ),
        )

    assert len(table.requests) == 3
    assert [request["Limit"] for request in table.requests] == [120, 80, 40]
    assert built_records == []


def test_query_fails_closed_when_device_history_exceeds_limit():
    records = [
        stored_record(
            make_reading(
                index,
                timestamp=(
                    datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
                    + timedelta(seconds=index)
                ).strftime("%Y-%m-%dT%H:%M:%SZ"),
            )
        )
        for index in range(120)
    ]
    table = FakeQueryTable(records)

    with pytest.raises(WindowOrchestrationError, match="exceeded the 119-record limit"):
        query_readings_for_window(
            table,
            "SIM-DEVICE-001",
            "2026-12-20T10:00:59.000000Z",
        )

    assert len(table.requests) == 1
    assert table.requests[0]["Limit"] == 120


def test_query_failures_propagate():
    failure = RuntimeError("DynamoDB query unavailable")
    table = FakeQueryTable([], failure=failure)

    with pytest.raises(RuntimeError, match="query unavailable") as caught:
        orchestrate_windows_for_reading(table, make_reading(0))

    assert caught.value is failure


def test_query_error_on_later_pagination_page_propagates():
    failure = RuntimeError("DynamoDB second-page query unavailable")
    records = [
        stored_record(make_reading(index))
        for index in range(60)
    ]

    class SecondPageFailureTable(FakeQueryTable):
        def query(self, **kwargs):
            if len(self.requests) == 1:
                self.requests.append(copy.deepcopy(kwargs))
                raise failure
            return super().query(**kwargs)

    table = SecondPageFailureTable(records, page_size=20)

    with pytest.raises(RuntimeError, match="second-page query unavailable") as caught:
        query_readings_for_window(
            table,
            "SIM-DEVICE-001",
            "2026-12-20T10:02:30.000000Z",
        )

    assert caught.value is failure
    assert len(table.requests) == 2
    assert "ExclusiveStartKey" in table.requests[1]


def test_query_response_without_items_fails_closed():
    class MalformedQueryTable:
        def query(self, **kwargs):
            return {}

    with pytest.raises(WindowOrchestrationError, match="missing Items"):
        query_readings_for_window(
            MalformedQueryTable(),
            "SIM-DEVICE-001",
            "2026-12-20T10:00:00.000000Z",
        )
