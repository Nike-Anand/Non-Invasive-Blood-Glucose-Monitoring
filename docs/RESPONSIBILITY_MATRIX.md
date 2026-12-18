# Responsibility Matrix

`R` Responsible, `A` Accountable, `C` Consulted, `I` Informed.

| Work item | M1 Simulation/MQTT | M2 ML | M3 AWS/Backend/UI |
|---|---|---|---|
| Sensor schema | R | C | C |
| Reference glucose schema | R/A | C | C |
| Reading ID generation | R/A | C | C |
| Reference glucose join key | R/A | R | C |
| Time-series window preparation | C | R/A | C |
| ML inference interface | C | R/A | C |
| DynamoDB reading/prediction keys | C | C | R/A |
| Prediction API integration | C | C | R/A |
| ML input/output schemas | C | R/A | C |
| MQTT contract | R/A | C | C |
| API contract | C | C | R/A |
| Storage contract | C | C | R/A |
| Simulator implementation | R/A | C | I |
| MQTT publisher | R/A | I | C |
| Dataset/preprocessing | C | R/A | I |
| CNN/Attention/RF/hybrid | I | R/A | C |
| Model training/evaluation | I | R/A | C |
| AWS IoT/Lambda | C | C | R/A |
| S3/DynamoDB | C | C | R/A |
| SageMaker decision | C | C | R/A |
| Backend API | C | C | R/A |
| React dashboard | I | C | R/A |
| Unit tests | R | R | R |
| Contract validation tests | R | R | R |
| Integration tests | C | C | R/A |
| Security/cost review | C | C | R/A |
| Documentation | C | C | C |
| Final release | C | C | R/A |

