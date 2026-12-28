# -*- coding: utf-8 -*-
"""Ziddu Tanglish 7B: Unsloth 4-bit LoRA of Qwen2.5-7B-Instruct on a FREE Google Colab T4 (15 GB)
-> ziddu-tanglish-7b-q4_k_m.gguf (~4.7 GB) + Modelfile.7b.gguf

ONE-CLICK RUN
  1. colab.research.google.com -> New notebook -> Runtime -> Change runtime type -> T4 GPU -> Save.
  2. Files panel (left) -> upload train_qwen7b_colab.py and ziddu_tanglish_7b_train.jsonl
     (from D:\\vendor_slm\\training\\ on the PC).
  3. In a cell:   !python train_qwen7b_colab.py
     It asks once to connect Google Drive: checkpoints go to MyDrive/ziddu7b, so a Colab disconnect loses at most
     ~15 minutes. Run the same cell again after a disconnect: it resumes from the last checkpoint.
  4. At the end it downloads ziddu-tanglish-7b-q4_k_m.gguf and Modelfile.7b.gguf (also copied to MyDrive/ziddu7b).

TIME ON A T4 (35,578 rows, ~350 tokens each): about 2-2.5 h per epoch. The default is 1 epoch (the dataset is
large and repetitive enough; more epochs mostly memorise templates). A quick trial first: ZIDDU_MAX_STEPS=60.

MEMORY (why it fits in 15 GB): 4-bit base (~5.5 GB) + LoRA r=16 + Unsloth gradient checkpointing + batch 2 x
accumulation 8 (= 16 per step) + 1,024-token rows. Out of memory anyway: ZIDDU_BATCH=1 ZIDDU_ACCUM=16.
GGUF EXPORT needs ~12 GB of system RAM: if the Colab RAM runs out there, start a NEW runtime and run
    !ZIDDU_EXPORT_ONLY=1 python train_qwen7b_colab.py
which only loads the saved adapter from Drive and exports.

ON THE PC (D:\\vendor_slm\\training), try it next to the 3B model first:
    ollama create ziddu-tanglish-7b -f Modelfile.7b.gguf
    set SLM_MODEL=ziddu-tanglish-7b   (then restart web.py --dev and run the tests)
and only when it is better, replace the live one:
    ollama create ziddu-tanglish -f Modelfile.7b.gguf

Options (environment variables)
  ZIDDU_BASE   unsloth/Qwen2.5-7B-Instruct-bnb-4bit   ZIDDU_DATA  ziddu_tanglish_7b_train.jsonl
  ZIDDU_EPOCHS 1     ZIDDU_BATCH 2     ZIDDU_ACCUM 8     ZIDDU_MAX_STEPS 0 (= the full epochs)
  ZIDDU_LR 1e-4      ZIDDU_RANK 16     ZIDDU_DRIVE 1 (0 = keep everything on the Colab disk only)
  ZIDDU_EXPORT_ONLY 0 (1 = skip training, export the saved adapter)
"""
# %% 0. install (Colab only; skipped when unsloth is already there)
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

BASE = os.getenv("ZIDDU_BASE", "unsloth/Qwen2.5-7B-Instruct-bnb-4bit")
DATA = os.getenv("ZIDDU_DATA", "ziddu_tanglish_7b_train.jsonl")
EPOCHS = float(os.getenv("ZIDDU_EPOCHS", "1"))
BATCH = int(os.getenv("ZIDDU_BATCH", "2"))
ACCUM = int(os.getenv("ZIDDU_ACCUM", "8"))
MAX_STEPS = int(os.getenv("ZIDDU_MAX_STEPS", "0"))
LR = float(os.getenv("ZIDDU_LR", "1e-4"))
RANK = int(os.getenv("ZIDDU_RANK", "16"))
EXPORT_ONLY = os.getenv("ZIDDU_EXPORT_ONLY", "0") == "1"
MAX_LEN = 1024                    # the longest row is ~1,000 characters of instruction + input (~500 tokens)
GGUF_NAME = "ziddu-tanglish-7b-q4_k_m.gguf"
MODELFILE_NAME = "Modelfile.7b.gguf"

WORK = "/content/ziddu7b" if os.path.isdir("/content") else "ziddu7b"
if os.getenv("ZIDDU_DRIVE", "1") == "1":
    try:
        from google.colab import drive
        drive.mount("/content/drive")
        WORK = "/content/drive/MyDrive/ziddu7b"
    except Exception as e:                          # not on Colab, or Drive refused: local disk only
        print(f"(no Google Drive: {e}; checkpoints stay on this machine)")
