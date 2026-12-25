# -*- coding: utf-8 -*-
"""Ziddu Tanglish LoRA fine-tune of Qwen2.5-3B-Instruct -> ziddu-vendor-3b-q4_k_m.gguf + Modelfile.gguf
(free Google Colab T4: 3 epochs over the 5,400-example dataset; about 15 min on an L4 / A100, 25-35 min on a T4 -
set ZIDDU_EPOCHS=2 for a faster run)

HOW TO RUN (one click):
  1. colab.research.google.com -> New notebook -> Runtime -> Change runtime type -> T4 GPU.
  2. Upload this file and ziddu_tanglish_train.jsonl (Files panel on the left), then run in a cell:
         !python finetune_ziddu_tanglish.py
     (or paste this file into a cell; the "# %%" markers split it into cells in VS Code / Jupyter).
  3. Download ziddu-vendor-3b-q4_k_m.gguf (~1.9 GB) and Modelfile.gguf into D:\\vendor_slm\\training (the script
     offers the download at the end; Modelfile.gguf replaces the previous one; the old .gguf can then be deleted).

ON THE PC (D:\\vendor_slm\\training):
         ollama create ziddu-tanglish -f Modelfile.gguf
     then restart web.py --dev (config.MODEL / SLM_MODEL = ziddu-tanglish, the default).

Options (environment variables):
  ZIDDU_BASE    unsloth/Qwen2.5-3B-Instruct-bnb-4bit (default = Qwen/Qwen2.5-3B-Instruct, 4-bit for the T4);
                unsloth/Qwen2.5-1.5B-Instruct-bnb-4bit for the small, faster model
  ZIDDU_EPOCHS  3       ZIDDU_DATA  ziddu_tanglish_train.jsonl       ZIDDU_OUT  ziddu-vendor-3b
  ZIDDU_BATCH   16 (per step; lower it to 8 if the GPU runs out of memory)
"""
# %% 0. install (Colab only; skipped elsewhere if unsloth is already installed)
import importlib.util
import os
import subprocess
import sys

if importlib.util.find_spec("unsloth") is None:
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "unsloth"])

# %% 1. settings
import glob
import inspect
import json
import random
import shutil
import time

BASE = os.getenv("ZIDDU_BASE", "unsloth/Qwen2.5-3B-Instruct-bnb-4bit")     # Qwen/Qwen2.5-3B-Instruct, pre-quantized
DATA = os.getenv("ZIDDU_DATA", "ziddu_tanglish_train.jsonl")
OUT = os.getenv("ZIDDU_OUT", "ziddu-vendor-3b")
EPOCHS = float(os.getenv("ZIDDU_EPOCHS", "3"))
BATCH = int(os.getenv("ZIDDU_BATCH", "16"))
MAX_LEN = 768                     # the longest example is ~840 characters (~400 tokens): short sequences train faster
GGUF_NAME = f"{OUT}-q4_k_m.gguf"
QWEN3 = "qwen3" in BASE.lower()

if not os.path.exists(DATA):
    try:                                     # Colab: ask for the file
        from google.colab import files
        print(f"Upload {DATA}:")
        files.upload()
    except ImportError:
        sys.exit(f"{DATA} not found - put it next to this script.")

# %% 2. data: Alpaca (instruction / input / output) -> ChatML conversations, 4% held out to check routing
rows = [json.loads(l) for l in open(DATA, encoding="utf-8") if l.strip()]
random.Random(7).shuffle(rows)
n_eval = max(40, len(rows) // 25)
eval_rows, train_rows = rows[:n_eval], rows[n_eval:]
print(f"{len(train_rows)} training examples, {len(eval_rows)} held out")

# %% 3. model: 4-bit base + LoRA adapters
from unsloth import FastLanguageModel  # noqa: E402  (must be imported before transformers / trl)
from unsloth.chat_templates import train_on_responses_only  # noqa: E402
import torch  # noqa: E402
from datasets import Dataset  # noqa: E402
from trl import SFTConfig, SFTTrainer  # noqa: E402

model, tokenizer = FastLanguageModel.from_pretrained(model_name=BASE, max_seq_length=MAX_LEN, load_in_4bit=True,
                                                     dtype=None)
model = FastLanguageModel.get_peft_model(
    model, r=32, lora_alpha=64, lora_dropout=0, bias="none",          # 3B: a wider adapter for 5 tasks x 3 languages
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    use_gradient_checkpointing="unsloth", random_state=3407)


def chatml(r: dict, with_answer: bool = True) -> str:
    msgs = [{"role": "system", "content": r["instruction"]}, {"role": "user", "content": r["input"]}]
    if with_answer:
        msgs.append({"role": "assistant", "content": r["output"]})
    kw = {"enable_thinking": False} if QWEN3 else {}
    return tokenizer.apply_chat_template(msgs, tokenize=False, add_generation_prompt=not with_answer, **kw)


train_ds = Dataset.from_list([{"text": chatml(r)} for r in train_rows])

# %% 4. train (only the assistant's answers are learned, not the prompts)
cfg = dict(dataset_text_field="text", max_seq_length=MAX_LEN, per_device_train_batch_size=BATCH,
           gradient_accumulation_steps=1, num_train_epochs=EPOCHS, learning_rate=1.5e-4, warmup_steps=30,
           lr_scheduler_type="linear", optim="adamw_8bit", weight_decay=0.01, logging_steps=10, seed=3407,
           fp16=not torch.cuda.is_bf16_supported(), bf16=torch.cuda.is_bf16_supported(), output_dir="outputs",
           report_to="none", save_strategy="no")
cfg = {k: v for k, v in cfg.items() if k in inspect.signature(SFTConfig).parameters or k == "max_seq_length"}
if "max_seq_length" not in inspect.signature(SFTConfig).parameters:       # newer trl calls it max_length
    cfg["max_length"] = cfg.pop("max_seq_length")
tok_arg = "processing_class" if "processing_class" in inspect.signature(SFTTrainer).parameters else "tokenizer"
trainer = SFTTrainer(model=model, train_dataset=train_ds, args=SFTConfig(**cfg), **{tok_arg: tokenizer})
trainer = train_on_responses_only(trainer, instruction_part="<|im_start|>user\n",
                                  response_part="<|im_start|>assistant\n")
t0 = time.time()
trainer.train()
print(f"trained in {(time.time() - t0) / 60:.1f} min")

# %% 5. quick check on the held-out examples (routing / flow / kind accuracy + a few answers)
FastLanguageModel.for_inference(model)


def generate(r: dict, max_new: int = 160) -> str:
    ids = tokenizer(chatml(r, with_answer=False), return_tensors="pt").to(model.device)
    out = model.generate(**ids, max_new_tokens=max_new, do_sample=False, temperature=None, top_p=None)
    text = tokenizer.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True)
    return text.replace("<think>", "").replace("</think>", "").strip()


