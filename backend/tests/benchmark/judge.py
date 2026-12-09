#!/usr/bin/env python3
"""LLM judge for the LoCoMo and LongMemEval arms (agent_arms.py rows), one `claude -p` per answer.

Prompts are the benchmarks' own: LongMemEval's evaluate_qa.py (one per question type, abstention apart) and the
LoCoMo prompt the Mem0 and Zep evaluations use. Their judges were GPT-4o / GPT-4o-mini; this one is Opus 5.5, so
scores sit beside each other here, not beside published numbers. The verdict comes back through a JSON schema
(yes/no, CORRECT/WRONG); a reply that does not fit it is a counted failure, never read for a verdict.

    python tests/benchmark/judge.py longmemeval full grep grep+orb orb --workers 6

Writes Results/agentic-search/<dataset>/<arm>.judged.jsonl beside each arm's rows; a rerun judges only the rest.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
MODEL = "claude-opus-5-5"

LME = {
    "default": "I will give you a question, a correct answer, and a response from a model. Please answer yes if the "
               "response contains the correct answer. Otherwise, answer no. If the response is equivalent to the correct "
               "answer or contains all the intermediate steps to get the correct answer, you should also answer yes. If "
               "the response only contains a subset of the information required by the answer, answer no. \n\nQuestion: "
               "{q}\n\nCorrect Answer: {a}\n\nModel Response: {r}\n\nIs the model response correct? Answer yes or no only.",
    "temporal-reasoning": "I will give you a question, a correct answer, and a response from a model. Please answer yes "
               "if the response contains the correct answer. Otherwise, answer no. If the response is equivalent to the "
               "correct answer or contains all the intermediate steps to get the correct answer, you should also answer "
               "yes. If the response only contains a subset of the information required by the answer, answer no. In "
               "addition, do not penalize off-by-one errors for the number of days. If the question asks for the number "
               "of days/weeks/months, etc., and the model makes off-by-one errors (e.g., predicting 19 days when the "
               "answer is 18), the model's response is still correct. \n\nQuestion: {q}\n\nCorrect Answer: {a}\n\nModel "
               "Response: {r}\n\nIs the model response correct? Answer yes or no only.",
    "knowledge-update": "I will give you a question, a correct answer, and a response from a model. Please answer yes if "
               "the response contains the correct answer. Otherwise, answer no. If the response contains some previous "
               "information along with an updated answer, the response should be considered as correct as long as the "
               "updated answer is the required answer.\n\nQuestion: {q}\n\nCorrect Answer: {a}\n\nModel Response: {r}\n\n"
               "Is the model response correct? Answer yes or no only.",
    "single-session-preference": "I will give you a question, a rubric for desired personalized response, and a "
               "response from a model. Please answer yes if the response satisfies the desired response. Otherwise, "
               "answer no. The model does not need to reflect all the points in the rubric. The response is correct as "
               "long as it recalls and utilizes the user's personal information correctly.\n\nQuestion: {q}\n\nRubric: "
               "{a}\n\nModel Response: {r}\n\nIs the model response correct? Answer yes or no only.",
    "abstention": "I will give you an unanswerable question, an explanation, and a response from a model. Please answer "
               "yes if the model correctly identifies the question as unanswerable. The model could say that the "
               "information is incomplete, or some other information is given but the asked information is not.\n\n"
               "Question: {q}\n\nExplanation: {a}\n\nModel Response: {r}\n\nDoes the model correctly identify the "
               "question as unanswerable? Answer yes or no only.",
}
LOCOMO = (
    "Your task is to label an answer to a question as 'CORRECT' or 'WRONG'. You will be given the following data:\n"
    "    (1) a question (posed by one user to another user),\n    (2) a 'gold' (ground truth) answer,\n"
    "    (3) a generated answer\nwhich you will score as CORRECT/WRONG.\n\nThe point of the question is to ask about "
    "something one user should know about the other user based on their prior conversations.\nThe gold answer will "
    "usually be a concise and short answer that includes the referenced topic, for example:\nQuestion: Do you remember "
    "what I got the last time I went to Hawaii?\nGold answer: A shell necklace\nThe generated answer might be much "
    "longer, but you should be generous with your grading - as long as it touches on the same topic as the gold answer, "
    "it should be counted as CORRECT.\n\nFor time related questions, the gold answer will be a specific date, month, "
    "year, etc. The generated answer might be much longer or use relative time references (like \"last Tuesday\" or "
    "\"next month\"), but you should be generous with your grading - as long as it refers to the same date or time "
    "period as the gold answer, it should be counted as CORRECT. Even if the format differs (e.g., \"May 7th\" vs \"7 "
    "May\"), consider it CORRECT if it's the same date.\n\nNow it's time for the real question:\nQuestion: {q}\nGold "
    "answer: {a}\nGenerated answer: {r}\n\nFirst, provide a short (one sentence) explanation of your reasoning, then "
    "finish with CORRECT or WRONG.\nDo NOT include both CORRECT and WRONG in your response, or it will break the "
    "evaluation script.\n\nJust return the label CORRECT or WRONG in a json format with the key as \"label\"."
)
SCHEMAS = {
    "longmemeval": {"type": "object", "properties": {"verdict": {"type": "string", "enum": ["yes", "no"]}},
                    "required": ["verdict"], "additionalProperties": False},
    "locomo": {"type": "object", "properties": {"reasoning": {"type": "string"},
                                                "label": {"type": "string", "enum": ["CORRECT", "WRONG"]}},
               "required": ["reasoning", "label"], "additionalProperties": False},
}


def prompt(judge: str, tc: dict, response: str) -> str:
    if judge == "locomo":
        return LOCOMO.format(q=tc["question"], a=tc["answer"], r=response)
    key = "abstention" if tc.get("abstention") else tc["question_type"]
    return LME.get(key, LME["default"]).format(q=tc["question"], a=tc["answer"], r=response)


def judge_one(judge: str, tc: dict, row: dict) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "CLAUDE_API_KEY")}
    cmd = ["claude", "-p", "--model", MODEL, "--setting-sources", "", "--strict-mcp-config", "--disable-slash-commands",
           "--no-session-persistence", "--output-format", "json", "--json-schema", json.dumps(SCHEMAS[judge]),
           "--tools", "", "--max-turns", "3"]
    proc = subprocess.run(cmd, input=prompt(judge, tc, row["answer"]), capture_output=True, text=True, env=env,
                          timeout=900, check=False)
    result = json.loads(proc.stdout) if proc.stdout.startswith("{") else None
    if result is None or result.get("is_error"):
        raise RuntimeError(f"judge call failed: {(result or {}).get('result') or proc.stderr[-300:]}")  # retried on resume
    out = result.get("structured_output")
    key, yes = ("label", "CORRECT") if judge == "locomo" else ("verdict", "yes")
    valid = isinstance(out, dict) and out.get(key) in SCHEMAS[judge]["properties"][key]["enum"]
    return {"id": row["id"], "correct": (out[key] == yes) if valid else None, "malformed": not valid,
            "judge_output": out, "judge_model": MODEL}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dataset", help="a manifest that names its judge (locomo, longmemeval)")
    ap.add_argument("arms", nargs="+")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--run", default="", help="repeat-run tag (agent_arms.py --run): judge <dataset>/<run>/")
    args = ap.parse_args()
    manifest = json.loads((HERE / f"{args.dataset}_manifest.json").read_text(encoding="utf-8"))
    cases = {tc["id"]: tc for tc in manifest["test_cases"]}
    results = REPO / "Results" / "agentic-search" / args.dataset / args.run
    for arm in args.arms:
        rows = [json.loads(line) for line in (results / f"{arm}.jsonl").read_text(encoding="utf-8").splitlines()]
        out = results / f"{arm}.judged.jsonl"
        done = {json.loads(line)["id"] for line in out.read_text(encoding="utf-8").splitlines()} if out.is_file() else set()
        lock = threading.Lock()

        def one(row: dict, out: Path = out, lock: threading.Lock = lock) -> None:
            try:
                verdict = judge_one(manifest["judge"], cases[row["id"]], row)
            except Exception as e:  # pylint: disable=broad-exception-caught
                print(f"{row['id']}: {str(e)[:200]} (retried on resume)", flush=True)
                return
            with lock, open(out, "a", encoding="utf-8") as f:
                f.write(json.dumps(verdict, ensure_ascii=False) + "\n")

        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            for row in rows:
                if row["id"] not in done:
                    pool.submit(one, row)
        verdicts = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()] if out.is_file() else []
        right = sum(v["correct"] is True for v in verdicts)
        print(f"{args.dataset} {arm}: {right}/{len(verdicts)} judged correct ({len(rows)} answers, "
              f"{sum(v['malformed'] for v in verdicts)} unusable verdicts)", flush=True)


if __name__ == "__main__":
    main()
