# Submission checklist: Sat 5 Dec, deadline 14:30 CET (no extension)

Owner per line: `[name]`. A sprintd draft is not a submission: someone must press **Submit project**.

## 0. Before 12:00 (Nick on Discord, 10:00–12:00)
- [ ] Ask the open questions in `docs/open-questions.md`:
  - confidence level for refusals;
  - output format and column names;
  - whether the batch may run in parallel.
- [ ] Confirm the gateway's hosting and jurisdiction, and the Kev server's location, before the report or deck says "Swiss sovereign".
- [ ] Ask whether a **public** demo video may show real answers. They quote product data from SFS documents. If not, blur the answers or use placeholder questions.

## 1. Public repo (fresh, history-free)
- [ ] Create a **new public repo** from a cleaned snapshot of the working tree. Do **not** push the private repo's history: older commits may contain content we have since scrubbed.
- [ ] Create it with **Use this template** from `HackApertus/basel-sfs`, as the README asks. Keep the layout: `README.md`, `technical_report.md`, `challenge_description.md`, `LICENSE`, `src/`.
- [ ] Put the final code on the **default branch** (`main`). Today the work sits on `feat/core-pipeline`, with about 20 modified and several untracked files that are not committed yet.

**Must never be in it:**
- `.env` (ignored)
- `data/`, `SFS_HackApertus_Basel_2026/`, anything from `SFS_DERIVED_DIR`: `sfs.db`, runs, `review/feedback.jsonl`, `synth_v1.jsonl`, `curated/supersession.csv`, loop prompts
- `CLAUDE.md`, `AGENTS.md`, `.claude/`, `.venv/`, the caches
- `practice_set/~$*.xlsx`: Office lock files, untracked but **not** ignored. Add `~$*` to `.gitignore` or delete them.
- model weights (`*.safetensors` etc.; the Kev adapter does not belong in the repo)

**Untracked files, decide per file:**

| Path | Decision |
|---|---|
| `src/sfs_assistant/engines/` | **must be committed**: `server.py` imports `engines.jan`, so the UI breaks without it. Review it for SFS content first |
| `src/sfs_assistant/review.py`, `web/review.html`, `scripts/review_digest.py` | commit (review mode; data paths point outside the repo) |
| `scripts/rerank_server.py` | commit or drop; generic, no SFS content, but the reranker is off |
| `scripts/loop_regress.py` | contains a hard-coded absolute `D:/Projects/...` path. Parametrise it, or leave it out |

**Tracked content to scrub** (the 6–7 digit grep misses most of it):
- [ ] `docs/research/sota-rag-architecture.md`: real product codes, a real material number and a quoted page line, as worked examples. Replace them with placeholders (`XX-4,8`, `1234567`) or drop the file.
- [ ] `docs/architecture-final.md`, `docs/pipeline-full.md`, `docs/eval-history.md`, `docs/designs/*`: these name products, boards, memo IDs and warranty periods. Replace those with placeholders. `architecture-final.md` also links a **private artifact URL**; remove it.
- [ ] `docs/context/sfs-kickoff-requirements.md`: meeting notes with SFS. Our local notes say "keep out of the public repo". Check them, or drop the file.
- [ ] Code (`src/`, `tests/`): product codes and names appear in regexes, comments and tests. Most code-pattern hits are in `tests/test_loop_fixes.py` (about 100, real loop questions), `src/sfs_assistant/pipeline.py`, `paths/applicability.py`, `tests/test_batch_eval.py` and `paths/selection.py`. Also check `ingest/doc_rules.py`, which contains an approval number. Decide as a team whether product *names* in code are acceptable. No material numbers, page text or quotes may stay.
- [ ] **Outdated docs contradict the report.** `decisions.md` and `experiments.md` say Kev is "not used at runtime" and `use_dense` defaults to True. The "What did not work" table in `eval-history.md` says JSON repair was "kept", but `config.py` has it **off**. Fix these, or add an "as of" banner pointing to `technical_report.md`. The SFS judge reads the repo.
- [ ] The practice sets are byte-identical to the public template, so they can stay.

**Grep before the first push** (run it in the cleaned snapshot):
```bash
git grep -nP "(?<![#0-9A-Za-z.\-])\d{6,7}(?![0-9])" -- . ':!uv.lock' ':!src/sfs_assistant/web/vendor'   # material-number-like
git grep -nP "\b[A-Z]{2,6}-[A-Z]?\d+(,\d)?\b" -- docs src tests scripts                                   # product-code-like
git grep -nE "sk-[A-Za-z0-9]{10,}|api[_-]?key *=|[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}|ssh " -- .            # keys, IPs, hosts
```
Expected hits that are fine: commit hashes, hex colours, placeholder numbers in tests, `.env.example` key names, the gateway name in docs.

