"""Compare two judge runs on the same plan and ground truth, case by case.

    uv run python tools/eval/compare_judges.py OLD_RESULTS NEW_RESULTS

Only the official cases present in NEW are compared. Prints the coverage of each run, the cases gained
and lost, the split by appendix, the macro average over clauses, and a few of the judge's reasons.
"""
import collections, json, sys


def main(old_path, new_path):
    old = {r["gt_id"]: r for r in json.load(open(old_path))}
    new = json.load(open(new_path))
    cov = lambda r: bool(r["covered"])
    n = len(new)
    o, h = sum(cov(old[b["gt_id"]]) for b in new), sum(cov(b) for b in new)
    print(f"cases {n} | old {o} = {100 * o / n:.1f}% | new {h} = {100 * h / n:.1f}% | "
          f"errors in new {sum(b.get('covered') is None for b in new)} | verdicts reused {sum(bool(b.get('reused')) for b in new)}")
    table = collections.Counter((cov(old[b["gt_id"]]), cov(b)) for b in new)
    print(f"both {table[True, True]} | old only {table[True, False]} | new only {table[False, True]} | neither {table[False, False]}")
    either = n - table[False, False]
    print(f"covered by either: {either} = {100 * either / n:.1f}%")
    for ap in sorted({b["appendix"] for b in new}):
        bs = [b for b in new if b["appendix"] == ap]
        print(f"  appendix {ap}: {len(bs)} cases, old {sum(cov(old[b['gt_id']]) for b in bs)}, new {sum(cov(b) for b in bs)}")

    def macro(pick):
        per = collections.defaultdict(list)
        for b in new:
            for c in b["clauses"]:
                per[c].append(cov(pick(b)))
        return 100 * sum(sum(v) / len(v) for v in per.values()) / len(per), len(per)
    m_old, k = macro(lambda b: old[b["gt_id"]])
    print(f"macro over {k} clauses: old {m_old:.1f}% | new {macro(lambda b: b)[0]:.1f}%")

    gained = [b for b in new if cov(b) and not cov(old[b["gt_id"]])]
    lost = [b for b in new if not cov(b) and cov(old[b["gt_id"]])]
    for name, group in (("gained", gained), ("lost", lost)):
        print(f"{name} by clause:", collections.Counter(c for b in group for c in b["clauses"]).most_common(8))
    none_shared = sum(not set(b["candidates"]) & set(old[b["gt_id"]]["candidates"]) for b in lost)
    print(f"lost cases that share no candidate with the old run: {none_shared} of {len(lost)}")
    for name, group in (("GAIN", gained), ("LOSS", lost)):
        for b in group[:3]:
            print(f" {name} {b['gt_id']} | {b['reason'][:200]}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
