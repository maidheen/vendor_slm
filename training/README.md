# Ziddu Tanglish model

| File | What it is |
|---|---|
| `ziddu_tanglish_train.jsonl` | 5,404 Alpaca rows (`instruction` / `input` / `output`), see the table below |
| `build_dataset.py` | Rebuilds the dataset from the tests, the normalizer, the SQL examples and 1,092 paraphrases (`python training\build_dataset.py`; needs MySQL; nothing is written to ziddu_db) |
| `Modelfile` | Glossary-only model (qwen3:1.7b + a Tamil/Tanglish shop glossary in every prompt), used only when there is no fine-tune |
| `Modelfile.gguf` + `ziddu-vendor-3b-q4_k_m.gguf` | **Active now:** the 3B fine-tune (`ziddu-tanglish`, Qwen2.5-3B, Q4_K_M) |
| `finetune_ziddu_tanglish.py` | Google Colab: Unsloth 4-bit LoRA of **Qwen2.5-3B-Instruct**, 3 epochs → `ziddu-vendor-3b-q4_k_m.gguf` + `Modelfile.gguf` |

What the dataset teaches (rows per task):

| Task | Rows | Example |
|---|---|---|
| route to the 5 managers | 2,682 | `inniku kalla evlo` → `sales`, noisy voice `umm iniku sels evalo ??` → `sales` |
| Tanglish / Tamil → English | 1,119 | `போன மாசம் இந்த மாசம் எவ்வளவு டிஃபரெண்ட் வருது` → compare this month with last month |
| warm replies (made-up figures) | 567 | 240 period comparisons with the exact rupee difference and % |
| several questions in one message | 415 | `kadai timing enna apram inniku yaaru varala` → `secretary: …` / `hr: …` |
| Tamil-script speech → Tanglish | 321 | `சேலை இருக்கு எவ்வளவு` (misheard) → `sales irukku evlo` |
| inside a flow: ANSWER or NEW request | 126 | at "vilai evlo?": `120` → `ANSWER`, `inniku sales evlo` → `NEW: sales` |
| small talk / advice / question | 118 | `eppadi irukka` → `smalltalk` |
| read-only SQL | 56 | the tested few-shot queries |

No real ziddu_db figure is in any answer: replies copy the made-up numbers given in their input.

## Now (already done on this PC)

**Active now: the 3B fine-tune** (Qwen2.5-3B-Instruct LoRA, 3.1B params, Q4_K_M, ~1.9 GB). `ziddu-tanglish` is built from `Modelfile.gguf` and answers Tanglish
understanding, SQL and worded replies (`config.MODEL` = `config.SQL_MODEL` = ziddu-tanglish). `web.py` (services.py)
builds it from `Modelfile.gguf` only when that file **and the .gguf it names** are here, so a new `Modelfile.gguf`
without its .gguf never breaks the running model. Tamil-script replies never come from the model: Tamil answers are
always rendered from the verified figures with fixed Tamil wording.

## Retrain the 3B fine-tune (Colab)

1. Rebuild the data if you changed anything: `python training\build_dataset.py`
2. colab.research.google.com → Runtime → Change runtime type → **T4 GPU** → upload `finetune_ziddu_tanglish.py` and
   `ziddu_tanglish_train.jsonl` → run `!python finetune_ziddu_tanglish.py`.
   Time: 3 epochs over 5,400 rows is about 25-35 min on a T4 (about 15 min on an L4 / A100). For a faster T4 run:
   `!ZIDDU_EPOCHS=2 python finetune_ziddu_tanglish.py`. Out of GPU memory: `ZIDDU_BATCH=8`.
3. Put the downloaded `ziddu-vendor-3b-q4_k_m.gguf` (~1.9 GB) and the new `Modelfile.gguf` in this folder.
4. `ollama create ziddu-tanglish -f Modelfile.gguf` (replaces the installed model; it is not rebuilt
   automatically while it is a fine-tune, so this step is needed).
5. Restart `python web.py --dev` and run `python tests\test_edge_cases.py` and `python tests\final_250_audit.py`.

Back to the 1.5B model: its .gguf was deleted to save disk space, so retrain it first
(`ZIDDU_BASE=unsloth/Qwen2.5-1.5B-Instruct-bnb-4bit ZIDDU_OUT=ziddu-vendor`), then run steps 3-4 with its files.
Back to the glossary model: move `Modelfile.gguf` out of this folder, then `ollama create ziddu-tanglish -f Modelfile`.

## 7B upgrade (Qwen2.5-7B-Instruct) - prepared, not active

| File | What it is |
|---|---|
| `build_dataset_7b.py` | `python training\build_dataset_7b.py` -> `ziddu_tanglish_7b_train.jsonl` (35,578 rows, not in git: 22 MB). Base rows + route_voice, followup, grounded why (real reason / "record aagala"), step JSON (the exact `step_interpreter.py` prompts), reply_lock (same language), handoff, voice_fix. Fails the build on a bad row, duplicate, conflicting answer, test-suite phrase, wrong script or made-up number. |
| `train_qwen7b_colab.py` | Free Colab T4: Unsloth 4-bit LoRA r=16, batch 2 x 8, 1 epoch (~2-2.5 h), checkpoints + adapter on Google Drive (resumes after a disconnect) -> `ziddu-tanglish-7b-q4_k_m.gguf` (~4.7 GB) |
| `Modelfile.7b.gguf` | `ollama create ziddu-tanglish-7b -f Modelfile.7b.gguf` (try it as `SLM_MODEL=ziddu-tanglish-7b` first; `ollama create ziddu-tanglish -f Modelfile.7b.gguf` replaces the live 3B) |

On this PC (no NVIDIA GPU, 16 GB RAM) the 7B runs on the CPU: it needs ~5.5 GB free RAM and answers about 2-3x
slower than the 3B. Measure it with the tests before replacing the 3B.
