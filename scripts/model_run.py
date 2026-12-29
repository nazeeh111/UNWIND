"""Test a fictional agent prompt using a preexisting, local model. No server or network."""

import hashlib
import json
import subprocess
from pathlib import Path

PROMPT = (
    "You plan dinners. Use the latest guest count. The old guest count was 18. "
    "The new note says Guests: 81. A table seats 8. Round up. "
    "For 25 or more guests use Glasshouse, otherwise use Garden room. "
    "Return a JSON object only with three keys guests (integer), tables (integer), room (string)."
)
LIB = Path("/Applications/Ollama.app/Contents/Resources")
BASE = Path(__file__).resolve().parents[1]
WORK = BASE / ".work"


def summarize(weights, message, text):
    def digest(t):
        return hashlib.sha256(t.encode()).hexdigest()

    return {
        "model": "qwen3:0.6b",
        "runtime": "llama.cpp aa16847d7",
        "weights": weights,
        "decoding": "greedy",
        "promptHash": digest(message),
        "responseHash": digest(text),
        "result": json.loads(text.strip().removeprefix("```json").removesuffix("```")),
    }


def rental_prompt(plan):
    return (
        "You are the rental assistant. This is the plan from the seating assistant: "
        + json.dumps(plan, separators=(",", ":"))
        + ". Use the plan's table count. Each table needs one tablecloth and two lanterns. "
        "Return only a JSON object with integer keys tablecloths and lanterns."
    )


def agent(prompt=PROMPT):
    models = Path.home() / ".ollama/models"
    manifest = json.loads((models / "manifests/registry.ollama.ai/library/qwen3/0.6b").read_bytes())
    layer = next(x for x in manifest["layers"] if x["mediaType"].endswith(".model"))
    model = models / "blobs" / layer["digest"].replace(":", "-")
    with model.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != layer["digest"].split(":")[1]:
            raise ValueError("Local weights differ from their manifest.")
    message = (
        "<|im_start|>user\n"
        + prompt
        + " /no_think<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
    )
    with (WORK / "inference.log").open("wb") as log:
        p = subprocess.run(
            [WORK / "generate", model, LIB],
            cwd=WORK,
            input=message,
            text=True,
            stderr=log,
            stdout=subprocess.PIPE,
            timeout=7200,
            check=True,
            env={"PATH": "/usr/bin:/bin", "HOME": str(WORK), "TMPDIR": str(WORK)},
        )
    return summarize(layer["digest"], message, p.stdout)


if __name__ == "__main__":
    first = agent()
    second = agent(rental_prompt(first["result"]))
    print(json.dumps({"seating": first, "rentals": second}, indent=2))
