# Dependency Matrix

| Task | Owner | Input | Output | Dependencies | Independent? | Acceptance criteria |
|---|---|---|---|---|---|---|
| Sensor schema | M1 | Requirements | `contracts/sensor_data.schema.json` | None | Yes | JSON validates sample and rejects wrong units/types |
| Reference schema | M1 | Requirements | `contracts/glucose_reference.schema.json` | Sensor contract review | Yes | Label is separate and no predictor field |
| ML input schema | M2 | Sensor schema | `contracts/ml_input.schema.json` | Sensor contract | Yes | Window features exactly match implementation |
| ML output schema | M2 | Requirements | `contracts/ml_output.schema.json` | None | Yes | All fields and synthetic indicator present |
| MQTT contract | M1 | Sensor schema | `contracts/mqtt_contract.md` | Sensor review | Yes | Topic, QoS, retry, and frequency defined |
| API contract | M3 | ML output/storage schemas | `contracts/api_contract.md` | Mock payloads | Yes | Endpoints/error/dashboard shapes documented |
| Storage contract | M3 | Sensor/prediction schemas | `contracts/storage_contract.md` | AWS decision | Yes | S3 and DynamoDB responsibilities clear |
| Mock sample data | M1 | Schemas | `data/samples/*` | Schemas | Yes | Samples validate |
| Simulator generator | M1 | Sensor contract, samples | CSV/JSON dataset | Mock data | Yes | Normal and edge scenarios generated |
| MQTT publisher | M1 | MQTT contract | Published payload | Broker credentials | Yes locally | Reconnect/retry and QoS verified |
| Preprocessing | M2 | Sensor sample CSV/JSON | Window tensors | ML input contract | Yes | No reference leakage |
| Hybrid model | M2 | Preprocessed windows | Trained artifact/API | Synthetic labels | Yes | MAE/RMSE/MAPE/R2 and baseline comparison |
| AWS ingestion | M3 | MQTT/sensor contract | Lambda/S3/DynamoDB flow | AWS account | Partly | Invalid and valid payload tests pass |
| API skeleton | M3 | API contract | Mock API | None | Yes | Mock latest/history/evaluation endpoints |
| React dashboard | M3 | API/mock contract | Dashboard UI | None | Yes | Loading/error/empty and charts work |
| End-to-end integration | M1/M2/M3 | Working components | Complete flow | Stages 1-4 | No | Simulator-to-dashboard test passes |

