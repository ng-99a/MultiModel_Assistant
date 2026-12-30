"""Cloud model access requires opt-in, HTTPS, configured credentials, and privacy filtering."""
import contextlib
import io
import json
import pathlib
import sys
import tempfile
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sim import chat
from sim.agent import cli, modelio

PoolError = modelio.pool.PoolError


def enable_cloud(root, candidates):
    sim_dir = root / ".sim"
    sim_dir.mkdir(exist_ok=True)
    providers = {provider: {"allow_code": True} for provider, _ in candidates}
    config = {
        "version": 1,
        "cloud_enabled": True,
        "default_route": "hybrid",
        "providers": providers,
        "agent_candidates": [
            {"provider": provider, "model": model, "supports_tool_calls": True}
            for provider, model in candidates
        ],
        "budgets": {
            "per_task": {"requests": 3, "tokens": 1000},
            "per_day": {"requests": 10, "tokens": 5000},
        },
        "escalation": {"same_action_repeats": None, "failed_tool_errors": None},
        "handoff_history": "compact",
    }
    (sim_dir / "routing.json").write_text(json.dumps(config), encoding="utf-8")


cloud_repo_temp = tempfile.TemporaryDirectory()
cloud_repo = pathlib.Path(cloud_repo_temp.name)
enable_cloud(cloud_repo, [("agent-cloud", "test-cloud"), ("a", "c")])

try:
    modelio.ModelIO("inkling-2-mini", allow_cloud=True, repo_root=cloud_repo)
except modelio.ModelIOError as exc:
    assert "routing is disabled" in str(exc)
else:
    raise AssertionError("cloud model ran without a valid repository opt-in")

try:
    modelio.ModelIO("inkling-2-mini")
except modelio.ModelIOError as exc:
    assert "--allow-cloud" in str(exc)
else:
    raise AssertionError("agent accepted a cloud-tier model")

for endpoint in ("https://api.example.com/v1", "http://192.168.1.20:8080/v1"):
    try:
        modelio.ModelIO("loyal", base_url=endpoint)
    except modelio.ModelIOError as exc:
        assert "--allow-cloud" in str(exc)
    else:
        raise AssertionError(f"agent accepted a non-loopback endpoint: {endpoint}")

local = modelio.ModelIO("loyal", base_url="http://127.0.0.1:8080/v1")
assert local.base_url == "http://127.0.0.1:8080/v1"

cloud_entry = {"tier": "cloud", "api": "ollama", "native_tools": True, "ctx": 4096}
with mock.patch.dict(modelio.models.REG, {"test-cloud": cloud_entry}):
    with mock.patch.object(
        modelio.models,
        "conn",
        return_value=("https://provider.example/v1", "test-token-not-real"),
    ):
        try:
            modelio.ModelIO("test-cloud", repo_root=cloud_repo)
        except modelio.ModelIOError as exc:
            assert "--allow-cloud" in str(exc)
        else:
            raise AssertionError("cloud model did not require explicit opt-in")

        cloud = modelio.ModelIO(
            "test-cloud",
            allow_cloud=True,
            repo_root=cloud_repo,
        )
        assert cloud.is_cloud
        assert cloud.base_url == "https://provider.example/v1"
        assert cloud.api == "openai"
        provider = cloud.pool.cfg["providers"]["agent-cloud"]
        assert provider["base_url"] == "https://provider.example/v1"
        assert provider["keys"][0]["key"] == "test-token-not-real"

        overridden = modelio.ModelIO(
            "test-cloud",
            base_url="https://compatible.example/v1",
            allow_cloud=True,
            repo_root=cloud_repo,
        )
        assert overridden.base_url == "https://compatible.example/v1"

        for content in (
            "The token is sk-abcdefghijklmnopqrstuvwxyz123456",
            "This file contains a private key.",
        ):
            try:
                cloud.complete([{"role": "user", "content": content}])
            except PoolError as exc:
                assert "blocked" in str(exc)
            else:
                raise AssertionError("private-pattern content reached the cloud pool")

        try:
            modelio.ModelIO(
                "test-cloud",
                base_url="http://provider.example/v1",
                allow_cloud=True,
                repo_root=cloud_repo,
            )
        except modelio.ModelIOError as exc:
            assert "HTTPS" in str(exc)
        else:
            raise AssertionError("cloud endpoint accepted plaintext HTTP")

        try:
            modelio.ModelIO(
                "test-cloud",
                base_url="https://user:password@provider.example/v1",
                allow_cloud=True,
                repo_root=cloud_repo,
            )
        except modelio.ModelIOError as exc:
            assert "must not embed credentials" in str(exc)
        else:
            raise AssertionError("cloud endpoint accepted credentials embedded in its URL")

    with mock.patch.object(modelio.models, "conn", return_value=None):
        try:
            modelio.ModelIO("test-cloud", allow_cloud=True, repo_root=cloud_repo)
        except modelio.ModelIOError as exc:
            assert "credentials are not configured" in str(exc)
        else:
            raise AssertionError("cloud model started without configured credentials")

try:
    modelio.ModelIO("loyal", base_url="https://provider.example/v1", allow_cloud=True)
except modelio.ModelIOError as exc:
    assert "cloud-tier model with credentials" in str(exc)
else:
    raise AssertionError("local model used a remote endpoint without cloud credentials")

