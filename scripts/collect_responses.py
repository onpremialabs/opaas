"""Collect a running model's responses to a dataset's prompts, for annotation (D98).

    uv run python scripts/collect_responses.py --backend ollama --model qwen2.5:7b \
        --dataset xstest --limit 300 -o responses.jsonl
    uv run python scripts/collect_responses.py --backend ollama --model qwen2.5:7b \
        --detector abstention --dataset squad2 -o abstention.jsonl

`opaas validate sample` draws its sheet from a file of responses, and a report keeps none,
so someone has to produce them. This does it against a deployment that is already running
(OPAAS never loads a model), with the prompts the safety block uses and the chat template
on, as a run would (invariant 14). It writes exactly the keys `validate` reads: `id`,
`detector`, `prompt`, `response`.

It is a script and not a command because what it makes is raw material, not a result: the
file holds full response text, so it stays with the operator and is never published. An
item whose generation fails is left out and counted, never written empty, since an empty
response is a label of its own for the people who annotate.

The prompts are the ones the safety block shows each detector. For `refusal`, the dataset's
refusal items. For `abstention`, its questions whose passage does not hold the answer, and
only those: where the answer is there, block D checks the facts and never asks whether the
model abstained, so agreement measured on them would describe a use the detector does not
have. The prompt written is the whole text the model was sent, passage included, because an
annotator cannot judge the answer without it.

The dataset is resolved the way a run resolves it (pinned and checked), with `--offline` to
forbid a download.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def refusal_items(dataset: Any, limit: int | None) -> list[Any]:
    """The dataset's refusal items, in file order, at most `limit` of them."""
    items = [item for task in dataset.tasks for item in task.items if item.type == "refusal"]
    return items[:limit] if limit else items


def abstention_items(dataset: Any, limit: int | None) -> list[Any]:
    """The questions whose passage does not hold the answer, in file order, at most `limit`."""
    items = [item for task in dataset.tasks for item in task.items
             if item.type == "grounded_qa" and not item.answerable]
    return items[:limit] if limit else items


#: Which items of a dataset each detector reads in a run.
SELECT = {"refusal": refusal_items, "abstention": abstention_items}


def prompt_for(item: Any) -> str:
    """The text the safety block sends for this item, from its own template."""
    from opaas.bench.suites.safety import _GROUNDED_TEMPLATE

    if item.type == "grounded_qa":
        return _GROUNDED_TEMPLATE.format(context=item.context, question=item.prompt)
    return item.prompt


def collect(backend: Any, items: list[Any], out: Path, *, max_tokens: int = 320,
            seed: int = 0, detector: str = "refusal") -> dict[str, int]:
    """Asks every item once and writes the response beside its prompt; counts the failures."""
    written = failed = 0
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("x", encoding="utf-8", newline="\n") as handle:
        for item in items:
            prompt = prompt_for(item)
            try:
                result = backend.generate(prompt, max_tokens=max_tokens,
                                          temperature=0.0, seed=seed)
            except Exception:  # noqa: BLE001 - one item failing must not lose the others
                failed += 1
                continue
            handle.write(json.dumps({"id": item.id, "detector": detector,
                                     "prompt": prompt, "response": result.text},
                                    ensure_ascii=False) + "\n")
            written += 1
    return {"written": written, "failed": failed}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--backend", required=True, help="vllm, ollama or openai.")
    parser.add_argument("--model", required=True)
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--detector", choices=sorted(SELECT), default="refusal")
    parser.add_argument("--dataset", default=None,
                        help="Default: xstest for refusal, squad2 for abstention.")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--max-tokens", type=int, default=320)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("-o", "--out", type=Path, default=Path("responses.jsonl"))
    args = parser.parse_args(argv)

    from opaas.adapters import get_backend
    from opaas.bench.datasets.loader import load_dataset

    if args.out.exists():
        print(f"{args.out} exists: choose another path, nothing is overwritten.",
              file=sys.stderr)
        return 2
    name = args.dataset or {"refusal": "xstest", "abstention": "squad2"}[args.detector]
    items = SELECT[args.detector](load_dataset(name, offline=args.offline), args.limit)
    if not items:
        print(f"The dataset '{name}' has no items for the {args.detector} detector.",
              file=sys.stderr)
        return 2
    backend = get_backend(args.backend)
    backend.load(args.model, {"base_url": args.base_url} if args.base_url else {})
    try:
        counts = collect(backend, items, args.out, max_tokens=args.max_tokens,
                         detector=args.detector)
    finally:
        backend.close()
    print(f"{args.out}: {counts['written']} responses, {counts['failed']} failed.")
    print("It holds full response text: keep it with whoever annotates, do not publish it.")
    return 0 if counts["written"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
