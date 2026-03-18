# =============================================================================
# judge_submit.py
# -----------------------------------------------------------------------------
# Purpose:  Read experiment CSV, build a Message Batch payload,
#           submit it to the Anthropic Batches API, and save the batch_id
#           for judge_retrieve.py to pick up later.
#
# Design:   Prompt caching     — system prompt is cached; only the first request
#                                pays full token price for it.
#           Batch processing   — all rows with a non-empty answer are submitted
#                                regardless of their 'status' column value.
#           Extended thinking  — judge thinking is enabled so judge_retrieve.py
#                                can capture it in the judge_thinking column.
#
# Usage:    Run from the PROJECT ROOT folder:
#               python Judge/judge_submit.py      ← production (default)
#               python Judge/judge_submit.py T    ← test (10q run)
#               python Judge/judge_submit.py P    ← production (explicit)
#
# Outputs:  Judge/batch_id.txt     (P) — batch ID for judge_retrieve.py
#           Judge/10q_batch_id.txt (T) — batch ID for test run
# =============================================================================

import os
import sys
import json
import anthropic
import pandas as pd
from dotenv import load_dotenv

# -----------------------------------------------------------------------------
# 1. ENVIRONMENT
# -----------------------------------------------------------------------------
load_dotenv()

ANTHROPIC_API_KEY     = os.getenv("ANTHROPIC_API_KEY")
JUDGE_MODEL           = os.getenv("JUDGE_MODEL_NAME")
JUDGE_MAX_TOKENS      = int(os.getenv("JUDGE_MAX_TOKENS"))
JUDGE_THINKING_BUDGET = int(os.getenv("JUDGE_THINKING_BUDGET_TOKENS"))

# -----------------------------------------------------------------------------
# 2. MODE  (T = test / P = production)
#    Read from first command-line argument; default to production.
# -----------------------------------------------------------------------------
MODE = (sys.argv[1].upper() if len(sys.argv) > 1 else "P")
if MODE not in ("T", "P"):
    print(f"ERROR: Unknown mode '{MODE}'. Use T (test) or P (production).")
    sys.exit(1)

print(f"Mode: {'TEST (10q)' if MODE == 'T' else 'PRODUCTION'}")

# -----------------------------------------------------------------------------
# 3. PATHS  (all relative to project root)
# -----------------------------------------------------------------------------
PROMPT_PATH = "Judge/JudgeSystemPrompt.json"

if MODE == "T":
    CSV_PATH     = "Output/10q_Ext_ClueRag_CRD.csv"
    BATCH_ID_OUT = "Judge/10q_batch_id.txt"
else:
    CSV_PATH     = "Output/Ext_ClueRag_CRD.csv"
    BATCH_ID_OUT = "Judge/batch_id.txt"

print(f"Input CSV  : {CSV_PATH}")
print(f"Batch ID  : {BATCH_ID_OUT}")

# -----------------------------------------------------------------------------
# 3. LOAD & CACHE SYSTEM PROMPT
# -----------------------------------------------------------------------------
with open(PROMPT_PATH, "r") as f:
    prompt_data = json.load(f)

system_prompt_text = "\n".join(prompt_data["system_prompt"])

# cache_control tells Anthropic to cache this text after the first request.
# Every subsequent request in the batch reuses the cache — big cost saving
# when you have 62 requests all sharing the same long system prompt.
system_prompt_cached = [
    {
        "type": "text",
        "text": system_prompt_text,
        "cache_control": {"type": "ephemeral"}
    }
]

# -----------------------------------------------------------------------------
# 4. LOAD CSV
#    Rule: submit every row that has a non-empty answer.
#    The 'status' column does NOT filter rows — only a missing answer does.
# -----------------------------------------------------------------------------
df = pd.read_csv(CSV_PATH)

df_to_score = df[df["answer"].fillna("").str.strip().ne("")]

print(f"Total rows in CSV           : {len(df)}")
print(f"Rows with answers (to score): {len(df_to_score)}")
print(f"Rows skipped (no answer)    : {len(df) - len(df_to_score)}")

# -----------------------------------------------------------------------------
# 5. BUILD BATCH REQUESTS
#    custom_id = "row_{run_id}"
#    This is the bridge that lets judge_retrieve.py match each result
#    back to the correct row in the CSV.
#
#    Note on agent_thinking in the user message:
#    We pass agent_thinking to the judge so it can use the agent's reasoning
#    as additional evidence when evaluating whether the answer was grounded
#    in retrieved chunks vs. training data. This is especially useful for
#    C4 (citation valid) and the refusal flags.
# -----------------------------------------------------------------------------
requests = []

for _, row in df_to_score.iterrows():

    # Include agent_thinking if present — gives judge visibility into grounding
    agent_thinking = str(row.get("agent_thinking", "")).strip()
    thinking_section = (
        f"\nAGENT THINKING: {agent_thinking}"
        if agent_thinking and agent_thinking.lower() != "nan"
        else ""
    )

    user_message = (
        f"QUESTION: {row['question_text']}\n"
        f"ANSWER: {row['answer']}\n"
        f"CHUNKS: {row['retrieved_chunks']}"
        f"{thinking_section}"
    )

    requests.append({
        "custom_id": f"row_{row['run_id']}",
        "params": {
            "model":      JUDGE_MODEL,
            "max_tokens": JUDGE_MAX_TOKENS,
            "temperature": 1.0,                         # ← required by extended thinking
            "thinking": {
                "type":         "enabled",
                "budget_tokens": JUDGE_THINKING_BUDGET  # ← judge extended thinking
            },
            "system": system_prompt_cached,
            "messages": [
                {"role": "user", "content": user_message}
            ]
        }
    })

print(f"\nRequests built              : {len(requests)}")
print(f"Judge thinking budget       : {JUDGE_THINKING_BUDGET} tokens per request")

# -----------------------------------------------------------------------------
# 6. SUBMIT BATCH
# -----------------------------------------------------------------------------
client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

batch = client.messages.batches.create(requests=requests)

print(f"\nBatch submitted successfully")
print(f"  Batch ID : {batch.id}")
print(f"  Status   : {batch.processing_status}")

# -----------------------------------------------------------------------------
# 7. SAVE BATCH ID
#    judge_retrieve.py reads this file — it's the only thing connecting
#    the two scripts. No shared memory, no open connection.
# -----------------------------------------------------------------------------
os.makedirs(os.path.dirname(BATCH_ID_OUT), exist_ok=True)

with open(BATCH_ID_OUT, "w") as f:
    f.write(batch.id)

print(f"\nBatch ID saved to : {BATCH_ID_OUT}")
print("Run Judge/judge_retrieve.py once Anthropic finishes processing.")
print("Typical wait time : up to 1 hour for large batches.")
