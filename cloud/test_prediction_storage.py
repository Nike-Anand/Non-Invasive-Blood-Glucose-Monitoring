import copy
from decimal import Decimal

import pytest

from cloud.prediction_storage import (
    PREDICTION_TTL_SECONDS,
    PredictionPersistenceConflictError,
    persist_prediction,
)
from cloud.test_window_orchestration import make_reading, stored_record
from cloud.window_orchestration import build_windows


def make_window():
    return build_windows(
        [stored_record(make_reading(index)) for index in range(60)]
    )[0]


def make_prediction(window, *, status="ok", estimate=118.25):
    return {
        "prediction_id": f"pred-v0.1.0-{window['window_id']}",
        "timestamp": window["window_end"],
        "window_id": window["window_id"],
        "reading_ids": list(window["reading_ids"]),
        "estimated_glucose_mg_dl": estimate if status != "error" else None,
        "model_version": "v0.1.0",
        "input_quality": 92,
        "prediction_status": status,
        "synthetic_data_indicator": "SIMULATED_ESTIMATE",
    }


class ConditionalFailure(Exception):
    response = {"Error": {"Code": "ConditionalCheckFailedException"}}


class FakeTable:
    def __init__(self):
        self.items = {}
        self.put_calls = []
        self.update_calls = []

    def put_item(self, **kwargs):
        self.put_calls.append(kwargs)
        item = kwargs["Item"]
        key = (item["PK"], item["SK"])
        if key in self.items:
            raise ConditionalFailure()
        self.items[key] = copy.deepcopy(item)

    def get_item(self, **kwargs):
        key = kwargs["Key"]
        item = self.items.get((key["PK"], key["SK"]))
        return {"Item": copy.deepcopy(item)} if item else {}

    def update_item(self, **kwargs):
        self.update_calls.append(kwargs)
        key = kwargs["Key"]
        item = self.items[(key["PK"], key["SK"])]
        values = kwargs["ExpressionAttributeValues"]
        item["estimated_glucose_mg_dl"] = values[":estimate"]
        item["prediction_status"] = values[":status"]
        item["ttl"] = values[":ttl"]


def test_persists_prediction_with_contract_keys_ttl_and_condition():
    window = make_window()
    table = FakeTable()

    result = persist_prediction(
        window,
        make_prediction(window),
        dynamodb_table=table,
        now_epoch=1000,
    )

    item = next(iter(table.items.values()))
    assert result == "created"
    assert item["PK"] == f"DEVICE#{window['device_id']}"
    assert item["SK"] == (
        f"PREDICTION#{window['window_end']}#pred-v0.1.0-{window['window_id']}"
    )
    assert item["estimated_glucose_mg_dl"] == Decimal("118.25")
    assert item["ttl"] == 1000 + PREDICTION_TTL_SECONDS
    assert table.put_calls[0]["ConditionExpression"] == (
        "attribute_not_exists(PK) AND attribute_not_exists(SK)"
    )


def test_identical_retry_is_idempotent_and_conflicting_reuse_is_rejected():
    window = make_window()
    table = FakeTable()
    prediction = make_prediction(window)

    assert persist_prediction(
        window,
        prediction,
        dynamodb_table=table,
        now_epoch=1000,
    ) == "created"
    assert persist_prediction(
        window,
        prediction,
        dynamodb_table=table,
        now_epoch=2000,
    ) == "replayed"

    conflict = make_prediction(window, estimate=119.0)
    with pytest.raises(PredictionPersistenceConflictError, match="conflicting"):
        persist_prediction(
            window,
            conflict,
            dynamodb_table=table,
            now_epoch=3000,
        )
    assert len(table.items) == 1


def test_transient_error_prediction_can_be_conditionally_upgraded():
    window = make_window()
    table = FakeTable()

    assert persist_prediction(
        window,
        make_prediction(window, status="error"),
        dynamodb_table=table,
        now_epoch=1000,
    ) == "created"
    assert persist_prediction(
        window,
        make_prediction(window, estimate=121.5),
        dynamodb_table=table,
        now_epoch=2000,
    ) == "updated"

    item = next(iter(table.items.values()))
    assert item["prediction_status"] == "ok"
    assert item["estimated_glucose_mg_dl"] == Decimal("121.5")
    assert len(table.update_calls) == 1
    assert "attribute_not_exists" not in table.update_calls[0]["ConditionExpression"]
