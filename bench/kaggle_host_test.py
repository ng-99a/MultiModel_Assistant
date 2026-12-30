"""Kaggle host lifetime/accounting tests with all platform calls stubbed."""
import json
import pathlib
import sys
import tempfile
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))
import kaggle_host


class FakeResponse:
    def __init__(self, value):
        self.value = value

    def read(self):
        return self.value.encode("utf-8")


with tempfile.TemporaryDirectory() as temp:
    state = pathlib.Path(temp) / "state"
    state.mkdir()
    kaggle_host.ST = state
    kaggle_host.USAGE = state / "kaggle-host-usage.jsonl"
    with mock.patch.object(kaggle_host, "user", return_value="fake-user"), mock.patch.object(
        kaggle_host, "_kg", return_value=("push accepted", 0)
    ), mock.patch.object(kaggle_host.time, "time", return_value=1000.0):
        status = kaggle_host.launch("trial", model="fake-model", hours=1)
    info_path = state / "khost_trial" / "info.json"
    info = json.loads(info_path.read_text(encoding="utf-8"))
    assert status == 0
    assert info["hours"] == 1 and info["started_at"] is None
    assert info_path.stat().st_mode & 0o777 == 0o600
    assert any(event["event"] == "submitted" for event in kaggle_host._usage_events())

    payload = "\n".join(
        json.dumps({"message": message})
        for message in (
            "SIM_HOST_STARTED:1100",
            "https://fake-host.trycloudflare.com/v1",
        )
    )
    with mock.patch.object(kaggle_host.urllib.request, "urlopen", return_value=FakeResponse(payload)), mock.patch.object(
        kaggle_host.time, "time", return_value=1200.0
    ), mock.patch.object(
        kaggle_host.subprocess, "run", return_value=mock.Mock(stdout="host added", stderr="", returncode=0)
    ) as run:
        assert kaggle_host.connect("trial") == 0
    info = json.loads(info_path.read_text(encoding="utf-8"))
    assert info["started_at"] == 1100 and info["expires_at"] == 4700
    command = run.call_args.args[0]
    assert "--expires-at" in command and "4700.0" in command

    stopped_payload = payload + "\n" + json.dumps({"message": "SIM_HOST_STOPPED:2900"})
    with mock.patch.object(
        kaggle_host.urllib.request, "urlopen", return_value=FakeResponse(stopped_payload)
    ):
        info = json.loads(info_path.read_text(encoding="utf-8"))
        kaggle_host._sync_usage("trial", info)
    info = json.loads(info_path.read_text(encoding="utf-8"))
    assert info["stopped_at"] == 2900
    assert round(kaggle_host._weekly_usage(now=3000), 3) == 0.5
    count = len(kaggle_host._usage_events())
    with mock.patch.object(
        kaggle_host.urllib.request, "urlopen", return_value=FakeResponse(stopped_payload)
    ):
        kaggle_host._sync_usage("trial", info)
    assert len(kaggle_host._usage_events()) == count

print("Kaggle host fake lifecycle and usage tests: OK")