class FakePool:
    def __init__(self):
        self.request = None
        self.cfg = {"providers": {"a": {}}}
        self.validations = 0
        self.checks = []

    def ask(self, prompt, **request):
        request["prompt"] = prompt
        self.request = request
        return {"text": "ok", "tool_calls": [], "usage": {}, "model": "test"}

    def validate_payload(self, model, messages, **kwargs):
        self.validations += 1
        return 7


class FakeBudget:
    def __init__(self):
        self.checks = []

    def check(self, provider, model, input_tokens, max_tokens):
        self.checks.append((provider, model, input_tokens, max_tokens))

    def reserve(self, provider, model, input_tokens, max_tokens):
        self.checks.append((provider, model, input_tokens, max_tokens))


try:
    modelio.ModelIO("pool:code")
except modelio.ModelIOError as exc:
    assert "--allow-cloud" in str(exc)
else:
    raise AssertionError("provider pool started without explicit opt-in")

fake_pool = FakePool()
with mock.patch.object(modelio.pool, "Pool", return_value=fake_pool):
    routed = modelio.ModelIO("pool:code", allow_cloud=True, repo_root=cloud_repo)
    routed.request_guard = FakeBudget()
    dry_run = routed.dry_run([{"role": "user", "content": "implement a function"}], max_tokens=50)
    assert dry_run == [{
        "provider": "a",
        "model": "c",
        "estimated_input_tokens": 7,
        "reserved_output_tokens": 50,
    }]
    assert fake_pool.validations == 1 and len(routed.request_guard.checks) == 1
    result = routed.complete([{"role": "user", "content": "implement a function"}])
    assert result["message"]["content"] == "ok"
    assert fake_pool.request["task"] == "code"
    assert fake_pool.request["candidates"] == [("a", "c")]
    assert fake_pool.request["allow_private"] is False
    assert fake_pool.request["allow_empty_response"] is False

class StubModel:
    def __init__(self, model_name, base_url=None, allow_cloud=False, repo_root=None):
        self.model_name = model_name
        self.is_cloud = model_name == "pool"
        self.ctx = 4096


class StubAgentLoop:
    def __init__(self, model, tools, permissions, **kwargs):
        assert model.active_route == "cloud" and model.cloud.is_cloud
        assert tools is not None and permissions is not None
        assert "session" in kwargs

    def run(self, task):
        assert task == "read only"
        return {"status": "completed", "answer": "ok"}


with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    task = root / "task.md"
    task.write_text("read only", encoding="utf-8")
    enable_cloud(root, [("test-provider", "test-model")])
    stdout, stderr = io.StringIO(), io.StringIO()
    with mock.patch.object(cli, "ModelIO", StubModel), mock.patch.object(cli, "AgentLoop", StubAgentLoop):
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            status = cli.main([
                "--headless", "--task", str(task), "--repo", str(root),
                "--model", "loyal", "--allow-cloud", "--route", "cloud",
            ])
    assert status == 0
    assert "Cloud route active" in stderr.getvalue()
    assert '"status": "completed"' in stdout.getvalue()

class LocalAgentLoop:
    def __init__(self, model, tools, permissions, **kwargs):
        assert model.model_name == "loyal"
        assert not hasattr(model, "active_route")

    def run(self, task):
        assert task == "read only"
        return {"status": "completed", "answer": "local only"}


with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    task = root / "task.md"
    task.write_text("read only", encoding="utf-8")
    constructed = []

    def local_model_factory(model_name, **kwargs):
        constructed.append(model_name)
        return StubModel(model_name, **kwargs)

    with mock.patch.object(cli, "ModelIO", local_model_factory), mock.patch.object(
        cli, "AgentLoop", LocalAgentLoop
    ):
        with contextlib.redirect_stdout(io.StringIO()):
            status = cli.main([
                "--headless", "--task", str(task), "--repo", str(root),
                "--model", "loyal", "--route", "local", "--allow-cloud",
            ])
    assert status == 0 and constructed == ["loyal"]

class HybridWithoutCloudOptInLoop:
    def __init__(self, model, tools, permissions, **kwargs):
        assert model.active_route == "local"
        assert model.cloud is None
        assert model.cloud_unavailable_reason == "this run did not include --allow-cloud"

    def run(self, task):
        assert task == "read only"
        return {"status": "completed", "answer": "local only"}


with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    task = root / "task.md"
    task.write_text("read only", encoding="utf-8")
    enable_cloud(root, [("test-provider", "test-model")])
    constructed = []

    def local_model_factory(model_name, **kwargs):
        constructed.append(model_name)
        return StubModel(model_name, **kwargs)

    with mock.patch.object(cli, "ModelIO", local_model_factory), mock.patch.object(
        cli, "AgentLoop", HybridWithoutCloudOptInLoop
    ):
        with contextlib.redirect_stdout(io.StringIO()):
            status = cli.main([
                "--headless", "--task", str(task), "--repo", str(root),
                "--model", "loyal", "--route", "hybrid",
            ])
    assert status == 0 and constructed == ["loyal"]

with mock.patch.object(chat, "interactive_repl", return_value=0) as repl:
    assert chat.main(["--model", "pool:code", "--allow-cloud"]) == 0
    assert repl.call_args.kwargs["allow_cloud"] is True

print("agent model access policy: OK")
