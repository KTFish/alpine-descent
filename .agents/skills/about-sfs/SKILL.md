---
name: about-sfs
description: >-
  Domain context, constraints, and framing guidelines for the SFS Product Knowledge
  Assistant challenge. Always use this skill when working on, writing, or polishing
  technical_report.md, README.md, or presentation slides for Alpine Descent.
---

# About SFS (Challenge Context & Framing)

Use this context whenever writing or polishing `technical_report.md`, `README.md`, or slides so our technical choices, metrics, and narrative align with SFS's real-world needs.

## 1. Who the Users Are

- **Internal SFS construction engineers** (employed by SFS, **not** external SFS clients).
- They are domain experts in construction/fastening engineering, but they do not memorize every product specification, approval, or bulletin across 819 documents.
- **Framing for docs & slides:** Emphasize that we started by diving into the raw data and understanding the perspective of SFS engineers, rather than rushing straight into the "cool ML part".

## 2. Core Data & Safety Challenges

1. **Data conflicts:** Documents contain conflicting or superseded information across versions. In case of collisions, assume the **latest documents** contain the true information.
2. **Unstructured dataset:** The dataset is an unstructured collection of files across directories (PDF, Word, Excel, PowerPoint, transcripts). A core part of the engineering task is parsing, structuring, and making sense of this raw corpus.
3. **Asymmetric error tolerance:**
   - **Low tolerance for False Positives (FP):** Hallucinations, fabricated approvals, or wrong technical values are unacceptable.
   - **Higher tolerance for False Negatives (FN):** Failing to answer or abstaining when information exists in the documents is much more acceptable than guessing wrong.

## 3. Technical & Deployment Requirements

- **I/O & OCR:** The base task is text-in, text-out (not PDF-in). OCR is a valuable add-on on top of base text extraction, not the primary interface.
- **Latency (`<= 2s`):** Timestamp end-to-end response times as a performance test. Average human tolerance for waiting on a bot answer is **2 seconds**.
- **Local / On-prem deployment:** SFS wants to run the solution locally on **on-premise servers** (not in the cloud), meaning there are **no tight laptop-style VRAM restrictions**.
- **Hyperscaler context:** SFS uses **Azure / Copilot** as their core hyperscaler (they do **not** use Google Cloud or AWS). Keep Azure/on-prem/sovereign (e.g., Proton) migration context in mind when discussing target architecture.
- **Baseline & reporting:** SFS already has a baseline solution and is looking for concrete ideas to improve it. Always report **what worked and what did not work**.