os.makedirs(WORK, exist_ok=True)
CKPT, ADAPTER = os.path.join(WORK, "checkpoints"), os.path.join(WORK, "lora_adapter")

if not EXPORT_ONLY and not os.path.exists(DATA):
    if os.path.exists(os.path.join(WORK, DATA)):
        DATA = os.path.join(WORK, DATA)
    else:
        try:
            from google.colab import files
            print(f"Upload {DATA}:")
            files.upload()
        except ImportError:
            sys.exit(f"{DATA} not found - put it next to this script.")

# %% 2. model: 4-bit base + LoRA (T4: fp16, no bf16)
from unsloth import FastLanguageModel  # noqa: E402  (before transformers / trl)
from unsloth.chat_templates import train_on_responses_only  # noqa: E402
import torch  # noqa: E402

if not torch.cuda.is_available():
    sys.exit("No GPU: Runtime -> Change runtime type -> T4 GPU.")
gpu = torch.cuda.get_device_properties(0)
print(f"GPU: {gpu.name}, {gpu.total_memory / 1e9:.1f} GB")

if EXPORT_ONLY:
    if not os.path.isdir(ADAPTER):
        sys.exit(f"No saved adapter in {ADAPTER} - train first.")
    model, tokenizer = FastLanguageModel.from_pretrained(model_name=ADAPTER, max_seq_length=MAX_LEN, load_in_4bit=True,
                                                         dtype=None)
else:
    model, tokenizer = FastLanguageModel.from_pretrained(model_name=BASE, max_seq_length=MAX_LEN, load_in_4bit=True,
                                                         dtype=None)
    model = FastLanguageModel.get_peft_model(
        model, r=RANK, lora_alpha=RANK * 2, lora_dropout=0, bias="none",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        use_gradient_checkpointing="unsloth", random_state=3407)


def chatml(r: dict, with_answer: bool = True) -> str:
    msgs = [{"role": "system", "content": r["instruction"]}, {"role": "user", "content": r["input"]}]
    if with_answer:
        msgs.append({"role": "assistant", "content": r["output"]})
    return tokenizer.apply_chat_template(msgs, tokenize=False, add_generation_prompt=not with_answer)


# %% 3. data: 3% held out, split by task so every task is checked
if not EXPORT_ONLY:
    from datasets import Dataset  # noqa: E402
    from trl import SFTConfig, SFTTrainer  # noqa: E402

    rows = [json.loads(l) for l in open(DATA, encoding="utf-8") if l.strip()]
    random.Random(7).shuffle(rows)
    n_eval = max(200, len(rows) * 3 // 100)
    eval_rows, train_rows = rows[:n_eval], rows[n_eval:]
    too_long = sum(len(tokenizer(chatml(r))["input_ids"]) > MAX_LEN for r in train_rows[:2000])
    print(f"{len(train_rows)} training rows, {len(eval_rows)} held out; rows over {MAX_LEN} tokens "
          f"in a 2,000 sample: {too_long}")
    train_ds = Dataset.from_list([{"text": chatml(r)} for r in train_rows])

    # %% 4. train: only the assistant's answers are learned; checkpoints every 150 steps on Drive
    cfg = dict(dataset_text_field="text", max_seq_length=MAX_LEN, per_device_train_batch_size=BATCH,
               gradient_accumulation_steps=ACCUM, num_train_epochs=EPOCHS, learning_rate=LR, warmup_steps=40,
               lr_scheduler_type="cosine", optim="adamw_8bit", weight_decay=0.01, logging_steps=20, seed=3407,
               fp16=not torch.cuda.is_bf16_supported(), bf16=torch.cuda.is_bf16_supported(), output_dir=CKPT,
               report_to="none", save_strategy="steps", save_steps=150, save_total_limit=2,
               dataloader_num_workers=2)
    if MAX_STEPS > 0:
        cfg["max_steps"] = MAX_STEPS
    params = inspect.signature(SFTConfig).parameters
    cfg = {k: v for k, v in cfg.items() if k in params or k == "max_seq_length"}
    if "max_seq_length" not in params:                       # newer trl calls it max_length
        cfg["max_length"] = cfg.pop("max_seq_length")
    tok_arg = "processing_class" if "processing_class" in inspect.signature(SFTTrainer).parameters else "tokenizer"
    trainer = SFTTrainer(model=model, train_dataset=train_ds, args=SFTConfig(**cfg), **{tok_arg: tokenizer})
    trainer = train_on_responses_only(trainer, instruction_part="<|im_start|>user\n",
                                      response_part="<|im_start|>assistant\n")
    resume = bool(glob.glob(os.path.join(CKPT, "checkpoint-*")))
    print("resuming from the last checkpoint" if resume else "starting fresh")
    t0 = time.time()
    trainer.train(resume_from_checkpoint=resume or None)
    print(f"trained in {(time.time() - t0) / 60:.1f} min; peak GPU memory "
          f"{torch.cuda.max_memory_reserved() / 1e9:.1f} GB")
    model.save_pretrained(ADAPTER)                            # small (~160 MB): the export can be redone from it
    tokenizer.save_pretrained(ADAPTER)
    print(f"LoRA adapter saved: {ADAPTER}")

    # %% 5. check on held-out rows: exact answers for the one-word / JSON tasks, samples for the worded ones
    FastLanguageModel.for_inference(model)

    def generate(r: dict, max_new: int = 120) -> str:
        ids = tokenizer(chatml(r, with_answer=False), return_tensors="pt").to(model.device)
        out = model.generate(**ids, max_new_tokens=max_new, do_sample=False, temperature=None, top_p=None)
        return tokenizer.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True).strip()

    for task in ("route_voice", "step", "handoff", "followup", "voice_fix"):
        sample = [r for r in eval_rows if r.get("task") == task][:60]
        if sample:
            ok = sum(generate(r, 40) == r["output"] for r in sample)
            print(f"{task:12s}: {ok}/{len(sample)} exact on held-out rows")
    for r in [r for r in eval_rows if r.get("task") in ("grounded", "reply_lock")][:6]:
        print(f"\nIN : {r['input'][-140:]}\nOUT: {generate(r)[:200]}\nREF: {r['output'][:200]}")

