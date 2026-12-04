# Final architecture: Ghassen's design vs our build, and what we ship

**As of:** branch `feat/core-pipeline`, commit `f2213dc` (4 Dec, 18:51). Work in progress on top of it (DoP path, TIA combination table, compatibility and applicability paths wired into the router) runs as C13 and is not described here yet.
**Sources:** Ghassen's design is [research/sota-rag-architecture.md](research/sota-rag-architecture.md). Our build is the code, with the numbers in [decisions.md](decisions.md) and [experiments.md](experiments.md). The step-by-step diagrams are in [pipeline-full.md](pipeline-full.md). Ghassen's contribution is a design document; his branch has no code.

> **Status:** the latest full run, **C12** (231 questions, 70B judge), scored **+34.0 with 26 false positives**. Reference run C9b on almost the same code without `f2213dc`: +17.5 / 27 FP.
> **Runs vary:** the gateway does not return identical answers on repeat runs, even at temperature 0. Between two runs on identical code, about 6 of 231 outcomes flip, and about 3 of those become false positives. Compare runs question by question, not only by the totals.
> Every item below carries a tag: **built + measured**, **built, not measured**, **to build** or **dropped**.

## 1. The two designs in one paragraph each

**Ghassen's design** sends every question through RAG. Rules and one Apertus-8B JSON call decide whether to answer. Retrieval runs at the same time as that gate. Old document versions are filtered out per family, and a reranker score threshold stops weak evidence early. Apertus-70B writes claims with quotes, and three 70B judges (grounding, applicability, completeness) check them.

**Our build** answers lookups from **SQL fact tables** (path A) and uses RAG (path B) only for the rest. Four gates run in parallel: rules, an SQL premise check, an Apertus-70B multiple-choice router, and slot rules. Apertus-8B writes claims, because it is fast. Deterministic checks then drop claims about the wrong product, board or build-up. Two 70B one-letter checks per claim follow: is the claim supported by the page, and does it answer the question? A final number check runs after rendering.

## 2. The differences

| Area | Ghassen's design | Our build |
|---|---|---|
| Where facts come from | everything through RAG; "doesn't exist" must quote the range row | SQL fact tables + template answers for traps, material numbers, ranges, selection, hardboard pre-drilling, **availability (supersession table)** and **warranty periods** |
| Gate | rules → one 8B JSON call (intent, out of scope, codes, substrate), one after the other | G1 rules (hard / soft words, small talk), G2 SQL premise check, G3 70B multiple-choice router, G4 slot rules, in parallel |
| Retrieval starts | at the same time as the gate | after the router picks path B; retrieval takes 4 ms (p50), so starting it early would save nothing |
| Search unit | chunks: text pieces, one per table row, whole tables | whole pages with a header; table rows live in SQL |
| Search lists | BM25 + product-code match + BGE-M3, plain RRF | entity pages (×3) + BM25 on the question + BM25 on the English rewrite + **ETA / DoP / warranty documents when such a document is asked for a named product (×2)**, role prior; dense off |
| Newest wins | old versions **filtered out** per family (document + language) | superseded pages **demoted** ×0.3 and flagged; they can still reach the writer |
| Weak evidence | reranker score below a threshold → "not documented" before generation | no threshold; the writer's `answerable` field and verification decide |
| Writer | Apertus-70B, several quotes per claim | Apertus-8B, one quote per claim (max 100 characters) |
| Number check | every number must be **in the claim's quotes** | every number must be **on the cited page**; plus a number check after rendering |
| Judges | 3 × 70B (grounding, applicability, completeness), JSON verdicts; a broken judge = **fail** | deterministic wrong-product / board / build-up checks, then 2 × 70B one-letter checks per claim (support, relevance); a failed support call = **fail** |
| Follow-up question | written by the completeness judge | fixed slot template (reviewed text in 4 languages) |
| Confidence for refusals | Niedrig until SFS says otherwise | Hoch for refusals, Niedrig for clarifying questions |

## 3. What we take from Ghassen's design

Adapted so that every 70B call stays at **one output token**. The 70B decodes at about 10 tok/s; a one-token check costs about as much as the 8B.

