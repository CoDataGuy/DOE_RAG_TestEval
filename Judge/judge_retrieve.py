# =============================================================================
# judge_retrieve.py
# -----------------------------------------------------------------------------
# Purpose:  Check if a submitted batch is complete, then download and parse
#           all judge scores, and write a scored CSV to Judge/.
#
# Stateless design explained:
#   This script has NO memory of judge_submit.py running.
#   The ONLY connection between the two scripts is Judge/batch_id.txt,
#   a plain text file containing the batch ID Anthropic returned at submit.
#   This script reads that file, asks Anthropic "is this batch done?",
#   and either exits cleanly (not ready) or downloads results (ready).
#
# Extended thinking note:
#   When extended thinking is enabled, response.content is a list of blocks.
#   The thinking block (type="thinking") comes BEFORE the text block
#   (type="text"). We cannot assume content[0] is text — we must search
#   by block type. Both helpers below do this explicitly.
#
# Usage:    Run from the PROJECT ROOT folder after waiting ~1 hour:
#               python Judge/judge_retrieve.py      ← production (default)
#               python Judge/judge_retrieve.py T    ← test (10q run)
#               python Judge/judge_retrieve.py P    ← production (explicit)
#
# Inputs:   Judge/batch_id.txt     (P) - written by judge_submit.py
#           Judge/10q_batch_id.txt (T) - written by judge_submit.py T
#
# Outputs:  Output/judged_Ext_ClueRag_CRD.csv     (P)
#           Output/10q_judged_Ext_ClueRag_CRD.csv (T)
# =============================================================================

import os
import sys
import json
import re
import anthropic
import pandas as pd
from dotenv import load_dotenv

# -----------------------------------------------------------------------------
# 1. ENVIRONMENT
# -----------------------------------------------------------------------------
load_dotenv()

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")

# -----------------------------------------------------------------------------
# 2. MODE  (T = test / P = production)
#    Must match the mode used in judge_submit.py for this batch.
# -----------------------------------------------------------------------------
MODE = (sys.argv[1].upper() if len(sys.argv) > 1 else "P")
if MODE not in ("T", "P"):
    print(f"ERROR: Unknown mode '{MODE}'. Use T (test) or P (production).")
    sys.exit(1)

print(f"Mode: {'TEST (10q)' if MODE == 'T' else 'PRODUCTION'}")

# -----------------------------------------------------------------------------
# 3. PATHS  (selected by mode)
# -----------------------------------------------------------------------------
if MODE == "T":
    BATCH_ID_FILE = "Judge/10q_batch_id.txt"
    CSV_PATH      = "Output/10q_Ext_ClueRag_CRD.csv"
    OUTPUT_CSV    = "Output/10q_judged_Ext_ClueRag_CRD.csv"
else:
    BATCH_ID_FILE = "Judge/batch_id.txt"
    CSV_PATH      = "Output/Ext_ClueRag_CRD.csv"
    OUTPUT_CSV    = "Output/judged_Ext_ClueRag_CRD.csv"

print(f"Batch ID : {BATCH_ID_FILE}")
print(f"Source CSV : {CSV_PATH}")
print(f"Output CSV : {OUTPUT_CSV}")

# -----------------------------------------------------------------------------
# 3. READ BATCH ID
#    This is the claim ticket saved by judge_submit.py.
#    Without it we have no way to ask Anthropic for results.
# -----------------------------------------------------------------------------
if not os.path.exists(BATCH_ID_FILE):
    print(f"ERROR: {BATCH_ID_FILE} not found.")
    print("Have you run Judge/judge_submit.py yet?")
    exit(1)

with open(BATCH_ID_FILE, "r") as f:
    batch_id = f.read().strip()

print(f"Batch ID loaded : {batch_id}")

# -----------------------------------------------------------------------------
# 4. CHECK BATCH STATUS
#    Anthropic processes batches asynchronously. Possible statuses:
#       "in_progress"  - still running, come back later
#       "ended"        - all requests finished (each may succeed or error)
#    We exit clearly if not ready so you know to wait and re-run.
# -----------------------------------------------------------------------------
client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

