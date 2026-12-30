"""QLoRA training with assistant-only loss and COMPLETE/FAILED run markers.

python3 -I train/sft.py STUDENT OUTDIR
"""
import json
import os
import pathlib
import sys
import tempfile
from typing import Any

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from train.data import (
    TrainingDataError,
    assistant_loss_features,
    mask_tool_outputs,
    validate_public_messages,
)


def _messages(row: dict[str, Any]) -> list[dict[str, Any]]:
    if "messages" in row:
        messages = row["messages"]
    elif isinstance(row.get("prompt"), str) and isinstance(row.get("completion"), str):
        messages = [
            {"role": "user", "content": row["prompt"]},
            {"role": "assistant", "content": row["completion"]},
        ]
    else:
        raise TrainingDataError("each JSONL row must contain messages or prompt/completion strings")
    safe = validate_public_messages(messages)
    masked, _ = mask_tool_outputs(safe)
    return masked


def load_training_rows(data_path: str | pathlib.Path, tokenizer: Any, max_length: int = 1024) -> list[dict[str, list[int]]]:
    records = []
    with pathlib.Path(data_path).open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise TrainingDataError(f"invalid JSONL at line {line_number}") from exc
            if not isinstance(row, dict):
                raise TrainingDataError(f"training row {line_number} must be an object")
            records.append(assistant_loss_features(_messages(row), tokenizer, max_length))
    if not records:
        raise TrainingDataError("training dataset is empty")
    return records


def _write_marker(path: pathlib.Path, content: str) -> None:
    if path.is_symlink():
        raise OSError(f"training marker must not be a symlink: {path.name}")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}-", delete=False) as marker:
            temporary = pathlib.Path(marker.name)
            os.chmod(temporary, 0o600)
            marker.write(content + "\n")
            marker.flush()
            os.fsync(marker.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _prepare_run_dir(output: pathlib.Path) -> None:
    if output.is_symlink():
        raise OSError("training output directory must not be a symlink")
    output.mkdir(parents=True, exist_ok=True)
    for name in ("COMPLETE", "FAILED"):
        marker = output / name
        if marker.is_symlink():
            raise OSError(f"training marker must not be a symlink: {name}")
        marker.unlink(missing_ok=True)


def train(
    student: str,
    output_dir: str | pathlib.Path,
    data_path: str | pathlib.Path,
    max_length: int = 1024,
) -> None:
    output = pathlib.Path(output_dir)
    _prepare_run_dir(output)
    try:
        import torch
        from datasets import Dataset
        from peft import LoraConfig, get_peft_model
        from transformers import (
            AutoModelForCausalLM,
            AutoTokenizer,
            BitsAndBytesConfig,
            DataCollatorForSeq2Seq,
            Trainer,
            TrainingArguments,
        )

        model_name = student or "Qwen/Qwen3-8B"
        tokenizer = AutoTokenizer.from_pretrained(model_name)
        rows = load_training_rows(data_path, tokenizer, max_length=max_length)
        dataset = Dataset.from_list(rows)
        model = AutoModelForCausalLM.from_pretrained(
            model_name,
            quantization_config=BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_quant_type="nf4",
                bnb_4bit_compute_dtype=torch.bfloat16,
            ),
            device_map={"": 0},
        )
        model = get_peft_model(
            model,
            LoraConfig(
                r=16,
                lora_alpha=32,
                target_modules="all-linear",
                task_type="CAUSAL_LM",
            ),
        )
        args = TrainingArguments(
            output_dir=str(output),
            num_train_epochs=2,
            per_device_train_batch_size=2,
            gradient_accumulation_steps=8,
            gradient_checkpointing=True,
            learning_rate=1e-4,
            logging_steps=10,
            save_strategy="no",
            bf16=True,
            report_to=[],
        )
        collator = DataCollatorForSeq2Seq(
            tokenizer=tokenizer,
            model=model,
            padding=True,
            label_pad_token_id=-100,
        )
        trainer = Trainer(
            model=model,
            args=args,
            train_dataset=dataset,
            data_collator=collator,
            processing_class=tokenizer,
        )
        trainer.train()
        trainer.model.save_pretrained(output / "adapter")
        _write_marker(
            output / "COMPLETE",
            json.dumps({"status": "complete", "rows": len(rows), "max_length": max_length}),
        )
    except BaseException as exc:
        try:
            _write_marker(
                output / "FAILED",
                json.dumps({"status": "failed", "error_type": type(exc).__name__}),
            )
        except OSError as marker_error:
            raise RuntimeError(f"training failed and FAILED marker could not be written: {marker_error}") from exc
        raise


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    student = args[0] if args else os.environ.get("STUDENT", "Qwen/Qwen3-8B")
    output = args[1] if len(args) > 1 else os.environ.get("OUTDIR", "out_qwen8b")
    data = os.environ.get("DATA", "data/sft.jsonl")
    train(student, output, data, int(os.environ.get("MAX_LENGTH", "1024")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