| # | Take | How we adapt it | Tag |
|---|---|---|---|
| G1 | **Applicability judge**: is the fact about the same product, substrate and system as the question? | split in two: deterministic checks (`confused_codes`, `subject_mismatch`, `board_mismatch`, `cl_mismatch`) and a 70B one-letter **relevance** check run in parallel with the support check (drop below p = 0.25) | **built** (`85918cb`); measured within C9b / C12 |
| G2 | **Fail closed**: a broken judge call counts as fail | a failed support call drops the claim | **built** (`95403b8`) |
| G3 | **Drop claims that quote a superseded page** | check the cited evidence's `superseded_note` in `verify()` | to build, `verify/checks.py`, ~5 lines |
| G4 | **Newest wins as a filter within a family** (document + language), not only a demotion | filter superseded pages out when a newer page of the same family is in the pool; keep the ×0.3 demotion across families | to build, `retrieval/search.py`, small |
| G5 | **Evidence threshold**: weak top score → "not documented" before generation | only once the reranker runs (`scripts/rerank_server.py`, GPU service); set the threshold on train + extra so no question flips to a false positive | to build, **conditional on the reranker** |
| G6 | **Numbers must be in the quote** | needs several quotes per claim first, or valid range and list claims get dropped | **measure first** |
| G7 | **Retrieval starts during the gates** | measured: retrieval takes 4 ms at p50 and 8 ms at p95, so starting it early gains nothing | **dropped** |
| G8 | **Citations with the quote and a PDF.js highlight link** (`#page=N&search=…`) | add the quote to each source in the answer JSON; the chat UI renders the link | to build, `render.py` + `web/`, small; UX bonus |

## 4. What we keep from our build

| Keep | Why (numbers in decisions.md / experiments.md) | Tag |
|---|---|---|
| SQL fact tables + validators | a wrong digit is a false positive; with tables the score went from −4.5 to +4.0 (decisions §1) | built + measured |
| Path A templates (premise, material no., range, selection, hardboard) | each removed a class of RAG false positives; about 0.4 s at p50, 4 languages (decisions §3) | built + measured |
| Path A **availability** (`paths/availability.py`) | "gibt's die noch? / still sold?" read from the supersession table (replace / prune / rename, FR Info memo cited). In C6 all 7 such questions ended as "not documented"; the memo was retrieved, but the 8B said "not answerable" | built + measured (C12: 6 questions, 3 correct + 3 partial, 0 FP) |
| Path A **warranty periods** (`paths/warranty.py`) | the 227 warranty PDFs are one template per period with the product name swapped in; ingest indexes each identical text once, so 217 have no pages. Which periods exist for a product is in the file titles; sleeves and plates add "the period follows the fastener" (FR Info 2021_003 p. 2) | built + measured (C12: 4 questions, all correct) |
| G2 SQL premise check | handles traps; "does not exist" only when the family table is validated and the code is on no page | built + measured |
| G3 70B multiple-choice router (twice, reversed letter order) + hard/soft G1 words | 0 of 231 answerable questions wrongly refused, catches 33 of 55 out-of-scope, about 0.3 s (decisions §2) | built + measured |
| ETA / DoP / warranty document search (`retrieval/search.py`, `doc_intent`) | these documents rank below product sheets by role; for a named product they are now searched directly. Offline: right page in the top 8 for 55 of 69 answerable RAG questions instead of 46. Without a named product it pulled one product's ETA for general questions and produced 2 FPs, so it now needs a resolved product | built + measured |
| 8B writes claims, 70B judges | 70B writing ≈ 39 s per answer; 8B ≈ 160 tok/s (decisions §5) | built + measured |
| Strict element-wise support prompt | lenient prompt let "magnets" become "heaters" at p = 0.99; strict gives 0.0 (decisions §6) | built + measured |
| Quote match, number/code whitelist, post-render number check | cheap checks that need no LLM | built, not measured as an ablation |
| Translate verified claims into the question's language, then re-check | product sheets are mostly English; answers must be in the user's language | built (`d44ec57`) |
| Slot templates for follow-up questions | reviewed text instead of model text | built |
| Real timestamps `started_at` / `finished_at` / `duration_s` | the field names our brief and the batch runner use | built |

## 5. What we don't take, and why

