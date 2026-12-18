"""A stand-in for the `claude` command, driven by FAKE_CLAUDE_* environment variables."""
from __future__ import annotations

import json
import os
import re
import sys
import time


def envelope(is_error, result, structured=None):
    env = {
        "type": "result",
        "subtype": "success",
        "is_error": is_error,
        "num_turns": 2,
        "result": result,
        "total_cost_usd": 0.01,
        "usage": {
            "input_tokens": 10,
            "cache_creation_input_tokens": 100,
            "cache_read_input_tokens": 0,
            "output_tokens": 50,
        },
        "modelUsage": {"claude-test-model": {}},
    }
    if structured is not None:
        env["structured_output"] = structured
    return env


def answer(role, stdin):
    if role == "baseline":
        return {"ideas": ["the obvious idea"]}
    if role == "mutate":
        cand = {"title": "idea ✓", "description": "d", "first_test": "t", "parent_ids": []}
        return {"candidates": [dict(cand), dict(cand)]}
    if role == "judge":
        n = int(os.environ.get("FAKE_CLAUDE_CRITERIA", "2"))
        ids = sorted(set(re.findall(r"c\d+-\d+-\d+", stdin)))
        scores = [
            {"id": i, "U": 5, "F": 8, "G": 8, "niche": i, "hard_hit": False, "soft_hits": [],
             "must_achieve": [True] * n, "reason": "r"}
            for i in ids
        ]
        return {"criteria": ["c"] * n, "scores": scores, "steering": ["keep going"]}
    return {"echo": stdin}


def main(argv):
    if argv[:2] == ["auth", "status"]:
        default = {"loggedIn": True, "authMethod": "claude.ai", "subscriptionType": "pro"}
        reply = os.environ.get("FAKE_CLAUDE_AUTH", json.dumps(default))
        sys.stdout.buffer.write(reply.encode("utf-8") + b"\n")
        return 0
    stdin = sys.stdin.buffer.read().decode("utf-8")
    props = {}
    if "--json-schema" in argv:
        props = json.loads(argv[argv.index("--json-schema") + 1]).get("properties", {})
    role = "baseline" if "ideas" in props else "mutate" if "candidates" in props else \
        "judge" if "scores" in props else "other"
    keep = ("CLAUDE_", "ANTHROPIC_", "LSD_")
    entry = {"argv": argv, "stdin": stdin, "cwd": os.getcwd(),
             "role": role, "env": {k: v for k, v in os.environ.items() if k.startswith(keep)}}
    with open(os.environ["FAKE_CLAUDE_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    pid_dir = os.environ.get("FAKE_CLAUDE_PID_DIR")
    if pid_dir:
        open(os.path.join(pid_dir, str(os.getpid())), "w", encoding="utf-8").close()
    sleep = os.environ.get("FAKE_CLAUDE_SLEEP")
    if sleep and os.environ.get("FAKE_CLAUDE_SLEEP_ROLE", role) in ("", role):
        time.sleep(float(sleep))
    if os.environ.get("FAKE_CLAUDE_FAIL_ROLE") == role:
        out, code = envelope(True, os.environ.get("FAKE_CLAUDE_FAIL_RESULT", "")), 1
    else:
        out, code = envelope(False, "ok", answer(role, stdin)), 0
    sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode("utf-8") + b"\n")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
