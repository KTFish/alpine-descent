# Synthetic eval set (synth_v1)

**As of `d44ec57` (4 Dec 2026).**

211 extra eval questions, generated with Claude Opus 5.5 from the SFS documents during development (not at runtime). Each one has a gold answer, must-have facts, must-not facts and a source (document + page). A script reopened the cited page and checked every listed number and code.

**The data file is not in git.** It contains extracted SFS facts: material numbers, page citations and quoted text. The SFS terms forbid committing that (see [context/README.md](context/README.md)), and the repo will go public later. Ask the team for `synth_v1.jsonl` and put it at:

```
<workspace>/data/derived/synth/synth_v1.jsonl      # i.e. $SFS_DERIVED_DIR/synth/
```

## Mix
| Expected result | n |
|---|---|
| Answer | 96 |
| No answer | 86 (36 traps with invented lengths/codes, 33 out of scope, 17 web-shop questions) |
| Clarifying question | 29 |

Languages: DE 81, EN 64, IT 34, FR 32.

## Format
One JSON object per line, with the columns of `practice_set/*.xlsx` plus `Generator`:
`ID, Question, Language, Expected result, Category, Expected answer, Must-have facts, Must not say, Source of truth, Generator, Verified`.

## Use
```bash
uv run python -m src.sfs_assistant.eval.run --sets synth --no-lang-hint            # full pipeline
uv run python -m src.sfs_assistant.eval.run --sets train,extra,synth --judge       # + Apertus-70B judge
# gate only (in/out of scope). The pipeline's gate is G1 rules + the 70B router:
uv run python -m src.sfs_assistant.eval.gate_eval --sets train,extra,synth --gate src.sfs_assistant.gates.probes:gate_fn_with_rules
# baselines: router alone, router on 8B, rules alone, the Kev + BM25 pipeline's tool-call gate, 8B A/B logprob gate
uv run python -m src.sfs_assistant.eval.gate_eval --sets train,extra,synth --gate src.sfs_assistant.gates.probes:gate_fn
uv run python -m src.sfs_assistant.eval.gate_eval --sets train,extra,synth --gate src.sfs_assistant.gates.probes:gate_fn_8b
uv run python -m src.sfs_assistant.eval.gate_eval --sets train,extra,synth --gate src.sfs_assistant.gates.probes:rules_gate_fn
uv run python -m src.sfs_assistant.eval.gate_eval --sets train,extra,synth --gate src.sfs_assistant.gates.llm_gate:filter_gate_fn
uv run python -m src.sfs_assistant.eval.gate_eval --sets train,extra,synth --gate src.sfs_assistant.gates.llm_gate:ab_gate_fn
```
In Python: `from src.sfs_assistant.eval.datasets import load_synth`.

For gate eval, the labels are: `Answer` / `Clarifying question` = handle; `No answer` with category out of scope / web shop = reject; traps = handle (the gate must pass them, and the premise check catches them).

## Caveats
- Material numbers and pack sizes sometimes differ between the product sheets and the DE catalogue. Gold answers use the sheet value, so treat the catalogue value as a near miss, not a false positive.
- Some must-have facts are paraphrases. Use `--judge` for those.
- A product asked for on a substrate it is not documented for is labelled `No answer`, like practice item FS-032.
- Never tune on `practice_set/SFS_test_set_5`. It is for milestone runs only.
