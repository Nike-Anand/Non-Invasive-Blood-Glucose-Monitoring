import argparse
import shutil
from pathlib import Path


_CLOUD_MODULES = (
    "dynamodb_storage.py",
    "ingestion.py",
    "lambda_handler.py",
    "s3_storage.py",
    "window_orchestration.py",
)
_CONTRACT_FILES = (
    "ml_input.schema.json",
    "sensor_data.schema.json",
)


def build_package(output_dir: Path) -> None:
    source_root = Path(__file__).resolve().parents[1]
    cloud_source = source_root / "cloud"
    output_dir = output_dir.resolve()
    cloud_destination = output_dir / "cloud"
    contracts_destination = output_dir / "contracts"
    cloud_destination.mkdir(parents=True, exist_ok=True)
    contracts_destination.mkdir(parents=True, exist_ok=True)
    (cloud_destination / "__init__.py").write_text("", encoding="utf-8")

    for filename in _CLOUD_MODULES:
        shutil.copy2(cloud_source / filename, cloud_destination / filename)
    for filename in _CONTRACT_FILES:
        shutil.copy2(
            source_root / "contracts" / filename,
            contracts_destination / filename,
        )
    shutil.copy2(
        cloud_source / "lambda-requirements.txt",
        output_dir / "requirements.txt",
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Create the minimal SAM function source package."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parent / "build",
    )
    args = parser.parse_args()
    build_package(args.output_dir)


if __name__ == "__main__":
    main()
