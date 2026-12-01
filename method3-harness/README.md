# Method 3: agentic harness

The third method of the article: the task (a conformance test plan from the text of
ISO/IEC 18013-5) is given to an agentic harness, a program that lets a language model work in a loop
with tools, instead of to a pipeline whose steps are fixed in code.

Two harnesses are compared:

| Directory | Harness | State |
|---|---|---|
| [`claude-code/`](claude-code/README.md) | Claude Code, a general-purpose coding harness, given one prompt | two runs: `claude-fable-5-2` and `qwen3.8:27b` |
| [`custom/`](custom/README.md) | A harness written for this task | implemented and tested; three two-clause trial runs made (Claude Code with two Anthropic models, Ollama with `qwen3.8:27b`); no full run yet |

The question the second one answers: does a harness built for test plan generation do better than
a general-purpose one, with the same model?

## What the two share

So that the comparison is about the harness and nothing else, both use:

- **The same input**: `input/iso_18013_5.pdf` (ignored by git; sha256 `3c6123e4…0036`, the file
  used by the other two methods).
- **The same rules**: the PDF is the only source, no web, no existing test suite, a verbatim quote
  for every requirement and object, a recorded gap instead of an unsound test case. They are
  written out in the prompt of `claude-code/README.md`.
- **The same output**: one `output/plan.json` in the format given in that prompt, which is the
  plan format of method 2.
- **The same scoring**: the evaluation scripts of `../method2-deterministic/tools/eval/`, run on
  the plan from outside. Nothing is imported from another method.
- **The same record per run**: one folder per run under `runs/` inside the harness's directory, with
  `output/`, `work/`, `trace/run.md` (model, times, tokens, every operator intervention) and
  `eval/`.

Results go into the "Method 3" section of `../docs/article/experiments.tex`.

## Layout

```
method3-harness/
  input/              the standard, shared by both harnesses (not in git)
  claude-code/        README (protocol and prompt), runs/
  custom/             README, the planharness package, tests, docs/, then runs/
```

`input/`, `output/`, `work/`, `trace/` and `runs/` are ignored by git at any depth: they hold the
standard or text derived from it.
