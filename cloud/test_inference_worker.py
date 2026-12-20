import copy
import json
from decimal import Decimal

import pytest

from cloud.inference_worker import (
    WindowInferenceWorker,
    WindowMessageError,
)
from cloud.prediction_storage import get_prediction_for_window
from cloud.test_window_orchestration import make_reading, stored_record
from cloud.window_orchestration import build_windows
from ml.inference import build_error_prediction


class ConditionalFailure(Exception):
    response = {"Error": {"Code": "ConditionalCheckFailedException"}}


class FakeDynamoDBTable:
    def __init__(self, items):
        self.items = {
            (item["PK"], item["SK"]): copy.deepcopy(item)
            for item in items
        }
        self.query_calls = []
        self.write_response_lost = False

    def query(self, **kwargs):
        self.query_calls.append(copy.deepcopy(kwargs))
        values = kwargs["ExpressionAttributeValues"]
        items = sorted(
            (
                item
                for item in self.items.values()
                if item["PK"] == values[":pk"]
                and values[":start"] <= item["SK"] <= values[":end"]
            ),
            key=lambda item: item["SK"],
        )
        return {"Items": items}

    def get_item(self, **kwargs):
        key = kwargs["Key"]
        item = self.items.get((key["PK"], key["SK"]))
        return {"Item": copy.deepcopy(item)} if item else {}

    def put_item(self, **kwargs):
        item = copy.deepcopy(kwargs["Item"])
        key = (item["PK"], item["SK"])
        if key in self.items:
            raise ConditionalFailure()
        self.items[key] = item
        if self.write_response_lost:
            self.write_response_lost = False
            raise RuntimeError("simulated lost DynamoDB response")

    def update_item(self, **kwargs):
        key = kwargs["Key"]
        item = self.items[(key["PK"], key["SK"])]
        values = kwargs["ExpressionAttributeValues"]
        item["estimated_glucose_mg_dl"] = values[":estimate"]
        item["prediction_status"] = values[":status"]
        item["ttl"] = values[":ttl"]


class FakeSQS:
    def __init__(self, body):
        self.message = {
            "MessageId": "message-1",
            "ReceiptHandle": "receipt-1",
            "Body": body,
        }
        self.deleted = []

    def receive_message(self, **kwargs):
        self.receive_request = kwargs
        return {"Messages": [self.message] if self.message is not None else []}

    def delete_message(self, **kwargs):
        self.deleted.append(kwargs)
        self.message = None


class FakePredictor:
    def __init__(self, prediction):
        self.prediction = prediction
        self.calls = 0

    def predict_safe(self, payload):
        self.calls += 1
        return copy.deepcopy(self.prediction)


def build_window_and_table():
    readings = [make_reading(index) for index in range(60)]
    stored = [stored_record(reading) for reading in readings]
    return build_windows(stored)[0], FakeDynamoDBTable(stored)


def make_prediction(window, estimate=118.25, status="ok"):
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


def test_worker_validates_persisted_source_and_durably_stores_prediction():
    window, table = build_window_and_table()
    predictor = FakePredictor(make_prediction(window))
    worker = WindowInferenceWorker(
        sqs_client=FakeSQS(""),
        dynamodb_table=table,
        queue_url="https://sqs.example.test/window",
        predictor_factory=lambda: predictor,
    )

    result = worker.process_body(json.dumps(window))
    stored_prediction = get_prediction_for_window(
        window,
        "v0.1.0",
        dynamodb_table=table,
    )

    assert result == predictor.prediction
    assert stored_prediction == predictor.prediction
    assert predictor.calls == 1
    assert table.query_calls[0]["ConsistentRead"] is True


def test_worker_rejects_a_window_that_does_not_match_persisted_readings():
    window, table = build_window_and_table()
    tampered = copy.deepcopy(window)
    tampered["features"][0]["ppg_red"] = 0.99
    predictor = FakePredictor(make_prediction(window))
    worker = WindowInferenceWorker(
        sqs_client=FakeSQS(""),
        dynamodb_table=table,
        queue_url="https://sqs.example.test/window",
        predictor_factory=lambda: predictor,
    )

    with pytest.raises(WindowMessageError, match="does not exactly match"):
        worker.process_body(json.dumps(tampered))
    assert predictor.calls == 0


def test_lost_persistence_response_retries_without_duplicate_inference():
    window, table = build_window_and_table()
    table.write_response_lost = True
    predictor = FakePredictor(make_prediction(window))
    worker = WindowInferenceWorker(
        sqs_client=FakeSQS(""),
        dynamodb_table=table,
        queue_url="https://sqs.example.test/window",
        predictor_factory=lambda: predictor,
    )

    with pytest.raises(RuntimeError, match="lost DynamoDB response"):
        worker.process_body(json.dumps(window))
    replayed = worker.process_body(json.dumps(window))

    assert replayed == predictor.prediction
    assert predictor.calls == 1
    assert len(table.items) == 61


def test_failed_inference_leaves_sqs_message_retryable_then_upgrades_error_record():
    window, table = build_window_and_table()
    sqs = FakeSQS(json.dumps(window))
    failed_predictor = FakePredictor(
        build_error_prediction(window, "v0.1.0")
    )
    worker = WindowInferenceWorker(
        sqs_client=sqs,
        dynamodb_table=table,
        queue_url="https://sqs.example.test/window",
        predictor_factory=lambda: failed_predictor,
    )

    assert worker.poll_once() == 1
    assert sqs.deleted == []
    assert failed_predictor.calls == 1

    successful_predictor = FakePredictor(make_prediction(window, estimate=122.0))
    worker.predictor_factory = lambda: successful_predictor
    worker._predictor = None
    assert worker.poll_once() == 1

    assert len(sqs.deleted) == 1
    assert successful_predictor.calls == 1
    stored_prediction = get_prediction_for_window(
        window,
        "v0.1.0",
        dynamodb_table=table,
    )
    assert stored_prediction["prediction_status"] == "ok"
    assert stored_prediction["estimated_glucose_mg_dl"] == 122.0
    assert sqs.receive_request["MaxNumberOfMessages"] == 1
    assert sqs.receive_request["WaitTimeSeconds"] == 20
    assert sqs.receive_request["VisibilityTimeout"] == 300


def test_already_persisted_prediction_skips_model_and_acks_duplicate_delivery():
    window, table = build_window_and_table()
    predictor = FakePredictor(make_prediction(window))
    worker = WindowInferenceWorker(
        sqs_client=FakeSQS(""),
        dynamodb_table=table,
        queue_url="https://sqs.example.test/window",
        predictor_factory=lambda: predictor,
    )
    first = worker.process_body(json.dumps(window))
    duplicate = worker.process_body(json.dumps(window))

    assert duplicate == first
    assert predictor.calls == 1


def test_worker_does_not_delete_message_when_prediction_write_fails():
    window, table = build_window_and_table()
    sqs = FakeSQS(json.dumps(window))
    predictor = FakePredictor(make_prediction(window))

    def fail_put(**kwargs):
        raise RuntimeError("DynamoDB is unavailable")

    table.put_item = fail_put
    worker = WindowInferenceWorker(
        sqs_client=sqs,
        dynamodb_table=table,
        queue_url="https://sqs.example.test/window",
        predictor_factory=lambda: predictor,
    )

    assert worker.poll_once() == 1
    assert sqs.deleted == []