## 2. README
- [ ] Replace the template text with our own:
  - project title and one paragraph;
  - setup: `uv sync`, `.env` from `.env.example`, dataset download, `SFS_DATA_DIR`;
  - the ingest order (`build_pages → tables → load_supersession → aliases → visual`), then verify it on a clean clone;
  - chat UI, review mode, batch and eval commands (copy them from `technical_report.md` §6);
  - what is not in the repo and why (SFS terms).
- [ ] Replace the README flow diagram, which still shows the placeholder gate and retrieval ideas.
- [ ] Paste the "Template and AI tools" note from `docs/submission/form-description.md`.
- [ ] Settle the licence mismatch: the README says Apache-2.0, `technical_report.md` says CC-BY-4.0. The `LICENSE` file is Apache-2.0; the template report footer (CC-BY-4.0) came from the organisers, so ask them or keep both as given.
- [ ] Set team name, title and demo link at the top.

## 3. Technical report
- [ ] Fill every `[...]` placeholder in `technical_report.md`: final numbers (C36), test_5, review results, Kev adapter details and host, gateway jurisdiction, commit hash, demo link.
- [ ] Export it to PDF and check it is **at most 6 pages** without references. The draft has about 2,700 prose words plus 3 tables; trim it if it runs over.
- [ ] Name the file **`AlpineDescent_Report.pdf`** and commit it to the **repo root** as well as putting it in the ZIP.

## 4. Pitch deck
- [ ] Build it from `docs/submission/pitch-outline.md`: **at most 10 slides**, as a PDF.
- [ ] Use no real product codes or document content on the slides.
- [ ] Suggested name: `AlpineDescent_PitchDeck.pdf`.

## 5. Demo video
- [ ] **At most 2 minutes**: a screen recording with voice-over. Show:
  - a lookup with citation;
  - a refusal;
  - an ask-back;
  - the batch file with timestamps.
- [ ] Upload it **unlisted** (YouTube / Vimeo) and check that it opens **without a login** in a private window.
- [ ] Put the link in `technical_report.md` (Demo field), in the README and in the form.

## 6. ZIP (max 500 MB, .zip only)
- [ ] `AlpineDescent_PitchDeck.pdf`
- [ ] `AlpineDescent_Report.pdf`
- [ ] Nothing else: no data, no answers file with SFS content.

## 7. sprintd form
- [ ] Project title and Description (from `form-description.md`), repo URL, video URL, ZIP.
- [ ] Tick "This is our own work, built during this event".
- [ ] **Submit project** before 14:30.

## 8. Batch run at the 15:00 pitch
**Preflight, about 14:40:**
- [ ] The laptop is on power, the `.env` key works, and `sfs.db` is present.
- [ ] The Kev tunnel is up and `KEV_URL` is set. Run one test question through the batch and check the trace for `kev fallback`. If Kev is down, the 70B router answers: slower, but the run is valid.
- [ ] `SFS_FLAG_RESPONSE_CACHE` and `SFS_STUB_PIPELINE` are **unset**.
- [ ] Note the commit hash of the code we run.

```bash
# question file from Nick (xlsx / json / xml), columns detected automatically
uv run python -m src.sfs_assistant.batch PATH/TO/questions.xlsx --warmup
# optional: --out DIR   --question-col NAME   --id-col NAME   --workers N (only if Nick allows parallel)
```

**Outputs** go to `$SFS_DERIVED_DIR/runs/<timestamp>/`:
- `<stem>_answers.xlsx` and `.json`, with `id, question, answer, sources, confidence, route, started_at, finished_at, duration_s, error`;
- `run_meta.json`, which holds p50/p95.

**Send** the xlsx (or json, whichever Nick asks for). Do not commit it: it quotes SFS content.

## 9. After the event
- [ ] Delete `data/SFS_HackApertus_Basel_2026/` and the whole `data/derived/` folder: `sfs.db`, runs, review feedback, synthetic set, curated CSV, loop prompts.
- [ ] Delete copies on helper machines: the Kev server and any GPU box that held prompts or SFS text.
- [ ] Delete the downloaded zip and any HF private datasets or jobs that hold SFS-derived content.
- [ ] Keep the Kev adapter only if its training data contains no SFS document text (it is question → label pairs).
