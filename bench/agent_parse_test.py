"""Parser format, schema, and malformed-reply tests."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))
from agent.parse import ActionParseError, parse_reply

if len(sys.argv) > 1 and sys.argv[1] == "--mutate-no-fallback":
    original_parse_reply = parse_reply

    def structured_only(message):
        if "tool_calls" not in message:
            raise ActionParseError("mutation disabled the text-format fallback")
        return original_parse_reply(message)

    parse_reply = structured_only


def expect_error(message, label):
    try:
        parse_reply(message)
    except ActionParseError as exc:
        assert str(exc)
        print("PASS " + label)
    else:
        raise AssertionError(label)


expected = {"name": "read_file", "args": {"path": "note.txt"}, "id": ""}
structured = {
    "tool_calls": [
        {
            "id": "call-1",
            "type": "function",
            "function": {"name": "read_file", "arguments": '{"path":"note.txt"}'},
        }
    ]
}
assert parse_reply(structured)[0][0]["args"] == expected["args"]
print("PASS structured tool_calls")
assert parse_reply({"content": '```json\n{"name":"read_file","args":{"path":"note.txt"}}\n```'})[0][0]["args"] == expected["args"]
print("PASS fenced JSON")
assert parse_reply({"content": '{"name":"read_file","args":{"path":"note.txt"}}'})[0][0]["args"] == expected["args"]
print("PASS bare JSON")
assert parse_reply({"content": '{"name":"move_file","args":{"src":"old.txt","dst":"new.txt"}}'})[0][0]["name"] == "move_file"
print("PASS move_file schema")
assert parse_reply({"content": "Done."}) == ([], "Done.")
print("PASS plain final response")

expect_error({"content": 'Read this action: {"name":"read_file","args":{"path":"x"}}'}, "rejects JSON embedded in prose")
expect_error({"content": '{"name":"read_file","args":{"file":"note.txt"}}'}, "rejects wrong argument names")
expect_error({"content": '{"name":"edit_file","args":{"path":"x","old_string":"x"}}'}, "rejects missing required fields")
expect_error(
    {
        "tool_calls": [
            structured["tool_calls"][0],
            structured["tool_calls"][0],
        ]
    },
    "rejects multiple calls in a reply",
)
expect_error({"content": ""}, "rejects empty reply with no call")
print("agent parser: 9 checks")
