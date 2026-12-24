# Ziddu Tanglish model

| File | What it is |
|---|---|
| `ziddu_tanglish_train.jsonl` | 2,312 Alpaca rows (`instruction` / `input` / `output`): routing to the 5 managers, Tanglish → English, Tamil script → Tanglish, SQL, warm replies |
| `build_dataset.py` | Rebuilds the dataset from the tests, the normalizer, the SQL examples and 596 paraphrases (`python training\build_dataset.py`; needs MySQL; nothing is written to ziddu_db) |
| `Modelfile` | `ziddu-tanglish` for this PC right now: qwen3:1.7b + a Tamil/Tanglish shop glossary inside every prompt |
| `finetune_ziddu_tanglish.py` | Google Colab (free T4, about 15 min): Unsloth 4-bit LoRA → `ziddu-vendor-q4_k_m.gguf` + `Modelfile.gguf` |

## Now (already done on this PC)

```
ollama create ziddu-tanglish -f Modelfile.gguf
```

**Active now: the fine-tune.** `ziddu-tanglish` is built from `Modelfile.gguf` and answers everything: Tanglish
understanding, SQL and worded replies (`config.MODEL` = `config.SQL_MODEL` = ziddu-tanglish). `web.py` (services.py)
always builds it from `Modelfile.gguf` when that file and its .gguf are here: if the model is missing, and also if the
installed one is the old glossary model. The glossary `Modelfile` is used only when there is no fine-tune.
Fallbacks: `set SLM_SQL_MODEL=qwen3:1.7b` (SQL / replies on the base model); a missing model falls back to qwen3:1.7b.

## After the Colab fine-tune

1. Colab → Runtime → T4 GPU → upload `finetune_ziddu_tanglish.py` and `ziddu_tanglish_train.jsonl` → `!python finetune_ziddu_tanglish.py`
2. Put the downloaded `ziddu-vendor-q4_k_m.gguf` and `Modelfile.gguf` in this folder.
3. `ollama create ziddu-tanglish -f Modelfile.gguf` (replaces the glossary model with the fine-tuned one)
4. Restart `python web.py --dev` and run `python tests\test_edge_cases.py` and `python tests\final_250_audit.py`.

To go back to the glossary model: move `Modelfile.gguf` out of this folder, then `ollama create ziddu-tanglish -f Modelfile`.
