# Implementation Roadmap

## Stage 0 - Repository and team preparation

- complete repository audit;
- agree on folder ownership;
- approve shared contracts;
- establish branches and PR rules;
- create sample sensor, MQTT, CSV, and prediction payloads;
- configure local environments.

Exit: all members can build against mocks and samples.

## Stage 1 - Independent development

- M1: implement simulator scenarios and Paho publisher.
- M2: validate samples, build preprocessing/windows, implement candidate models.
- M3: create AWS architecture plan, ingestion skeleton, mock API, and dashboard.

Exit: components pass their own unit tests using local or mock interfaces.

## Stage 2 - Simulator and AWS integration

- connect MQTT to AWS IoT Core;
- configure IoT Rule and Lambda;
- validate payloads;
- write S3 history and DynamoDB latest state.
- use separate READING and PREDICTION DynamoDB sort-key entities;
- implement reading de-duplication and ordered window buffering.

Exit: normal/invalid/poor-quality payload replay works.

## Stage 3 - ML integration

- train on simulator datasets;
- compare baseline and hybrid models;
- check leakage and metrics;
- save versioned artifacts;
- expose inference.
- define the 60-reading, 5-second window input and 128-feature hybrid representation;
- expose backend/local or Lambda-callable inference without provisioning SageMaker.

Exit: prediction output validates against `ml_output.schema.json`.

## Stage 4 - Backend and dashboard integration

- connect API Gateway/backend to storage and inference;
- add latest/history/evaluation endpoints;
- connect React and Recharts;
- provide explicit synthetic estimates/disclaimers.

Exit: mock and live API flows both work.

## Stage 5 - End-to-end testing

- test normal, missing, delayed, invalid, and poor-quality readings;
- verify replay/idempotency;
- verify cost and resource cleanup.

Exit: complete flow is documented and demonstrated with a synthetic-only disclaimer.