# %% 6. export: GGUF q4_k_m + Modelfile.7b.gguf
FastLanguageModel.for_inference(model)
model.save_pretrained_gguf("ziddu-tanglish-7b", tokenizer, quantization_method="q4_k_m")
found = sorted(glob.glob("ziddu-tanglish-7b*/**/*.gguf", recursive=True) + glob.glob("*.gguf"),
               key=lambda p: ("q4_k_m" not in p.lower(), len(p)))
found = [p for p in found if os.path.basename(p) != GGUF_NAME] or found
if not found:
    sys.exit("No .gguf was written - see the messages above (out of RAM? use ZIDDU_EXPORT_ONLY=1 in a new runtime).")
shutil.copy(found[0], GGUF_NAME)
print(f"GGUF: {GGUF_NAME} ({os.path.getsize(GGUF_NAME) / 1e9:.2f} GB)")

MODELFILE = '''# Ziddu vendor assistant 7B - LoRA fine-tune of unsloth/Qwen2.5-7B-Instruct-bnb-4bit on Tanglish shop talk
FROM ./ziddu-tanglish-7b-q4_k_m.gguf
TEMPLATE """{{- if .System }}<|im_start|>system
{{ .System }}<|im_end|>
{{ end }}{{- range $i, $_ := .Messages }}{{- $last := eq (len (slice $.Messages $i)) 1 }}
{{- if eq .Role "user" }}<|im_start|>user
{{ .Content }}<|im_end|>
{{ else if eq .Role "assistant" }}<|im_start|>assistant
{{ .Content }}{{ if not $last }}<|im_end|>
{{ end }}{{ end }}{{- if and (ne .Role "assistant") $last }}<|im_start|>assistant
{{ end }}{{- end }}"""
SYSTEM """You are the Ziddu vendor assistant: a warm, trusted business partner of a small restaurant owner in Tamil Nadu. You understand Tamil, Tanglish and English. Answer in the owner's language and script. Copy every number and name exactly and never invent data or reasons."""
PARAMETER temperature 0.2
PARAMETER top_p 0.9
PARAMETER top_k 20
PARAMETER repeat_penalty 1.1
PARAMETER num_ctx 4096
PARAMETER stop <|im_start|>
PARAMETER stop <|im_end|>
'''
with open(MODELFILE_NAME, "w", encoding="utf-8") as f:
    f.write(MODELFILE)
for p in (GGUF_NAME, MODELFILE_NAME):
    if WORK.startswith("/content/drive"):
        shutil.copy(p, os.path.join(WORK, p))
print(f"{MODELFILE_NAME} written. On the PC:  ollama create ziddu-tanglish-7b -f {MODELFILE_NAME}")

try:
    from google.colab import files
    files.download(GGUF_NAME)
    files.download(MODELFILE_NAME)
except ImportError:
    pass