| Not taken | Reason |
|---|---|
| Apertus-70B as the writer | ≈ 39 s per answer at 10 tok/s |
| Everything through RAG | SQL paths measured better (−4.5 → +4.0) |
| One 8B JSON gate | 8B gates measured worse: Jan's tool-call gate wrongly refused 48 of 231, the 8B A/B gate 18, the 8B multiple-choice router caught only 12 out-of-scope |
| Completeness judge writing the follow-up question | many output tokens on the 70B; slot templates already cover it |
| Three judges returning JSON verdicts for all claims at once | same decode-speed problem; we use one-letter checks per claim instead |
| Dense BGE-M3 | run C5: −33 and 43 FP with dense vs −8 and 33 FP without; `use_dense = False` since `5e5ba33` |
| Early retrieval (G7) | retrieval p50 4 ms; nothing to save |
| Repairing broken writer JSON | `json_repair` rescued 3 answers in C10 but turned 3 needless refusals into false positives (wrong row, off-question facts). Kept in the code behind `FLAGS.json_repair`, **off**. Retry once the relevance check is in every run |

**Dead code path:** the "70B downgrade re-check" only runs when the judge model is not the 70B. With the default (judge = 70B) it never runs. Remove it.

## 6. The final pipeline

```mermaid
flowchart LR
    subgraph Legend["Legend"]
        direction TB
        L1["Built + measured"]
        L2["To build"]
        L3["Conditional / measure first"]
    end

    Q["Question<br/>started_at"] --> N["Normalise<br/>lang · codes · slots"]
    N --> GT["Gates in parallel<br/>G1 rules · G2 premise<br/>G3 70B router · G4 slots"]
    GT --> RT{"Router<br/>if / elif"}
    RT -- "lookup" --> A["Path A · SQL<br/>premise · mat-no · range<br/>selection · hardboard<br/>availability · warranty"]
    RT -- "refuse / ask" --> C["Path C<br/>fixed text, 4 languages"]
    RT -- "other" --> S["Search pages<br/>entity · BM25 q · BM25 EN<br/>ETA/DoP/warranty docs"]
    S --> NW["Newest wins<br/>filter per family"]
    NW --> RR["Reranker + evidence<br/>threshold"]
    RR --> W["8B writes claims<br/>quote per claim"]
    W --> V["Verify per claim<br/>quote · numbers on page<br/>wrong product / board / CL<br/>70B support + relevance<br/>fail closed"]
    A --> V
    V --> R["Translate · render<br/>number check · KI Konfidenz<br/>finished_at"]
    C --> R

    style Legend fill:#ffffff,stroke:#111827,color:#111827
    style L1 fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style L2 fill:#e5e7eb,stroke:#111827,stroke-dasharray: 5 5,color:#111827
    style L3 fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
    style Q fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style N fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style GT fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style RT fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style A fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style C fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style S fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style W fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style V fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style R fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#991b1b
    style NW fill:#e5e7eb,stroke:#111827,stroke-dasharray: 5 5,color:#111827
    style RR fill:#f3f4f6,stroke:#6b7280,stroke-dasharray: 5 5,color:#374151
```

### Step by step

| Stage | Final behaviour | Tag |
|---|---|---|
| Offline | doc rules (family, role, version, `superseded_by`), page store with headers, FTS5, validated fact tables, supersession table (97 rows), warranty table | built |
| 1 Normalise | language, codes, material numbers, slots (substrate, board, build-up incl. "200er Aufbau") | built |
| 2 Gates | G1 hard/soft rules + small talk, G2 premise, G3 70B router + question type + vague, G4 slots; Jan's gate logged only | built + measured |
| 3 Router | fixed if/elif order, first match wins; availability and warranty templates come first (see pipeline-full.md, Part 3) | built |
| 4A SQL | premise, material no., range, hardboard, selection, availability, warranty periods | built + measured |
| 4B RAG | entity + BM25 (question and English rewrite) + ETA/DoP/warranty list → RRF × role prior, superseded ×0.3 → top 8 → 8B claims | built; newest-wins filter to build; reranker + threshold conditional |
| 4C Refuse / ask | grounded refusal with pointer; clarifying question from slot templates; help text for small talk | built |
| 5 Verify | quote ≥ 0.75 → numbers/codes on page → wrong product / board / CL range → 70B support (drop < 0.35) **and** relevance (drop < 0.25) in parallel; failed support call = drop | built; superseded-quote drop (G3) to build |
| 6 Render | translate kept claims, expert format, citations from rows/headers, post-render number check, KI Konfidenz | built |
| Output | `started_at`, `finished_at`, `duration_s` measured with `perf_counter`; citations with quote (+ highlight link) | timestamps built; quote/link to build |

