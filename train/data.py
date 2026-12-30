"""Privacy checks and loss masks for locally stored agent trajectories."""
import json
import re
from typing import Any

from sim import pool


TOOL_OUTPUT_MASK = "[TOOL_OUTPUT_MASKED]"
_TOOL_RESULT = re.compile(r"^\s*Tool result \([^)]*\):")


class TrainingDataError(ValueError):
    pass


def redact_secrets(value: Any) -> tuple[Any, int]:
    if isinstance(value, str):
        redacted, count = pool.SECRET.subn("[REDACTED]", value)
        return redacted, count
    if isinstance(value, list):
        output = []
        count = 0
        for item in value:
            redacted, replacements = redact_secrets(item)
            output.append(redacted)
            count += replacements
        return output, count
    if isinstance(value, dict):
        output = {}
        count = 0
        for key, item in value.items():
            safe_key, key_count = redact_secrets(key)
            safe_item, item_count = redact_secrets(item)
            output[safe_key] = safe_item
            count += key_count + item_count
        return output, count
    return value, 0


def validate_public_messages(messages: Any) -> list[dict[str, Any]]:
    if not isinstance(messages, list) or not messages:
        raise TrainingDataError("session must contain a non-empty message list")
    if any(not isinstance(message, dict) for message in messages):
        raise TrainingDataError("session messages must be objects")
    roles = [message.get("role") for message in messages]
    if any(role not in {"system", "user", "assistant", "tool"} for role in roles):
        raise TrainingDataError("session contains an unsupported message role")
    if any(message.get("content") is not None and not isinstance(message.get("content"), str) for message in messages):
        raise TrainingDataError("message content must be text or null")
    if "user" not in roles or "assistant" not in roles:
        raise TrainingDataError("session must contain user and assistant messages")

    safe_messages, _ = redact_secrets(messages)
    serialized = json.dumps(safe_messages, ensure_ascii=False, sort_keys=True)
    if pool.SECRET.search(serialized):
        raise TrainingDataError("secret scan did not clear the session")
    if pool.PRIVATE.search(serialized):
        raise TrainingDataError("session looks private; it was not exported")
    if pool.PROTECTED_PATH.search(serialized):
        raise TrainingDataError("session references a protected path; it was not exported")
    return safe_messages


def mask_tool_outputs(messages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    masked = []
    count = 0
    for source in messages:
        message = dict(source)
        content = message.get("content")
        is_tool_result = message.get("role") == "tool" or (
            message.get("role") == "user"
            and isinstance(content, str)
            and _TOOL_RESULT.match(content) is not None
        )
        if is_tool_result:
            message["content"] = TOOL_OUTPUT_MASK
            count += 1
        masked.append(message)
    return masked, count


def assistant_loss_features(messages: list[dict[str, Any]], tokenizer: Any, max_length: int) -> dict[str, list[int]]:
    if isinstance(max_length, bool) or not isinstance(max_length, int) or max_length < 1:
        raise TrainingDataError("max_length must be a positive integer")
    rendered: list[int] = []
    labels: list[int] = []
    history: list[dict[str, Any]] = []
    for message in messages:
        updated_history = [*history, message]
        token_ids = tokenizer.apply_chat_template(
            updated_history,
            tokenize=True,
            add_generation_prompt=False,
        )
        if hasattr(token_ids, "tolist"):
            token_ids = token_ids.tolist()
        if not isinstance(token_ids, list) or any(type(token) is not int for token in token_ids):
            raise TrainingDataError("tokenizer chat template must return a flat token ID list")
        if token_ids[: len(rendered)] != rendered:
            raise TrainingDataError("tokenizer chat template is not prefix-stable across messages")
        delta = token_ids[len(rendered) :]
        rendered = token_ids
        labels.extend(delta if message.get("role") == "assistant" else [-100] * len(delta))
        history = updated_history
    if len(rendered) > max_length:
        raise TrainingDataError(
            f"conversation has {len(rendered)} tokens, exceeding configured max_length={max_length}"
        )
    if not any(label != -100 for label in labels):
        raise TrainingDataError("conversation has no assistant tokens to train")
    return {"input_ids": rendered, "attention_mask": [1] * len(rendered), "labels": labels}
