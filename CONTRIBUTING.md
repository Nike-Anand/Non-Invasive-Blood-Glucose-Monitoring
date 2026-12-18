# Contributing

## Branch strategy

- `main`: protected, releaseable baseline.
- `develop`: protected integration branch.
- `feature/simulator`: Member 1.
- `feature/ml-model`: Member 2.
- `feature/aws-dashboard`: Member 3.

Create branches from the latest `develop`. Do not commit directly to `main` or `develop`.

## Conventional commits

Use one of: `feat`, `fix`, `docs`, `test`, `refactor`, `ci`, or `chore`, with the owner area:

```text
feat(simulator): add NIR scenario generator
feat(ml): add hybrid prediction pipeline
feat(cloud): configure IoT ingestion
fix(contracts): correct sensor units
test(integration): verify prediction flow
docs(team): update responsibility matrix
```

## Pull requests

Each pull request must describe:

- scope and owned folders;
- contract/API/schema changes;
- tests run;
- AWS resources or cost implications;
- synthetic-data/safety implications;
- open integration risks.

Require at least one review. Integration-sensitive changes require review from every affected member. Shared contracts are contract-first and must not be edited independently.

## Shared-file rules

Before changing `contracts/`, `docs/`, a central API route, or a deployment configuration:

1. propose the exact change;
2. notify affected members;
3. assign one named author;
4. merge only after all affected owners review;
5. update sample payloads and dependent mocks in the same change set.

Do not overwrite another member's work or silently redefine a field, unit, endpoint, or topic.