route = [r for r in eval_rows if r["output"] in ("secretary", "hr", "sales", "accounting", "admin")]
ok = sum(generate(r, 4).split()[0:1] == [r["output"]] for r in route)
print(f"routing on held-out messages: {ok}/{len(route)} correct")
short = [r for r in eval_rows if r["output"] in ("ANSWER", "smalltalk", "advice", "question") or r["output"].startswith("NEW:")]
ok2 = sum(generate(r, 8).strip() == r["output"] for r in short)
print(f"flow ANSWER/NEW + small talk / advice / question on held-out messages: {ok2}/{len(short)} correct")
for r in [r for r in eval_rows if r not in route and r not in short][:6]:
    print(f"\nIN : {r['input'][:120]}\nOUT: {generate(r)[:200]}\nREF: {r['output'][:200]}")

# %% 6. export: GGUF q4_k_m + Modelfile for Ollama
model.save_pretrained_gguf(OUT, tokenizer, quantization_method="q4_k_m")
found = sorted(glob.glob(f"{OUT}*/**/*.gguf", recursive=True) + glob.glob(f"{OUT}*.gguf") + glob.glob("*.gguf"),
               key=lambda p: ("q4_k_m" not in p.lower(), len(p)))
found = [p for p in found if os.path.basename(p) != GGUF_NAME] or found
if not found:
    sys.exit("No .gguf was written - see the messages above.")
shutil.copy(found[0], GGUF_NAME)
print(f"GGUF: {GGUF_NAME} ({os.path.getsize(GGUF_NAME) / 1e9:.2f} GB)")

MODELFILE = f'''# Ziddu vendor assistant - LoRA fine-tune of {BASE} on Tanglish shop talk
FROM ./{GGUF_NAME}
TEMPLATE """{{{{- if .System }}}}<|im_start|>system
{{{{ .System }}}}<|im_end|>
{{{{ end }}}}{{{{- range $i, $_ := .Messages }}}}{{{{- $last := eq (len (slice $.Messages $i)) 1 }}}}
{{{{- if eq .Role "user" }}}}<|im_start|>user
{{{{ .Content }}}}<|im_end|>
{{{{ else if eq .Role "assistant" }}}}<|im_start|>assistant
{{{{ .Content }}}}{{{{ if not $last }}}}<|im_end|>
{{{{ end }}}}{{{{ end }}}}{{{{- if and (ne .Role "assistant") $last }}}}<|im_start|>assistant
{{{{ end }}}}{{{{- end }}}}"""
SYSTEM """You are the Ziddu vendor assistant: a warm, trusted business partner of a small restaurant owner in Tamil Nadu. You understand Tamil, Tanglish and English. Copy every number and name exactly and never invent data."""
PARAMETER temperature 0.2
PARAMETER top_p 0.9
PARAMETER top_k 20
PARAMETER repeat_penalty 1.1
PARAMETER num_ctx 4096
PARAMETER stop <|im_start|>
PARAMETER stop <|im_end|>
'''
with open("Modelfile.gguf", "w", encoding="utf-8") as f:   # not "Modelfile": that name is the PC's prompt-only model
    f.write(MODELFILE)
print("Modelfile.gguf written. On the PC:  ollama create ziddu-tanglish -f Modelfile.gguf")

try:
    from google.colab import files
    files.download(GGUF_NAME)
    files.download("Modelfile.gguf")
except ImportError:
    pass
