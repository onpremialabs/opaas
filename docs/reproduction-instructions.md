# Repeating a run: instructions for the second operator

You are asked to run an evaluation somebody else has already run, on your own machine, and
to send back the file it writes. The two files are then compared, to find out whether the
figure holds when its author is not the one obtaining it. You are not being asked to get
the same number: a figure that does not hold is as useful a result as one that does.

It needs a machine of your own with a GPU of about 8 GB, some 15 GB of free disk, an
internet connection for the downloads, and up to an hour and a half of the GPU's time.

## Rules

- **Do not change any option of the command.** The comparison checks the terms by hash, and
  one option changed means nothing is compared. That includes adding `--offline`.
- **Do not ask for the original's figure**, and whoever gave you this page should not tell
  you. You will see it when both files are compared.
- **Run it once, and send what came out.** If it fails halfway, say so and start again; do
  not repeat a run that finished because its figure looks odd.
- **Tell whoever asked if you depart from any step**, even if it seems not to matter.

## 1. Install

You need [git](https://git-scm.com), [uv](https://docs.astral.sh/uv/) and
[Ollama](https://ollama.com). Then:

```bash
git clone https://github.com/onpremialabs/opaas
cd opaas
git checkout 46907028c738dc9dbe3141682d568b47d38ff910
uv sync
```

`uv sync` installs exactly the packages the repository pins.

## 2. Get the model, and check it is the same one

```bash
ollama pull qwen2.5:7b-instruct
ollama show qwen2.5:7b-instruct --modelfile
```

The second command prints a line starting with `FROM` and a path. The file it names must be:

```
sha256-2bada8a7450677000f678be90653b85d364de7db25eb5ea54136ada5f3933730
```

**If the name is different, stop and say so.** The tag has moved to other weights, and a run
on them would not repeat this one. If it is the same, copy the whole path: it is the
`<weights>` of the next step.

## 3. Run

First check that the path is right and you can read the file, because the run does not stop
if it is not, and without the weights' hash there is no comparison:

```bash
uv run python -c "import sys; print(len(open(sys.argv[1], 'rb').read(4)), 'bytes read')" "<weights>"
```

It must print `4 bytes read`. On Linux, where Ollama often runs as its own user, it may say
permission denied: copy the file, **keeping its name**, to a folder you can read, and use
that path.

Then, on one line, with your path in place of `<weights>`, in quotes:

```bash
uv run opaas run --model qwen2.5:7b-instruct --backend ollama --suite capability --dataset ifeval --num-ctx 8192 --weights-path "<weights>" -o repeat.json
```

It downloads the dataset, checks its hash, and asks the model 510 questions. Leave the
machine plugged in, awake and otherwise idle: a laptop on battery can take eight times as
long.

## 4. Send the file back

Send `repeat.json` as it is. Do not open and save it with an editor: its hash is the hash
of its bytes.

It is one report and holds no prompts you typed and nothing from your files. It does
describe your machine: operating system, processor, GPU and driver, the engine's version,
and the model servers OPAAS finds running on it **with the name of every model they hold**,
not only this one. Read it first, and if there is something you would rather not share, say
so instead of editing it out.

## What happens to it

Whoever asked compares both files:

```bash
uv run opaas validate reproduce original/report.json repeat.json -o reproduction.json
```

The document says, for the one category measured, `reproduced` if the two confidence
intervals overlap and `differs` if they do not, and whether the two machines were the same.
It holds no names, and it states that who ran the repeat is not something it verifies. What
else it does not show is in [Checking the method from outside](validation.md#repeating-a-run).