batch = client.messages.batches.retrieve(batch_id)

print(f"Batch status    : {batch.processing_status}")
print(f"Request counts  : {batch.request_counts}")

if batch.processing_status != "ended":
    print("\nBatch is not finished yet. Wait and re-run this script.")
    print("Typical processing time: up to 1 hour.")
    exit(0)

print("\nBatch complete - downloading results...\n")

# -----------------------------------------------------------------------------
# 5. LOAD ORIGINAL CSV
#    We merge judge scores into a copy of this dataframe.
# -----------------------------------------------------------------------------
df = pd.read_csv(CSV_PATH)

# -----------------------------------------------------------------------------
# 6. PARSE HELPERS
#
#    extract_text_from_content(content_blocks)
#    ── Searches the content block list for type="text" and returns its text.
#    ── Cannot use content[0].text because extended thinking puts a thinking
#       block first. Searching by type is safe regardless of block order.
#
#    extract_thinking_from_content(content_blocks)
#    ── Searches the content block list for type="thinking" and returns the
#       thinking text. Returns "" if no thinking block is present (e.g. if
#       thinking was disabled or the request errored before thinking ran).
#
#    extract_json_from_text(text)
#    ── Extracts the JSON object from the judge's text response.
#    ── The judge outputs reasoning tags before the JSON, so we find the
#       first { and last } to isolate the JSON reliably.
# -----------------------------------------------------------------------------
def extract_text_from_content(content_blocks):
    """Return text from the first text-type block in content."""
    for block in content_blocks:
        # Batch result blocks are objects with a .type attribute
        block_type = getattr(block, "type", None) or block.get("type", "")
        if block_type == "text":
            return getattr(block, "text", None) or block.get("text", "")
    return ""


def extract_thinking_from_content(content_blocks):
    """Return thinking text from the first thinking-type block in content."""
    for block in content_blocks:
        block_type = getattr(block, "type", None) or block.get("type", "")
        if block_type == "thinking":
            return getattr(block, "thinking", None) or block.get("thinking", "")
    return ""


def extract_json_from_text(text):
    """Extract JSON object from judge response text."""
    match = re.search(r'\{.*\}', text, re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group())
    except json.JSONDecodeError:
        return None

# -----------------------------------------------------------------------------
# 7. STREAM AND PARSE RESULTS
#    client.messages.batches.results() streams one result object per request.
#    Each result has:
#       .custom_id          - "row_{run_id}" from submit
#       .result.type        - "succeeded" or "errored"
#       .result.message.content  - list of blocks (thinking + text)
#
#    We build a lookup dict: run_id (int) -> {"scores": dict, "thinking": str}
# -----------------------------------------------------------------------------
scores_lookup = {}
parse_errors  = []

for result in client.messages.batches.results(batch_id):

    # Extract run_id from custom_id e.g. "row_5" -> 5
    run_id = int(result.custom_id.split("_")[1])

    if result.result.type == "errored":
        print(f"  row_{run_id} : API error - {result.result.error}")
        parse_errors.append(run_id)
        continue

    content_blocks = result.result.message.content

    # Extract thinking and text by block type — NOT by position
    judge_thinking = extract_thinking_from_content(content_blocks)
    raw_text       = extract_text_from_content(content_blocks)

    parsed = extract_json_from_text(raw_text)

    if parsed is None:
        print(f"  row_{run_id} : JSON parse failed")
        parse_errors.append(run_id)
        continue

    scores_lookup[run_id] = {
        "scores":        parsed,
        "judge_thinking": judge_thinking
    }

    print(f"  row_{run_id} : OK  "
          f"C1={parsed.get('C1_correctness')} "
          f"C2={parsed.get('C2_coverage')} "
          f"C3={parsed.get('C3_citation_presence')} "
          f"C4={parsed.get('C4_citation_valid')} "
          f"C5={parsed.get('C5_clarity')} "
          f"thinking={'yes' if judge_thinking else 'no'}")

print(f"\nResults parsed  : {len(scores_lookup)} scored, {len(parse_errors)} failed")