### Where the time goes (C12, 231 questions)

| Stage | p50 | p95 | Note |
|---|---|---|---|
| Gates (4 in parallel) | 432 ms | 1,260 ms | the 70B router dominates |
| Retrieval | 4 ms | 8 ms | SQLite FTS5; why early retrieval was dropped |
| 8B writer | 800 ms | 2,219 ms | 104 questions reached it |
| Verify (RAG claims) | — | 797 ms | template answers verify in ~1 ms |
| **Whole answer: template** | **0.43 s** | 1.22 s | 59 questions |
| **Whole answer: RAG** | **1.89 s** | 3.67 s | 29 questions answered |
| **Whole answer: refusal** | 0.96 s | 3.17 s | 112 questions, incl. RAG attempts that ended "not documented" |
| **Whole answer: clarify** | 0.43 s | 0.78 s | 31 questions |
| **All** | **0.72 s** | **2.96 s** | 197 of 231 under 2 s |

Of the 104 questions that reached the writer, 29 ended as an answer: the writer said "not answerable", or verification dropped every claim. That gap (75 RAG attempts without an answer) is where most remaining needless refusals come from.

### Score history

| Run | Commit | Score | FP | What changed |
|---|---|---|---|---|
| C4 | — | +8 | 27 | |
| C5 | — | −8 | 33 | dense on (C5-dense: −33 / 43) |
| C6 | ≈ `ad16d4d` | +17 | 28 | vague → ask back, build-up / CL regexes |
| C8 | `95403b8` | +16 | 28 | fail closed, premise fixes |
| C9b | ≈ `85918cb` | +17.5 | 27 | relevance + wrong-product checks, scope and slot fixes |
| C10 | `4ba1f52` + availability, warranty, doc search, JSON repair on | +26.5 | 32 | 3 FPs from JSON repair |
| C11 | same, JSON repair off | +20 | 32 | 3 FPs from doc search / warranty text, 3 from run variance |
| **C12** | **`85918cb` + `f2213dc`** | **+34.0** | **26** | doc search only for a named product; sleeve warranty sentence |

## 7. Order of work

1. **C13** (in progress, other session): DoP path, TIA combination table (fixes SY-208), compatibility and applicability paths in the router. Commit if FP doesn't rise.
2. **Superseded-quote drop** (G3) and remove the dead 70B downgrade path: minutes.
3. **The 75 RAG attempts without an answer**: sort them into "writer said no although the page has it" vs "verify dropped a true claim", then fix the larger group. Retrieval findings from the test loop: a product's own sheet must outrank sheets that only mention its code; demote table-of-contents pages; definitional questions ("Was ist CL?") need the definition page.
4. **Newest-wins filter per family** (G4).
5. **Reranker** once the GPU service is measured, then the **evidence threshold** (G5).
6. **JSON repair** again, now with the relevance check in place.
7. **Citation links** (G8), if time allows.
8. **Numbers-in-quote** (G6) only after an ablation shows it removes false positives without dropping valid answers.

## 8. Open questions

- **Refusal confidence** (Hoch vs Niedrig for refusals): ask Nick on Saturday 10:00–12:00 (Discord).
- **Jan's V2 two-stage gate** (on `main`, `b5396b3`): 9/10 on the 10 training questions, 1 of 5 answerable questions wrongly refused. Run it on the 231 set before comparing it with the G3 router (0 of 231).
- **Run variance:** a single run's FP count moves by about ±3. For the final decision, run the best candidate twice, or score only the questions a change touches.
- **Scorer artifacts:** SY-022 / 085 / 202 (correct trap answers) and SY-099 / 103 (correct "not listed + nearest lengths") are flagged by the scorer; read them by hand.

## 9. The explainer page

The [pipeline explainer](https://claude.ai/artifact/C3z5S8SAEH7CU5ez3UfqJ4) (private link) matches `d44ec57`: 70B router, 12 router rules, dense cut, reranker off, translate step. It does not show yet: the availability and warranty paths, the ETA/DoP/warranty search list, and the relevance and wrong-product checks.
