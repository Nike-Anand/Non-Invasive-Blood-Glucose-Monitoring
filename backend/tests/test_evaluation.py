def test_evaluation_uses_existing_artifacts(client):
    response = client.get("/api/v1/evaluation")
    assert response.status_code == 200
    body = response.json()
    assert body["model_version"] == "v0.1.0"
    assert body["preprocessing_version"] == "preprocessing-v1"
    assert len(body["held_out_test_session_ids"]) == 6
    assert len(body["validation_session_ids"]) == 6
    assert len(body["train_session_ids"]) == 6
    assert "synthetic" in body["synthetic_data_disclaimer"].lower()
    assert body["models"]["cnn_attention_random_forest"]["test"]["sample_count"] == 294
