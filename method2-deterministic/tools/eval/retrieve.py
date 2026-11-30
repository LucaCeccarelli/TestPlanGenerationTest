"""Candidate selection for the judge: which generated test cases an official case is compared with.

The judge only sees the k candidates chosen here, so a matching case that is not retrieved counts as
not covered whatever the judge would have said. Three modes:

  lexical  token overlap weighted by rarity (the original selection)
  dense    cosine similarity of embeddings from a local Ollama model
  hybrid   reciprocal rank fusion of the two rankings

    uv run python tools/eval/retrieve.py PLAN GROUND_TRUTH OLD_JUDGE_RESULTS

prints, with no judge call, how far each mode's candidates differ from the ones an earlier judge run
saw, and how many of that run's winning candidates each mode still retrieves.
"""
import collections, json, math, os, re, sys

STOP = set("the a an of in to is are be and or for with that this by on as it its if not shall should may must "
           "verify verifies verified test case data value values present presence check checks correct valid".split())
EMBED_MODEL = os.environ.get("TPG_EMBED_MODEL", "nomic-embed-text")
RRF_K = 60  # the usual constant of reciprocal rank fusion


def toks(s):
    return [t for t in re.findall(r"[a-z0-9_]+", s.lower()) if t not in STOP and len(t) > 1]


def sources(plan):
    """Source id -> the text the judge and the retrieval show for it."""
    reqs = {r["id"]: r for r in plan["requirements"]}
    for o in plan.get("objects", []):
        reqs[o["id"]] = {"text": " ".join(f"{k}: {v}" for k, v in o.items() if k in ("name", "kind", "presence", "type", "value_domain", "size", "relations") and v)}
    return reqs


def case_text(t, reqs):
    src = reqs[t.get("source_id") or t["requirement_id"]]["text"]
    return " ".join([t["objective"], t["expected_result"], t["pass_criteria"], " ".join(t["steps"]), src])


def query_text(g):
    return " ".join([g["purpose"], g["scenario"], g["expected"]])


def lexical_ranks(queries, docs):
    """For each query, every document index, best first."""
    counts = [collections.Counter(toks(d)) for d in docs]
    df = collections.Counter()
    for c in counts:
        df.update(set(c))
    n = len(docs)
    out = []
    for q in queries:
        qc = collections.Counter(toks(q))
        score = [sum(qc[w] * c[w] * math.log(1 + n / (1 + df[w])) for w in qc if w in c) for c in counts]
        out.append(sorted(range(n), key=lambda i: -score[i]))
    return out


def embed(texts, prefix):
    import ollama
    client = ollama.Client(host=os.environ.get("OLLAMA_HOST"))
    vecs = []
    for i in range(0, len(texts), 32):
        # nomic-embed-text expects a task prefix and reads about 2000 tokens
        batch = [prefix + t[:6000] for t in texts[i:i + 32]]
        for v in client.embed(model=EMBED_MODEL, input=batch).embeddings:
            norm = math.sqrt(math.sumprod(v, v)) or 1.0
            vecs.append([x / norm for x in v])
    return vecs


def dense_ranks(queries, docs):
    d = embed(docs, "search_document: ")
    return [sorted(range(len(d)), key=lambda i, qv=qv: -math.sumprod(qv, d[i])) for qv in embed(queries, "search_query: ")]


def fuse(a, b):
    out = []
    for ra, rb in zip(a, b):
        score = collections.Counter()
        for ranks in (ra, rb):
            for pos, i in enumerate(ranks):
                score[i] += 1.0 / (RRF_K + pos + 1)
        out.append(sorted(score, key=lambda i: -score[i]))
    return out


def top_candidates(queries, docs, mode="lexical", k=5):
    """For each query, the indexes of its k candidates."""
    if mode == "lexical":
        ranks = lexical_ranks(queries, docs)
    elif mode == "dense":
        ranks = dense_ranks(queries, docs)
    elif mode == "hybrid":
        ranks = fuse(lexical_ranks(queries, docs), dense_ranks(queries, docs))
    else:
        raise ValueError(f"unknown retrieval mode {mode!r}: lexical, dense or hybrid")
    return [r[:k] for r in ranks]


def main(plan_path, gt_path, old_path):
    plan, gt = json.load(open(plan_path)), json.load(open(gt_path))
    old = {r["gt_id"]: r for r in json.load(open(old_path))}
    reqs = sources(plan)
    gen = plan["test_cases"]
    gt = [g for g in gt if g["clauses_18013_5"]]
    docs, queries = [case_text(t, reqs) for t in gen], [query_text(g) for g in gt]
    covered = [g["id"] for g in gt if old[g["id"]].get("covered")]
    print(f"{len(gt)} official cases, {len(gen)} generated cases; the earlier run covered {len(covered)}")
    for mode in ("lexical", "dense", "hybrid"):
        tops = top_candidates(queries, docs, mode)
        same = kept = shared = 0
        for g, top in zip(gt, tops):
            ids, was = {gen[i]["id"] for i in top}, old[g["id"]]
            same += ids == set(was["candidates"])
            shared += len(ids & set(was["candidates"]))
            kept += bool(was.get("covered")) and was.get("best") in ids
        print(f"{mode:8s} same 5 candidates as the earlier run: {same}/{len(gt)} | candidates shared: "
              f"{shared / len(gt):.2f} of 5 | earlier winning candidate still retrieved: {kept}/{len(covered)}")


if __name__ == "__main__":
    main(*sys.argv[1:4])
