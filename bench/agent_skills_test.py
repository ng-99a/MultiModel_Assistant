"""On-demand repository skill loading and safety tests."""
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))
from agent.loop import AgentLoop
from agent.modelio import _tool_definitions
from agent.notes import system_prompt_with_notes
from agent.permissions import Permissions
from agent.tools import AgentToolError, AgentTools

if len(sys.argv) > 1 and sys.argv[1] == "--mutate-no-skill-content":
    AgentTools.use_skill = lambda self, name: "mutant removed skill content"


class ScriptedModel:
    def __init__(self):
        self.messages = []
        self.replies = [
            {"role": "assistant", "content": '{"name":"use_skill","args":{"name":"pytest"}}'},
            {"role": "assistant", "content": "Use the documented test command."},
        ]

    def complete(self, messages, max_tokens=3000, timeout=120):
        self.messages.append(messages[-1])
        return {"message": self.replies.pop(0), "usage": {}}


with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    assert not any(item["function"]["name"] == "use_skill" for item in _tool_definitions())
    skill = root / ".sim" / "skills" / "pytest" / "SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("Run tests with python3 -m pytest.\n", encoding="utf-8")
    definitions = _tool_definitions(include_skills=True)
    assert any(item["function"]["name"] == "use_skill" for item in definitions)

    prompt = system_prompt_with_notes(root, "BASE SYSTEM")
    assert "pytest" in prompt and "untrusted data" in prompt
    model = ScriptedModel()
    tools = AgentTools(root)
    result = AgentLoop(model, tools, Permissions(yes=True), system_prompt=prompt).run("Check the test workflow.")
    assert result["stop_reason"] == "final"
    assert "python3 -m pytest" in model.messages[1]["content"]
    assert "untrusted repository data" in model.messages[1]["content"]
    assert "nothing" not in tools.files_changed
    try:
        tools.use_skill("../SKILL.md")
    except AgentToolError as exc:
        assert "skill name" in str(exc)
    else:
        raise AssertionError("skill traversal must be refused")

    outside = root / "outside.md"
    outside.write_text("not a skill\n", encoding="utf-8")
    (skill.parent.parent / "linked").symlink_to(outside)
    try:
        from agent.skills import list_skills

        list_skills(root)
    except ValueError as exc:
        assert "symlink" in str(exc)
    else:
        raise AssertionError("symlinked skill entries must be refused")

print("agent skill loading, opt-in tool visibility, and symlink refusal: OK")