# -----------------------------------------------------------------------------
# 8. MERGE SCORES INTO DATAFRAME
#    For each row in the original CSV, look up scores by run_id.
#    Rows never submitted (no answer) and rows that errored stay blank.
#    RGS is calculated here: C1 x (C2 + C3 + C4 + C5) / 4
# -----------------------------------------------------------------------------
score_columns = [
    "C1_correctness", "C2_coverage", "C3_citation_presence",
    "C4_citation_valid", "C5_clarity",
    "CorrectRefusal", "ImproperRefusal", "ShouldHaveRefused",
    "reasoning_C1", "reasoning_C2", "reasoning_C3",
    "reasoning_C4", "reasoning_C5", "reasoning_refusal",
    "judge_thinking",   # ← new: judge extended thinking
    "scored_by", "RGS"
]

for col in score_columns:
    df[col] = None

for idx, row in df.iterrows():
    run_id = int(row["run_id"])

    if run_id not in scores_lookup:
        continue

    s         = scores_lookup[run_id]["scores"]
    reasoning = s.get("reasoning", {})

    df.at[idx, "C1_correctness"]       = s.get("C1_correctness")
    df.at[idx, "C2_coverage"]          = s.get("C2_coverage")
    df.at[idx, "C3_citation_presence"] = s.get("C3_citation_presence")
    df.at[idx, "C4_citation_valid"]    = s.get("C4_citation_valid")
    df.at[idx, "C5_clarity"]           = s.get("C5_clarity")
    df.at[idx, "CorrectRefusal"]       = s.get("CorrectRefusal")
    df.at[idx, "ImproperRefusal"]      = s.get("ImproperRefusal")
    df.at[idx, "ShouldHaveRefused"]    = s.get("ShouldHaveRefused")

    df.at[idx, "reasoning_C1"]      = reasoning.get("C1", "")
    df.at[idx, "reasoning_C2"]      = reasoning.get("C2", "")
    df.at[idx, "reasoning_C3"]      = reasoning.get("C3", "")
    df.at[idx, "reasoning_C4"]      = reasoning.get("C4", "")
    df.at[idx, "reasoning_C5"]      = reasoning.get("C5", "")
    df.at[idx, "reasoning_refusal"] = reasoning.get("refusal", "")

    df.at[idx, "judge_thinking"] = scores_lookup[run_id]["judge_thinking"]  # ← new

    df.at[idx, "scored_by"] = "llm_judge_batch"

    c1, c2, c3, c4, c5 = (
        s.get("C1_correctness"), s.get("C2_coverage"),
        s.get("C3_citation_presence"), s.get("C4_citation_valid"),
        s.get("C5_clarity")
    )
    if None not in (c1, c2, c3, c4, c5):
        df.at[idx, "RGS"] = c1 * (c2 + c3 + c4 + c5) / 4

# -----------------------------------------------------------------------------
# 9. WRITE OUTPUT
#    Original CSV in Output/ is never touched.
#    Scored version goes to Output/ with judged_ prefix.
# -----------------------------------------------------------------------------
os.makedirs(os.path.dirname(OUTPUT_CSV), exist_ok=True)
df.to_csv(OUTPUT_CSV, index=False)

print(f"\nScored CSV written : {OUTPUT_CSV}")
print(f"Original CSV kept  : {CSV_PATH}  (unchanged)")

# -----------------------------------------------------------------------------
# 10. SUMMARY STATISTICS  (updated for CRD — no temperature or block groupby)
# -----------------------------------------------------------------------------
scored_rows = df["C1_correctness"].notna().sum()
print(f"\nSummary")
print(f"  Total rows          : {len(df)}")
print(f"  Rows with scores    : {scored_rows}")
print(f"  Rows without scores : {len(df) - scored_rows}")

if scored_rows > 0:
    print(f"\nRGS by Question Type:")
    print(df.groupby("question_type")["RGS"].describe().round(3).to_string())
    print(f"\nRGS by Replicate (consistency check):")
    print(df.groupby("replicate")["RGS"].describe().round(3).to_string())
    print(f"\nOverall RGS:")
    print(df["RGS"].describe().round(3).to_string())
