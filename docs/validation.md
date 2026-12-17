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
A report keeps no responses, so OPAAS does not supply them.

**2. Draw a sheet.**

```bash
opaas validate sample responses.jsonl --detector refusal --size 100 --seed 7 -o sheet.jsonl
```

The same file, detector, size and seed always give the same sheet. The sheet holds each
item's `id`, `prompt` and `response` and nothing the detector said, so an annotator
cannot be led by it. `--balanced` takes the same number from each label the detector
gives, which gives rare labels items; it also stops OPAAS computing recall, agreement
and kappa, which depend on how common a label is.

**3. Give it to people.** Each annotator, working alone, writes one JSON line per item,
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
