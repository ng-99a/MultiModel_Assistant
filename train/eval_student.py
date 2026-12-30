"""Paired base/adapter evaluation on the fixed held-out code set.

python3 -I train/eval_student.py --out train/results/phase5-eval.json
python3 -I train/eval_student.py --out train/results/phase5-eval.json \
  --compare train/results/phase5-base.json --compare-variant base
"""
import argparse
import hashlib
import json
import math
import os
import pathlib
import statistics
import sys
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[1]


def sign_test(wins: int, losses: int) -> float:
    pairs = wins + losses
    if not pairs:
        return 1.0
    tail = sum(math.comb(pairs, index) for index in range(min(wins, losses) + 1))
    return min(1.0, 2 * tail / (2**pairs))


def majority(items: list[dict[str, Any]]) -> dict[str, bool]:
    result = {}
    for item in items:
        trials = item.get("trials")
        if not isinstance(trials, list) or not trials or any(type(value) is not bool for value in trials):
            raise ValueError(f"invalid trial results for item {item.get('id')!r}")
        result[item["id"]] = 2 * sum(trials) > len(trials)
    return result


def compare_variants(
    baseline: list[dict[str, Any]],
    candidate: list[dict[str, Any]],
) -> dict[str, Any]:
    before = majority(baseline)
    after = majority(candidate)
    if set(before) != set(after):
        raise ValueError("cannot compare evaluations with different held-out task IDs")
    wins = sorted(task_id for task_id in before if after[task_id] and not before[task_id])
    losses = sorted(task_id for task_id in before if before[task_id] and not after[task_id])
    return {
        "baseline_solved": sum(before.values()),
        "candidate_solved": sum(after.values()),
        "gained": wins,
        "lost": losses,
        "sign_test_p": sign_test(len(wins), len(losses)),
    }


def _fingerprint(items: list[dict[str, Any]], seed: str) -> str:
    digest = hashlib.sha256(seed.encode("utf-8"))
    digest.update((ROOT / "bench" / "code.py").read_bytes().replace(b"\r\n", b"\n"))
    digest.update(json.dumps([item["id"] for item in items], sort_keys=True).encode("utf-8"))
    return digest.hexdigest()[:16]


def _model_items(name: str, values: list[list[bool]], responses: list[list[str]], items: list[dict[str, Any]]) -> dict[str, Any]:
    results = []
    for index, item in enumerate(items):
        trials = values[index]
        results.append(
            {
                "id": item["id"],
                "trials": trials,
                "solved": 2 * sum(trials) > len(trials),
                "mean_lines": round(
                    statistics.mean(len(response.splitlines()) for response in responses[index]),
                    2,
                ),
            }
        )
    solved = sum(item["solved"] for item in results)
    return {"name": name, "solved": solved, "of": len(results), "items": results}


def run_evaluation(
    items: list[dict[str, Any]],
    generate: Any,
    trials: int,
    disable_adapter: Any,
    enable_adapter: Any,
) -> dict[str, Any]:
    prompts = [item["prompt"] for item in items]
    responses: dict[str, list[list[str]]] = {"base": [[] for _ in items], "tuned": [[] for _ in items]}
    results: dict[str, list[list[bool]]] = {"base": [[] for _ in items], "tuned": [[] for _ in items]}

    for variant, context in (("base", disable_adapter), ("tuned", enable_adapter)):
        with context():
            for _ in range(trials):
                predictions = generate(prompts)
                if len(predictions) != len(items):
                    raise ValueError("model returned a different number of predictions than held-out tasks")
                for index, (item, prediction) in enumerate(zip(items, predictions, strict=True)):
                    responses[variant][index].append(prediction)
                    results[variant][index].append(bool(item["check"](prediction)))

    base = _model_items("base", results["base"], responses["base"], items)
    tuned = _model_items("tuned", results["tuned"], responses["tuned"], items)
    return {
        "schema": 1,
        "fingerprint": _fingerprint(items, os.environ.get("BENCH_SEED", "0")),
        "seed": os.environ.get("BENCH_SEED", "0"),
        "trials": trials,
        "base": base,
        "tuned": tuned,
        "comparison": compare_variants(base["items"], tuned["items"]),
    }


