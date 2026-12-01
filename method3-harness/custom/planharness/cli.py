import argparse
import sys
from pathlib import Path

from planharness.assemble import write_outputs
from planharness.ingest import ingest
from planharness.providers import ProviderError, get_provider
from planharness.runner import run, select

DEFAULT_MODEL = {"ollama": "qwen3.8:27b", "claude-code": "claude-fable-5-2"}


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="planharness")
    r = p.add_subparsers(dest="command", required=True).add_parser("run", help="generate a test plan from a PDF")
    r.add_argument("pdf", metavar="PDF")
    r.add_argument("--out", required=True, metavar="DIR")
    r.add_argument("--provider", choices=sorted(DEFAULT_MODEL), default="ollama")
    r.add_argument("--model")
    r.add_argument("--reviewer-model")
    r.add_argument("--clauses", help="comma-separated clause ids; each selects the clause and its sub-clauses")
    r.add_argument("--parallel", type=int, default=1, metavar="N",
                   help="analyse and design units worked on at the same time (default 1: one after the other)")
    return p


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 1
    if not Path(args.pdf).is_file():
        print(f"error: no such PDF: {args.pdf}", file=sys.stderr)
        return 1
    if args.parallel < 1:
        print("error: --parallel must be at least 1", file=sys.stderr)
        return 2
    model = args.model or DEFAULT_MODEL[args.provider]
    ids = [c.strip() for c in args.clauses.split(",") if c.strip()] if args.clauses else None
    document = ingest(args.pdf)
    unknown = [i for i in ids or [] if not select(document, [i])]
    if unknown:
        print(f"error: --clauses: no clause has the id {', '.join(unknown)}", file=sys.stderr)
        return 2
    provider = get_provider(args.provider, model)
    reviewer = get_provider(args.provider, args.reviewer_model) if args.reviewer_model else None
    try:
        store = run(args.pdf, args.out, provider, ids, reviewer, log=lambda s: print(s, flush=True),
                    parallel=args.parallel)
        if not store.feature_sets:
            print("error: the plan has no feature set, so there is nothing to test. The journal is kept.",
                  file=sys.stderr)
            return 1
        write_outputs(store, select(document, ids), args.out, args.pdf, model, args.provider)
    except ProviderError as e:
        print(f"error: provider failed: {e}\nThe journal is kept: run the same command again to resume.",
              file=sys.stderr)
        return 1
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    out = Path(args.out)
    print(f"requirements {len(store.requirements)}, objects {len(store.objects)}, "
          f"coverage items {len(store.coverage_items)}, test cases {len(store.test_cases)}, "
          f"gaps {len(store.gaps)}\n"
          f"plan: {out / 'output/plan.json'}\nreport: {out / 'output/report.md'}", flush=True)
    return 0
