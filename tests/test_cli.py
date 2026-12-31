import json
import uuid
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from janitor import __main__ as cli


def test_execution_name_provides_stable_run_identity(monkeypatch, capsys, policy, cloud, store):
    monkeypatch.setattr(cli, "load_policy", lambda: policy)
    cloud.store = lambda: store
    monkeypatch.setattr(cli, "Azure", lambda policy: cloud)
    monkeypatch.setattr("sys.argv", ["azure-janitor", "--dry-run", "--max-actions", "1"])
    monkeypatch.setenv("CONTAINER_APP_JOB_EXECUTION_NAME", "janitor-unique-execution")
    assert cli.main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report["run_id"] == uuid.uuid5(uuid.NAMESPACE_URL, "janitor-unique-execution").hex
    assert report["dry_run"] and report["event"] == "janitor_run"
    assert report["report_uri"].startswith(policy.blob_url)
    assert not cloud.actions
    assert cli.main() == 0
    assert json.loads(capsys.readouterr().out)["duplicate"]


def test_failure_output_does_not_include_sensitive_exception_text(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["azure-janitor"])

    def fail():
        raise ValueError("private-token")

    monkeypatch.setattr(cli, "load_policy", fail)
    assert cli.main() == 1
    output = capsys.readouterr().out
    assert "private-token" not in output
    assert json.loads(output)["error"] == "ValueError"


def test_report_read_requires_uuid_and_returns_durable_record(monkeypatch, capsys, policy, store):
    run = Mock()
    monkeypatch.setattr(cli, "run", run)
    objects = store.objects
    objects.write(store.prefix + "runs/" + "a" * 32 + ".json", {"status": "complete"}, 0)
    monkeypatch.setattr(cli, "load_policy", lambda: policy)
    monkeypatch.setattr(
        cli,
        "Azure",
        lambda policy: SimpleNamespace(store=lambda: store, verify_subscription=lambda: None),
    )
    monkeypatch.setattr("sys.argv", ["azure-janitor", "--report", "a" * 32])
    assert cli.main() == 0
    assert json.loads(capsys.readouterr().out) == {"status": "complete"}
    monkeypatch.setattr("sys.argv", ["azure-janitor", "--report", "../../state"])
    assert cli.main() == 1
    run.assert_not_called()


@pytest.mark.parametrize("status", ["partial", "failed"])
def test_incomplete_run_exits_nonzero(monkeypatch, capsys, policy, cloud, store, status):
    monkeypatch.setattr(cli, "load_policy", lambda: policy)
    cloud.store = lambda: store
    monkeypatch.setattr(cli, "Azure", lambda policy: cloud)
    monkeypatch.setattr(cli, "run", lambda *a, **kw: {"status": status, "run_id": "a" * 32})
    monkeypatch.setattr("sys.argv", ["azure-janitor"])
    assert cli.main() == 1
    assert json.loads(capsys.readouterr().out)["severity"] == "ERROR"


@pytest.mark.parametrize(
    "args",
    [
        ["--report", ""],
        ["--report", "  "],
        ["--report", "invalid"],
        ["--report", "a" * 32, "--dry-run"],
        ["--report", "a" * 32, "--resource-id", "resource"],
        ["--report", "a" * 32, "--max-actions", "0"],
    ],
)
def test_invalid_report_never_loads_policy_or_creates_client(
    monkeypatch, capsys, args, policy, store
):
    load = Mock(return_value=policy)
    azure = Mock()
    azure.return_value.store.return_value = store
    run = Mock(return_value={"status": "complete", "run_id": "a" * 32})
    monkeypatch.setattr(cli, "load_policy", load)
    monkeypatch.setattr(cli, "Azure", azure)
    monkeypatch.setattr(cli, "run", run)
    monkeypatch.setattr("sys.argv", ["azure-janitor", *args])
    store.objects.write(store.prefix + "runs/" + "a" * 32 + ".json", {"status": "complete"}, 0)

    assert cli.main() == 1
    assert json.loads(capsys.readouterr().out)["event"] == "janitor_failure"
    load.assert_not_called()
    azure.assert_not_called()
    run.assert_not_called()


def test_missing_report_is_read_only(monkeypatch, capsys, policy, store):
    cloud = Mock()
    cloud.store.return_value = store
    run = Mock()
    monkeypatch.setattr(cli, "load_policy", lambda: policy)
    monkeypatch.setattr(cli, "Azure", lambda policy: cloud)
    monkeypatch.setattr(cli, "run", run)
    monkeypatch.setattr("sys.argv", ["azure-janitor", "--report", "b" * 32])
    assert cli.main() == 1
    assert json.loads(capsys.readouterr().out)["event"] == "janitor_failure"
    cloud.verify_subscription.assert_called_once_with()
    run.assert_not_called()