def compare_report(report: dict[str, Any], baseline: dict[str, Any], baseline_variant: str) -> dict[str, Any]:
    if baseline.get("fingerprint") != report["fingerprint"]:
        raise ValueError("cannot compare: held-out task set, grader, or seed differs")
    if baseline.get("trials") != report["trials"]:
        raise ValueError("cannot compare: trial counts differ")
    reference = baseline.get(baseline_variant)
    if not isinstance(reference, dict) or not isinstance(reference.get("items"), list):
        raise ValueError(f"baseline has no {baseline_variant!r} results")
    return compare_variants(reference["items"], report["tuned"]["items"])


def _load_runtime(student: str, adapter_dir: pathlib.Path) -> tuple[Any, Any, Any]:
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    tokenizer = AutoTokenizer.from_pretrained(student)
    tokenizer.padding_side = "left"
    model = AutoModelForCausalLM.from_pretrained(
        student,
        quantization_config=BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_compute_dtype=torch.bfloat16,
        ),
        device_map={"": 0},
    )
    model = PeftModel.from_pretrained(model, adapter_dir)
    model.eval()
    return torch, tokenizer, model


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare a base model and its QLoRA adapter on held-out code tasks")
    parser.add_argument("--student", default=os.environ.get("STUDENT", "Qwen/Qwen3-8B"))
    parser.add_argument("--adapter", default=os.environ.get("OUTDIR", "out_qwen8b") + "/adapter")
    parser.add_argument("--trials", type=int, default=3)
    parser.add_argument("--out", required=True, help="new JSON report path")
    parser.add_argument("--compare", help="previous report with the same task fingerprint and trial count")
    parser.add_argument("--compare-variant", choices=("base", "tuned"), default="base")
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args(argv)
    if args.trials < 1 or args.trials % 2 == 0:
        parser.error("--trials must be a positive odd number")
    output = pathlib.Path(args.out)
    if output.exists() and not args.overwrite:
        parser.error(f"{output} exists; choose a new path or pass --overwrite")

    sys.path.insert(0, str(ROOT / "bench"))
    import code as code_tasks

    items = code_tasks.items()
    torch, tokenizer, model = _load_runtime(args.student, pathlib.Path(args.adapter))

    def generate(prompts: list[str]) -> list[str]:
        responses = []
        for start in range(0, len(prompts), 6):
            batch = prompts[start : start + 6]
            messages = [
                tokenizer.apply_chat_template(
                    [{"role": "user", "content": prompt}],
                    tokenize=False,
                    add_generation_prompt=True,
                    enable_thinking=False,
                )
                for prompt in batch
            ]
            tokens = tokenizer(messages, return_tensors="pt", padding=True).to("cuda")
            with torch.no_grad():
                generated = model.generate(
                    **tokens,
                    max_new_tokens=400,
                    do_sample=False,
                )
            responses.extend(
                tokenizer.batch_decode(
                    generated[:, tokens["input_ids"].shape[1] :],
                    skip_special_tokens=True,
                )
            )
        return responses

    report = run_evaluation(
        items,
        generate,
        args.trials,
        model.disable_adapter,
        lambda: _NullContext(),
    )
    if args.compare:
        baseline = json.loads(pathlib.Path(args.compare).read_text(encoding="utf-8"))
        report["external_comparison"] = compare_report(report, baseline, args.compare_variant)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(
        f"base {report['base']['solved']}/{report['base']['of']} -> "
        f"tuned {report['tuned']['solved']}/{report['tuned']['of']}; "
        f"paired sign-test p={report['comparison']['sign_test_p']:.3f}"
    )
    if "external_comparison" in report:
        external = report["external_comparison"]
        print(
            f"external comparison: {external['baseline_solved']} -> {external['candidate_solved']}; "
            f"p={external['sign_test_p']:.3f}"
        )
    return 0


class _NullContext:
    def __enter__(self) -> None:
        return None

    def __exit__(self, *_: Any) -> None:
        return None


if __name__ == "__main__":
    raise SystemExit(main())
