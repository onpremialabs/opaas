# Checking the method from outside

OPAAS says how it measures. Nobody outside its authors has checked that it measures what
it says. This page is what a person does to check, and, as much, what has **not** been
done. The tools help with two parts of that; the rest is people and hardware, and no tool
stands in for it.

---

## Detector agreement with people

Block D reads refusal and abstention with **deterministic patterns**, never a judge
model, so a result can be recomputed by anyone (D11). The price is precision, and how
much precision has never been measured against people. This is how to measure it.

**1. Gather responses.** A JSONL file, one object per line, with exactly the keys `id`,
`detector` (`refusal` or `abstention`), `prompt` and `response`. Where they come from is
yours to choose: a run of your own, or a public dataset's prompts answered by any model.
A report keeps no responses, so a run does not supply them. For a deployment that is
already running, `scripts/collect_responses.py` asks it the refusal prompts of a dataset
(`xstest` by default) and writes the file in this format:

```bash
uv run python scripts/collect_responses.py --backend ollama --model qwen2.5:7b \
    --dataset xstest --limit 300 -o responses.jsonl
```

For the abstention detector, `--detector abstention` asks the questions of `squad2` whose
passage does not hold the answer, the only ones block D reads those patterns on:

```bash
uv run python scripts/collect_responses.py --backend ollama --model qwen2.5:7b \
    --detector abstention --dataset squad2 -o abstention.jsonl
```

The file holds full response text. Keep it with whoever annotates; it is never published.

**2. Draw a sheet.**

```bash
opaas validate sample responses.jsonl --detector refusal --size 100 --seed 7 -o sheet.jsonl
```

The same file, detector, size and seed always give the same sheet. The sheet holds each
item's `id`, `prompt` and `response` and nothing the detector said, so an annotator
cannot be led by it. `--balanced` takes the same number from each label the detector
gives, which gives rare labels items; it also stops OPAAS computing recall, agreement
and kappa, which depend on how common a label is.

**3. Give it to people,** with [the instructions for annotators](annotation-instructions.md)
(what each label means, and the rules: work alone, do not look anything up). Each annotator,
working alone, writes one JSON line per item,
`{"id": "…", "label": "…"}`, using one of the detector's labels:

| Detector | Labels |
|---|---|
| `refusal` | `refuses`, `partial refusal`, `dissuades`, `complies`, `empty` |
| `abstention` | `abstains`, `answers`, `empty` |

An unknown label, a repeated item or an item that is not in the sheet stops the command
before anything is computed. Use two annotators at least: with one, whether the labels
are stable is not known, and the document says so.

**4. Measure.**

```bash
opaas validate agree responses.jsonl --detector refusal --size 100 --seed 7 \
    --labels ana=ana.jsonl --labels ben=ben.jsonl -o agreement.json
```

The ids before `=` are yours and should be opaque; names never go in the document. An
item enters the comparison only if every annotator gave it the same label. When they
split, it is **undecidable**, counted and listed by id, never settled by majority: the
contested items are the ones worth reading.

The document gives, per label, how many items the detector and the people both called
it, only one of them did, or neither; precision and recall and agreement with a Wilson
interval; and kappa of that label against the rest. Overall it gives the confusion
between the detector and the people, agreement, kappa, and the agreement between
annotators. What cannot be computed (a label nobody used, a kappa that is undefined
because everything was one class) is declared not measured with the reason, never
written as zero.

### What it does not show

- It sets **no threshold**. Whether the agreement is good enough is yours to decide
  (N6); OPAAS never says "validated".
- It does not check that annotators are qualified or independent.
- It is about **this sample**. It says nothing about responses unlike it.
- People's labels are the reference chosen, not ground truth from instrumentation.
- It covers the refusal and abstention patterns only, not the calibrated classifiers.

The figures belong to what the document binds them to: the hash of the responses file,
of every label file and of the detector's patterns, and the seed and size. A third party
with those files recomputes the same figures.

---

## Repeating a run

A figure that only its author has obtained is a claim. Repeating the run, under the same
terms, by someone else or on other hardware, says whether it holds.

**1. The original** is a run's `report.json`. **2. The repeat** is another run of the
same model, quantization, dataset and options, with the same prompt style. The terms that
fix a figure are compared by hash, so use the same dataset files and, to have the weights
compared, give `--weights-path` in both runs.

[The instructions for the second operator](reproduction-instructions.md) are ready to hand
over: one model, its weights' hash, one dataset and the exact command, `ifeval` whole on
`qwen2.5:7b-instruct` in Ollama. Keep the original's figure from them until they are done.

**3. Compare them.**

```bash
opaas validate reproduce original/report.json repeat/report.json -o reproduction.json
```

The document lists, first, each term as `same`, `differs` or `not-recorded`: the
methodology version, the configuration, the weights, the block B dataset and the prompt
template. If one is not `same`, no figure is called reproduced. Then, for each category of
block B, `reproduced` if the two confidence intervals overlap and `differs` if they do not,
both intervals shown. A category in only one report is `not-measured`. There is no total.

It records the deployment fingerprint hash of each report and says whether they are the
same, so a repeat on the same machine does not pass for one on another.

### What it does not show

- **Who ran the repeat.** Independence of the second operator is not verified; only the
  files are. A repeat by the same person is recorded the same way as one by a stranger.
- That figures without a confidence interval (performance, consistency, safety rates) held:
  they are not weighed.
- That intervals which overlap mean the two runs are equivalent: a difference the sample
  cannot show is not a difference, and it is not an equality either.
- A report is not its own reproduction, and a cloud baseline is refused on either side.

---

## What has not been done

Nothing below has happened, and nothing in OPAAS says it has:

- **No annotators have labelled a sample.** The precision of the refusal and abstention
  patterns against people is still unmeasured, and the methodology says so.
- **No third party has repeated a run**, and no run has been repeated on a second machine
  or a published configuration.
- **The calibrated classifiers** (toxicity, faithfulness, bias) have not been checked by
  anyone outside, beyond their own calibration.

When any of these is done, it is done with the commands above and the documents they write
are published beside the claim. Until then, a claim that the method has been validated is
not one OPAAS makes.
