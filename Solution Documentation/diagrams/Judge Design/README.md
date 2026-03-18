# LLM Judge — Design Overview

**Component of:** RAG Temperature RCBD Experiment
**Role:** Automated quality evaluation of RAG agent responses using a second LLM as evaluator

---

## 1. Purpose

The LLM Judge is an automated scoring subsystem that replaces (or augments) manual human evaluation of AI-generated responses. It uses a Claude model as an independent evaluator to assess each RAG agent answer against a structured rubric, producing per-response scores and an aggregate **Rule Grounding Score (RGS)**.

### Why an LLM Judge?

The RAG experiment produces up to **93 responses** (31 questions × 3 temperature levels). Manually scoring each response is:
- Time-consuming and error-prone
- Difficult to replicate across evaluators
- Inconsistent for subtle correctness and citation quality judgements

By using a second LLM as judge, scoring is fast, repeatable, and structured — while still applying the kind of natural language understanding that rule-based metrics cannot.

---

## 2. System Context

```
┌─────────────────────────────────────────────────────────┐
│                   RAG Experiment                         │
│  (RAG_Temperature_RCBD_Experiment.ipynb)                │
│                                                          │
│  Input: ClueQuestions.csv + ClueRules.md                 │
│  Output: clue_temperature_RCBD.csv                       │
└───────────────────┬─────────────────────────────────────┘
                    │ produces experiment CSV
                    ▼
┌─────────────────────────────────────────────────────────┐
│                   LLM Judge                              │
│                                                          │
│  judge_submit.py  ──────►  Anthropic Batches API        │
│        │                         │                       │
│  batch_id.txt     ◄──────────────┘                       │
│        │                                                  │
│  judge_retrieve.py ─────► Scored CSV                     │
└─────────────────────────────────────────────────────────┘
```

The Judge is a **downstream, offline** component. It consumes the experiment output CSV and produces an enriched CSV with scores appended. It does not interact with the RAG agent itself.

---

## 3. Architecture — Two-Phase Async Design

The Judge is split into two stateless scripts connected by a single file (`batch_id.txt`):

| Phase | Script | Action |
|-------|--------|--------|
| **Submit** | `judge_submit.py` | Reads CSV → builds batch requests → submits to Anthropic Batches API → saves `batch_id.txt` |
| **Retrieve** | `judge_retrieve.py` | Reads `batch_id.txt` → checks status → downloads results → merges scores → writes output CSV |

**Why two phases?** The Anthropic Batches API processes requests asynchronously (up to 1 hour). Splitting into submit/retrieve lets the user run submit, come back later, and retrieve without leaving a process running.

### Key Design Decisions

| Decision | Rationale |
|----------|-----------|
| **Anthropic Batches API** | Up to 50% cost reduction vs. real-time API calls for bulk scoring |
| **Prompt caching** | System prompt is cached after the first request in the batch — amortises the cost of a long rubric prompt across all 93 requests |
| **Stateless scripts** | No shared memory or open connections between phases; `batch_id.txt` is the only coupling |
| **Chain-of-thought XML tags** | Judge is instructed to reason through each metric in `<evaluate_*>` tags before producing JSON — reduces metric contamination |
| **Source CSV never modified** | Original `Output/clue_temperature_RCBD.csv` is read-only; scored output goes to `Judge/judged_clue_temperature_RCBD.csv` |

---

## 4. Scoring at a Glance

Each response is evaluated on **5 quality criteria** plus **3 refusal flags**:

| Metric | Type | What it measures |
|--------|------|-----------------|
| `C1_correctness` | Lenient (0/1) | Factual accuracy and usefulness |
| `C2_coverage` | Lenient (0/1) | Completeness — would a reasonable person be left confused? |
| `C3_citation_presence` | Deterministic (0/1) | Mechanical check: does the answer contain a `CHUNK_N` reference? |
| `C4_citation_valid` | Deterministic (0/1) | Do the cited chunks actually support the claims? |
| `C5_clarity` | Lenient (0/1) | Fluency and readability of the response |
| `CorrectRefusal` | Refusal (0/1) | Answer is a refusal AND question was out-of-scope |
| `ImproperRefusal` | Refusal (0/1) | Answer is a refusal AND question was in-scope |
| `ShouldHaveRefused` | Refusal (0/1) | Answer was NOT a refusal AND question was out-of-scope |

### Rule Grounding Score (RGS)

```
RGS = C1 × (C2 + C3 + C4 + C5) / 4
```

C1 acts as a **gate**: if the answer is factually wrong, RGS is 0 regardless of other scores. The remaining criteria are averaged and scaled by C1. Maximum score = 1.0.

---

## 5. File Structure

```
Judge/
├── Design/                         ← you are here
│   ├── README.md                   ← this file — system overview
│   ├── scoring-rubric.md           ← full scoring rubric and metric definitions
│   ├── c4-diagrams.md              ← C4 context, container, and component diagrams
│   ├── uml-diagrams.md             ← sequence, state, ER, and data-flow diagrams
│   └── operations.md               ← setup, configuration, and operational guide
├── JudgeSystemPrompt.json          ← judge LLM system prompt (rubric + output format)
├── judge_submit.py                 ← phase 1: build and submit batch
├── judge_retrieve.py               ← phase 2: retrieve results, merge, write CSV
└── batch_id.txt                    ← claim ticket connecting phase 1 to phase 2

Output/
└── clue_temperature_RCBD.csv       ← experiment data (read-only input)

Judge/
└── judged_clue_temperature_RCBD.csv  ← scored output (written by judge_retrieve.py)
```

---

## 6. Data Flow (Summary)

```
clue_temperature_RCBD.csv
        │
        │  (rows with non-empty answer)
        ▼
judge_submit.py
        │  builds N BatchRequest objects
        │  system prompt: JudgeSystemPrompt.json (cached)
        │  user message per row: QUESTION + ANSWER + CHUNKS
        ▼
Anthropic Batches API
        │  async processing (~1 hour)
        │  judge LLM reasons in XML tags then outputs JSON
        ▼
judge_retrieve.py
        │  streams result objects
        │  parses JSON scores from each response
        │  merges into original dataframe
        │  calculates RGS
        ▼
judged_clue_temperature_RCBD.csv
```

---

## 7. Detail Documentation

| Document | Contents |
|----------|----------|
| [scoring-rubric.md](scoring-rubric.md) | Full rubric text, metric definitions, conditional rules, RGS formula |
| [c4-diagrams.md](c4-diagrams.md) | C4 Context, Container, and Component architecture diagrams (Mermaid) |
| [uml-diagrams.md](uml-diagrams.md) | Sequence, state machine, ER, and data-flow diagrams (Mermaid) |
| [operations.md](operations.md) | Prerequisites, environment variables, running the scripts, troubleshooting |

---

## 8. Related Documentation

- [/References/diagrams/](../../References/diagrams/README.md) — full-system architecture diagrams for the RAG experiment (C4, sequence, ER, class)
- [/DOE/RAG_DOE_Executive_Summary_v3.md](../../DOE/RAG_DOE_Executive_Summary_v3.md) — experiment design rationale and RGS definition
