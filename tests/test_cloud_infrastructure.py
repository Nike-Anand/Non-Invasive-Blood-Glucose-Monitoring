import re
from pathlib import Path

import yaml
from yaml.nodes import MappingNode, ScalarNode, SequenceNode

from cloud.build_package import build_package


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_PATH = ROOT / "cloud" / "template.yaml"


class CloudFormationLoader(yaml.SafeLoader):
    pass


def _construct_intrinsic(loader, tag_suffix, node):
    if isinstance(node, ScalarNode):
        value = loader.construct_scalar(node)
        if tag_suffix == "GetAtt":
            value = value.split(".", 1)
    elif isinstance(node, SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    elif isinstance(node, MappingNode):
        value = loader.construct_mapping(node, deep=True)
    else:
        raise TypeError(f"unsupported CloudFormation node: {type(node).__name__}")
    return {f"Fn::{tag_suffix}": value} if tag_suffix not in ("Ref",) else {
        "Ref": value
    }


CloudFormationLoader.add_multi_constructor("!", _construct_intrinsic)


def load_template():
    with TEMPLATE_PATH.open("r", encoding="utf-8") as handle:
        return yaml.load(handle, Loader=CloudFormationLoader)


def test_sam_package_contains_only_runtime_modules_and_required_contracts(tmp_path):
    output = tmp_path / "lambda-package"

    build_package(output)
    stale_package_file = output / "cloud" / "stale_module.py"
    stale_root_file = output / "stale.txt"
    stale_package_file.write_text("stale", encoding="utf-8")
    stale_root_file.write_text("stale", encoding="utf-8")
    build_package(output)

    assert (output / "cloud" / "lambda_handler.py").is_file()
    assert (output / "cloud" / "window_orchestration.py").is_file()
    assert (output / "contracts" / "sensor_data.schema.json").is_file()
    assert (output / "contracts" / "ml_input.schema.json").is_file()
    assert (output / "requirements.txt").read_text(encoding="utf-8") == (
        (ROOT / "cloud" / "lambda-requirements.txt").read_text(encoding="utf-8")
    )
    assert not (output / "cloud" / "test_ingestion.py").exists()
    assert not (output / "backend").exists()
    assert not stale_package_file.exists()
    assert not stale_root_file.exists()


def test_package_builder_refuses_to_clean_unowned_or_unsafe_directories(tmp_path):
    nonempty = tmp_path / "unowned"
    nonempty.mkdir()
    (nonempty / "keep.txt").write_text("keep", encoding="utf-8")

    import pytest

    with pytest.raises(ValueError, match="not created by this builder"):
        build_package(nonempty)
    assert (nonempty / "keep.txt").read_text(encoding="utf-8") == "keep"

    with pytest.raises(ValueError, match="dedicated directory"):
        build_package(ROOT)


def test_infrastructure_defines_encrypted_private_storage_and_ttl():
    resources = load_template()["Resources"]
    bucket = resources["HistoricalBucket"]["Properties"]
    table = resources["OperationalTable"]["Properties"]

    assert bucket["PublicAccessBlockConfiguration"] == {
        "BlockPublicAcls": True,
        "BlockPublicPolicy": True,
        "IgnorePublicAcls": True,
        "RestrictPublicBuckets": True,
    }
    assert bucket["BucketEncryption"]["ServerSideEncryptionConfiguration"][0][
        "ServerSideEncryptionByDefault"
    ]["SSEAlgorithm"] == "AES256"
    assert table["TableName"] == "GlucoseOperational"
    assert table["BillingMode"] == "PAY_PER_REQUEST"
    assert table["KeySchema"] == [
        {"AttributeName": "PK", "KeyType": "HASH"},
        {"AttributeName": "SK", "KeyType": "RANGE"},
    ]
    assert table["TimeToLiveSpecification"] == {
        "AttributeName": "ttl",
        "Enabled": True,
    }
    assert table["SSESpecification"]["SSEEnabled"] is True


def test_bucket_name_parameter_rejects_names_outside_s3_rules():
    parameter = load_template()["Parameters"]["HistoricalBucketName"]
    pattern = re.compile(parameter["AllowedPattern"])
    valid_names = (
        "abc",
        "a-b",
        "ab.cd",
        "a" + ("b" * 61) + "c",
    )
    invalid_names = (
        "ab",
        "a" * 64,
        "-abc",
        ".abc",
        "abc-",
        "abc.",
        "a..b",
        "A-valid-name",
        "name_with_underscore",
        "192.168.1.1",
        "xn--reserved",
        "sthree-reserved",
        "amzn-s3-demo-reserved",
        "name-s3alias",
        "name--ol-s3",
        "name.mrap",
        "name--x-s3",
        "name--table-s3",
    )

    assert all(pattern.fullmatch(name) for name in valid_names)
    assert all(not pattern.fullmatch(name) for name in invalid_names)


def test_lambda_function_name_is_bounded_independently_of_stack_name():
    resources = load_template()["Resources"]
    function_name = resources["IngestionFunction"]["Properties"]["FunctionName"]
    join = function_name["Fn::Join"]

    assert join[0] == "-"
    assert join[1][0] == "GlucoseIngestion"
    assert join[1][1] == {
        "Fn::Select": [
            2,
            {"Fn::Split": ["/", {"Ref": "AWS::StackId"}]},
        ]
    }

    stack_id_suffix = "12345678-1234-1234-1234-123456789012"
    for stack_name in ("S", "S" * 128):
        stack_id = (
            "arn:aws:cloudformation:us-east-1:123456789012:stack/"
            f"{stack_name}/{stack_id_suffix}"
        )
        resolved_name = f"{join[1][0]}-{stack_id.split('/')[-1]}"
        assert len(resolved_name) == len("GlucoseIngestion-") + 36
        assert len(resolved_name) <= 64

    log_group_name = resources["IngestionLogGroup"]["Properties"]["LogGroupName"][
        "Fn::Join"
    ][1]
    assert log_group_name[0] == "/aws/lambda/GlucoseIngestion-"
    assert log_group_name[1] == join[1][1]


def test_lambda_package_configuration_and_permissions_match_storage_modules():
    template = load_template()
    resources = template["Resources"]
    function = resources["IngestionFunction"]["Properties"]

    assert function["Handler"] == "cloud.lambda_handler.handler"
    assert function["Runtime"] == "python3.12"
    assert function["CodeUri"] == "build/"
    assert function["Environment"]["Variables"] == {
        "S3_BUCKET_NAME": {"Ref": "HistoricalBucket"},
        "DYNAMODB_TABLE_NAME": {"Ref": "OperationalTable"},
        "WINDOW_QUEUE_URL": {"Ref": "WindowQueue"},
        "WINDOW_MAX_RECORDS": "119",
    }

    policy_statements = resources["IngestionExecutionRole"]["Properties"][
        "Policies"
    ][0]["PolicyDocument"]["Statement"]
    actions = {
        action
        for statement in policy_statements
        for action in (
            statement["Action"]
            if isinstance(statement["Action"], list)
            else [statement["Action"]]
        )
    }
    assert {"s3:PutObject", "s3:GetObject"} <= actions
    assert {"dynamodb:PutItem", "dynamodb:GetItem", "dynamodb:Query"} <= actions
    assert "dynamodb:Scan" not in actions
    assert "s3:ListBucket" not in actions
    assert resources["IngestionLogGroup"]["Properties"]["RetentionInDays"] == {
        "Ref": "LogRetentionDays"
    }


def test_external_worker_and_backend_policies_are_least_privilege():
    resources = load_template()["Resources"]
    worker = resources["InferenceWorkerPolicy"]["Properties"]["PolicyDocument"][
        "Statement"
    ]
    backend = resources["BackendReadPolicy"]["Properties"]["PolicyDocument"][
        "Statement"
    ]

    assert worker[0]["Action"] == ["sqs:ReceiveMessage", "sqs:DeleteMessage"]
    assert worker[0]["Resource"] == {"Fn::GetAtt": ["WindowQueue", "Arn"]}
    assert worker[1]["Action"] == [
        "dynamodb:GetItem",
        "dynamodb:Query",
        "dynamodb:PutItem",
        "dynamodb:UpdateItem",
    ]
    assert worker[1]["Resource"] == {"Fn::GetAtt": ["OperationalTable", "Arn"]}
    assert worker[1]["Condition"]["ForAllValues:StringLike"][
        "dynamodb:LeadingKeys"
    ] == ["DEVICE#SIM-*"]
    assert "dynamodb:Scan" not in worker[1]["Action"]
    assert backend[0]["Action"] == ["dynamodb:GetItem", "dynamodb:Query"]
    assert backend[0]["Resource"] == {"Fn::GetAtt": ["OperationalTable", "Arn"]}
    assert backend[0]["Condition"]["ForAllValues:StringLike"][
        "dynamodb:LeadingKeys"
    ] == ["DEVICE#SIM-*", "HEALTH#CHECK"]
    assert backend[1]["Action"] == "s3:GetObject"
    assert all(
        "evaluation/*" in str(resource) or "models/*" in str(resource)
        for resource in backend[1]["Resource"]
    )
    assert resources["InferenceWorkerPolicy"]["Type"] == "AWS::IAM::ManagedPolicy"
    assert resources["BackendReadPolicy"]["Type"] == "AWS::IAM::ManagedPolicy"


def test_iot_rule_mapping_security_policy_and_retry_destinations_are_scoped():
    resources = load_template()["Resources"]
    rule_payload = resources["IoTRule"]["Properties"]["TopicRulePayload"]
    sql = rule_payload["Sql"]
    assert "SELECT topic() AS topic, *" in sql
    assert "FROM 'glucose/simulator/+/readings'" in sql
    assert rule_payload["Actions"][0]["Lambda"]["FunctionArn"] == {
        "Fn::GetAtt": ["IngestionFunction", "Arn"]
    }
    assert rule_payload["ErrorAction"]["Sqs"]["QueueUrl"] == {
        "Ref": "IoTRuleFailureQueue"
    }
    assert resources["AllowIoTRuleInvoke"]["Properties"]["Principal"] == (
        "iot.amazonaws.com"
    )

    policy_text = str(
        resources["SimulatorPublishPolicy"]["Properties"]["PolicyDocument"]
    )
    assert "${!iot:Connection.Thing.ThingName}" in policy_text
    assert "glucose/simulator/*/readings" not in policy_text
    assert "iot:Publish" in policy_text
    assert "iot:Subscribe" not in policy_text
    connect_resource = (
        resources["SimulatorPublishPolicy"]["Properties"]["PolicyDocument"]
        ["Statement"][0]["Resource"]
    )
    assert "${!iot:Connection.Thing.ThingName}" in str(connect_resource)
    ingestion_statements = resources["IngestionExecutionRole"]["Properties"][
        "Policies"
    ][0]["PolicyDocument"]["Statement"]
    s3_resources = [
        resource
        for statement in ingestion_statements
        if "s3:PutObject" in (
            statement["Action"]
            if isinstance(statement["Action"], list)
            else [statement["Action"]]
        )
        for resource in (
            statement["Resource"]
            if isinstance(statement["Resource"], list)
            else [statement["Resource"]]
        )
    ]
    assert any("sensor-history/*" in str(resource) for resource in s3_resources)
    assert any("reading-id-registry/*" in str(resource) for resource in s3_resources)

    assert resources["WindowQueue"]["Properties"]["RedrivePolicy"][
        "deadLetterTargetArn"
    ] == {"Fn::GetAtt": ["WindowDeadLetterQueue", "Arn"]}
    assert resources["WindowQueue"]["Properties"]["SqsManagedSseEnabled"] is True
    assert resources["WindowDeadLetterQueue"]["Properties"][
        "SqsManagedSseEnabled"
    ] is True
    assert resources["IngestionFunction"]["Properties"]["Environment"][
        "Variables"
    ]["WINDOW_QUEUE_URL"] == {"Ref": "WindowQueue"}
    assert resources["IngestionFunction"]["Properties"]["Environment"][
        "Variables"
    ]["WINDOW_MAX_RECORDS"] == "119"
    assert resources["AlarmTopicPolicy"]["Type"] == "AWS::SNS::TopicPolicy"
    assert resources["AlarmEmailSubscription"]["Condition"] == "HasAlarmEmail"
    assert resources["LambdaThrottlesAlarm"]["Type"] == "AWS::CloudWatch::Alarm"
    assert resources["WindowQueueAgeAlarm"]["Properties"]["AlarmActions"] == [
        {"Ref": "AlarmTopic"}
    ]
    for alarm_name, queue_name in (
        ("LambdaFailureQueueAgeAlarm", "LambdaFailureQueue"),
        ("IoTRuleFailureQueueAgeAlarm", "IoTRuleFailureQueue"),
        ("WindowDeadLetterQueueAgeAlarm", "WindowDeadLetterQueue"),
    ):
        alarm = resources[alarm_name]
        assert alarm["Type"] == "AWS::CloudWatch::Alarm"
        assert alarm["Properties"]["Namespace"] == "AWS/SQS"
        assert alarm["Properties"]["MetricName"] == (
            "ApproximateAgeOfOldestMessage"
        )
        assert alarm["Properties"]["Dimensions"] == [
            {
                "Name": "QueueName",
                "Value": {"Fn::GetAtt": [queue_name, "QueueName"]},
            }
        ]
        assert alarm["Properties"]["Threshold"] == 900
        assert alarm["Properties"]["AlarmActions"] == [{"Ref": "AlarmTopic"}]

    async_config = resources["IngestionAsyncConfig"]["Properties"]
    assert async_config["MaximumRetryAttempts"] == 2
    assert async_config["MaximumEventAgeInSeconds"] == 21600
    assert async_config["DestinationConfig"]["OnFailure"]["Destination"] == {
        "Fn::GetAtt": ["LambdaFailureQueue", "Arn"]
    }
    assert resources["LambdaErrorsAlarm"]["Type"] == "AWS::CloudWatch::Alarm"
