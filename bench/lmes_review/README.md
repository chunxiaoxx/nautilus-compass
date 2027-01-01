# When does a memory hit justify a decision?

This 12-question diagnostic includes two public LongMemEval-S questions of each type. No private conversations, credentials, model files or network services are needed to check the saved numbers. Use Python 3.10 or newer. Start in the extracted folder.

## 1. Check the arithmetic

Run `python -IB check.py`. The columns are first hit at rank one, at least one annotated session in the first five and all annotated sessions in the first five. No generation or answer judging is involved.

To verify the selected questions and support IDs against the [original dataset](https://huggingface.co/datasets/xiaowu0162/longmemeval/blob/2ec2a557f339b6c0369619b1ed5793734cc87533/longmemeval_s), run `python -IB check.py /path/to/longmemeval_s`. The file's expected SHA-256 is 08d8dad4be43ee2049a22ff5674eb86725d0ce5ff434cde2627e5e8e7e117894.

## 2. Compute your own rankings

Use a separate environment with torch, sentence-transformers and rank-bm25. The original Mac run used Python 3.11, torch 2.16.0, sentence-transformers 6.3.0 and rank-bm25 0.2.2. Use a trusted local [BAAI/bge-m3](https://huggingface.co/BAAI/bge-m3) folder with the matching pytorch_model.bin (SHA-256 b5e0ce3470abf5ef3831aa1bd5553b486803e83251590ab7ff35a117cf6aad38). The script checks this weight file, not the origin of your environment or tokenizer. Do not use an untrusted checkpoint. CPU is the default. Select --device mps or --device cuda if available.

```
python -IB replay.py /path/to/longmemeval_s /path/to/bge-m3 fresh.json
python -IB compare.py fresh.json
```

Replay reads only local inputs. It computes both rankings anew and never reads rankings.json. Compare separately reports mismatched IDs and exits with code 1 on differences. Save the fresh output even when results disagree. Different runtimes, devices or tokenizers may change ranking order.

**Session** ranks dated conversation prefixes by dense similarity and BM25 with reciprocal rank fusion. **Window** scores user-anchored turn pairs and takes the highest-scoring pair per session. **Routed** uses the benchmark's supplied question type to choose between these lists. Only two rankings are computed per question. Routed is a selection, not a third independent experiment. The stored reference reuses the eight routed window rankings and adds four window results. Label-fix-only was a separate check of the original launcher with corrected type names.

## 3. Try to disprove the conclusion

For 6d550036, what would distinguish project leadership from participation? For 0a995998, could two mentions describe one shoe exchange? Covering all annotations does not establish the number of independent events. A correct-looking route name also cannot prove that code ran. This is an exploratory check, not a comparison with another product or evidence of live adoption.

Please report the bundle hash, platform, device, library versions, differing question IDs and your interpretation. Do not share keys, private prompts, account identifiers or raw logs.
