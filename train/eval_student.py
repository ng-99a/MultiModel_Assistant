"""Held-out check: Qwen3-8B with and without the QLoRA adapter on the 30 bench code items (greedy, no thinking). Batch job, no server."""
import os, pathlib, sys, json
os.environ.setdefault("HF_HOME", str(pathlib.Path(__file__).resolve().parent / "hf"))
sys.path.insert(0, "bench")
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
from peft import PeftModel
import code as C
stu, ad = os.environ.get("STUDENT", "Qwen/Qwen3-8B"), os.environ.get("OUTDIR", "out_qwen8b") + "/adapter"
tok = AutoTokenizer.from_pretrained(stu); tok.padding_side = "left"
m = AutoModelForCausalLM.from_pretrained(stu, quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.bfloat16), device_map={"": 0})
m = PeftModel.from_pretrained(m, ad); m.eval()
its = C.items()
def gen(prompts):
    out = []
    for i in range(0, len(prompts), 6):
        msgs = [tok.apply_chat_template([{"role": "user", "content": p}], tokenize=False, add_generation_prompt=True, enable_thinking=False) for p in prompts[i:i + 6]]
        x = tok(msgs, return_tensors="pt", padding=True).to("cuda")
        with torch.no_grad():
            y = m.generate(**x, max_new_tokens=400, do_sample=False)
        out += tok.batch_decode(y[:, x["input_ids"].shape[1]:], skip_special_tokens=True)
    return out
res = {}
for name in ("base", "tuned"):
    if name == "base":
        with m.disable_adapter():
            rs = gen([i["prompt"] for i in its])
    else:
        rs = gen([i["prompt"] for i in its])
    ok = [bool(i["check"](r)) for i, r in zip(its, rs)]
    lines = [len(C.extract(r).splitlines()) for r in rs]
    res[name] = {"pass": sum(ok), "of": len(ok), "avg_lines": sum(lines) / len(lines), "ok": ok}
    print(name, res[name]["pass"], "/", len(ok), "avg lines", round(res[name]["avg_lines"], 2), flush=True)
json.dump(res, open("eval_student.json", "w"))
