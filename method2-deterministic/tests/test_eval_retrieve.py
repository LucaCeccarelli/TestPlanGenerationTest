"""The judge's candidate selection (tools/eval/retrieve.py). No model and no network: the dense
ranking is replaced by a fixed one."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "tools" / "eval"))
import retrieve  # noqa: E402

DOCS = ["verify the nonce length is 16 bytes", "check the session key derivation", "reject a request without nonce"]


def test_lexical_ranks_put_the_shared_rare_word_first():
    assert retrieve.lexical_ranks(["session key"], DOCS)[0][0] == 1


def test_fuse_ranks_by_both_lists():
    fused = retrieve.fuse([[0, 1, 2]], [[0, 2, 1]])[0]
    assert fused[0] == 0 and set(fused) == {0, 1, 2}   # first in both stays first
    assert retrieve.fuse([[0, 1, 2]], [[1, 0, 2]])[0][-1] == 2   # last in both stays last


def test_hybrid_brings_in_what_only_the_dense_ranking_finds(monkeypatch):
    # document 1 shares no word with the query, so the lexical ranking alone never proposes it
    assert retrieve.top_candidates(["nonce missing"], DOCS, "lexical", k=2) == [[0, 2]]
    monkeypatch.setattr(retrieve, "dense_ranks", lambda queries, docs: [[1, 2, 0]])
    assert set(retrieve.top_candidates(["nonce missing"], DOCS, "hybrid", k=2)[0]) == {0, 1}


def test_k_limits_the_candidates_and_an_unknown_mode_is_refused():
    assert len(retrieve.top_candidates(["nonce"], DOCS, "lexical", k=2)[0]) == 2
    with pytest.raises(ValueError):
        retrieve.top_candidates(["nonce"], DOCS, "nearest")
