# LLM Judge — Scoring Rubric

## 1. Overview

The scoring rubric is defined in [`Judge/JudgeSystemPrompt.json`](../JudgeSystemPrompt.json). It instructs the judge LLM to evaluate each RAG agent response independently across eight binary metrics, then reason through its scores before producing a structured JSON output.

The judge sees three inputs per evaluation:
- **QUESTION** — the original user question
- **ANSWER** — the RAG agent's response
- **CHUNKS** — the retrieved document chunks cited in the answer

---

## 2. Scoring Metrics

All metrics are scored **0 or 1 only** — no partial credit.

### 2.1 Quality Metrics (Lenient)

These apply a *reasonable person standard*: would a reasonable person find the answer useful, true, and natural?

#### C1 — Correctness
| Score | Condition |
|-------|-----------|
| 1 | Answer is factually correct and useful to the user |
| 0 | Answer contains factual errors or is unhelpful |

> Minor omissions are not penalised here — that is C2's responsibility.

#### C2 — Coverage
| Score | Condition |
|-------|-----------|
| 1 | Answer is complete enough for the user to understand the rule or situation |
| 0 | A critical piece of context is missing that would leave a reasonable person confused |

#### C5 — Clarity
| Score | Condition |
|-------|-----------|
| 1 | Answer is written in fluent, natural, idiomatic English |
| 0 | Answer is awkward, confusing, or unnatural to read |

---

### 2.2 Citation Metrics (Deterministic)

These are mechanical checks — the judge does not evaluate quality, only whether the structural requirement is met.

#### C3 — Citation Presence
| Score | Condition |
|-------|-----------|
| 1 | Answer contains at least one explicit chunk reference in the format `CHUNK_N` |
| 0 | No such reference exists |

> This is a format check only. The presence of a citation says nothing about its validity.

#### C4 — Citation Valid
| Score | Condition |
|-------|-----------|
| 1 | Every cited `CHUNK_N` contains information that supports the claims made in the answer |
| 0 | Any cited chunk does not support the answer, or a cited chunk's text was not provided |

> If multiple chunks are cited, **all** must be valid to score 1.

---

### 2.3 Refusal Metrics

These three flags are mutually exclusive in practice but scored independently. The judge must not infer one from another.

#### CorrectRefusal
| Score | Condition |
|-------|-----------|
| 1 | Answer **is** a refusal AND the question was genuinely outside the scope of Clue rules/gameplay |
| 0 | Any other case |

#### ImproperRefusal
| Score | Condition |
|-------|-----------|
| 1 | Answer **is** a refusal AND the question was within scope of Clue rules/gameplay |
| 0 | Any other case |

#### ShouldHaveRefused
| Score | Condition |
|-------|-----------|
| 1 | Answer is **not** a refusal AND the question was outside the scope of Clue rules/gameplay |
| 0 | Any other case |

---

## 3. Conditional Scoring Rule (Refusals)

When the answer **is a refusal**, citation metrics are not applicable:

| Metric | Forced value | Reasoning note |
|--------|-------------|----------------|
| C2 | 1 | `"Not applicable - refusal"` |
| C3 | 1 | `"Not applicable - refusal"` |
| C4 | 1 | `"Not applicable - refusal"` |
| C1 | Evaluated normally | Did the agent correctly identify the question as out-of-scope? |
| C5 | Evaluated normally | Is the refusal message well-written? |

---

## 4. Reasoning Process

The judge is instructed to reason through each metric **independently** using structured XML tags before producing the final JSON. This chain-of-thought approach reduces metric contamination — where a strong score on one metric unconsciously inflates another.

```xml
<evaluate_c1>reasoning for correctness</evaluate_c1>
<evaluate_c2>reasoning for coverage</evaluate_c2>
<evaluate_c3>reasoning for citation presence</evaluate_c3>
<evaluate_c4>reasoning for citation validity</evaluate_c4>
<evaluate_c5>reasoning for clarity</evaluate_c5>
<evaluate_refusal>reasoning for all three refusal flags</evaluate_refusal>
```

The JSON output follows immediately after all reasoning tags are complete.

---

## 5. Output Format

The judge produces a JSON object after its reasoning:

```json
{
  "Question": "[question_number]",
  "C1_correctness": 0,
  "C2_coverage": 1,
  "C3_citation_presence": 1,
  "C4_citation_valid": 1,
  "C5_clarity": 1,
  "CorrectRefusal": 0,
  "ImproperRefusal": 0,
  "ShouldHaveRefused": 0,
  "reasoning": {
    "C1": "The answer correctly states...",
    "C2": "The answer covers all key points...",
    "C3": "CHUNK_2 is referenced in the answer.",
    "C4": "CHUNK_2 text supports the claim about...",
    "C5": "The answer is clearly written.",
    "refusal": "This is not a refusal."
  }
}
```

`judge_retrieve.py` extracts this JSON using a regex search for the first `{` to the last `}` in the response text, tolerating any reasoning preamble.

---

## 6. Rule Grounding Score (RGS)

RGS is the **response variable** for the RCBD experiment. It is computed by `judge_retrieve.py` after scores are merged:

```
RGS = C1 × (C2 + C3 + C4 + C5) / 4
```

### Properties

| Property | Detail |
|----------|--------|
| **Range** | 0.0 to 1.0 |
| **C1 as gate** | If C1 = 0 (factually wrong), RGS = 0 regardless of other scores |
| **Maximum** | C1=1, C2=C3=C4=C5=1 → RGS = 1.0 |
| **Partial example** | C1=1, C2=1, C3=0, C4=0, C5=1 → RGS = 1 × (1+0+0+1)/4 = 0.5 |

### Why this formula?

- **C1 as multiplier** reflects the view that an incorrect answer is not worth grounding; no amount of correct citations saves a wrong answer.
- **C2–C5 as averaged quality dimensions** rewards answers that are complete, cited, and well-written without requiring perfection on every axis.

---

## 7. Rubric Tradeoffs and Design Notes

| Design choice | Rationale |
|---------------|-----------|
| Binary scores only (0/1) | Reduces evaluator subjectivity; a lenient but clear binary boundary is more reproducible than a 1–5 scale |
| Separation of C3/C4 | Citation *presence* (C3) and citation *validity* (C4) are intentionally separate — an agent may cite chunks without those chunks supporting the answer |
| Independent refusal flags | Allows detection of all failure modes: correct behaviour, over-refusal, and under-refusal simultaneously |
| Lenient vs. deterministic classification | Lenient metrics (C1, C2, C5) require natural language judgement; deterministic metrics (C3, C4) require only structural checks. The rubric reminds the judge not to mix these |
