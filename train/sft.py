"""QLoRA of the student on data/sft.jsonl. python sft.py STUDENT OUTDIR"""
import os, pathlib
os.environ.setdefault("HF_HOME", str(pathlib.Path(__file__).resolve().parent / "hf"))
import json, sys, torch
from datasets import Dataset
from peft import LoraConfig
from trl import SFTConfig, SFTTrainer
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
stu, out = os.environ.get("STUDENT", "Qwen/Qwen3-8B"), os.environ.get("OUTDIR", "out_qwen8b")
os.makedirs(out, exist_ok=True)
tok = AutoTokenizer.from_pretrained(stu)
rows = [json.loads(l) for l in open(os.environ.get("DATA", "data/sft.jsonl"))]
ds = Dataset.from_list([{"messages": [{"role": "user", "content": r["prompt"]}, {"role": "assistant", "content": r["completion"]}]} for r in rows])
m = AutoModelForCausalLM.from_pretrained(stu, quantization_config=BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.bfloat16), device_map={"": 0})
cfg = SFTConfig(output_dir=out, num_train_epochs=2, per_device_train_batch_size=2, gradient_accumulation_steps=8, gradient_checkpointing=True, learning_rate=1e-4, logging_steps=10, save_strategy="no", bf16=True, max_length=1024, report_to=[])
t = SFTTrainer(model=m, args=cfg, train_dataset=ds, processing_class=tok, peft_config=LoraConfig(r=16, lora_alpha=32, target_modules="all-linear", task_type="CAUSAL_LM"))
t.train()
t.model.save_pretrained(out + "/adapter")
open(out + "/COMPLETE", "w").write("ok")
