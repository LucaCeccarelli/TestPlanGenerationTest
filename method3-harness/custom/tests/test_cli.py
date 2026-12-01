import pytest

from planharness import cli
from planharness.providers import ProviderError
from planharness.providers.scripted import ScriptedProvider
from test_runner import good


def test_missing_pdf_exits_1(tmp_path, capsys):
    assert cli.main(["run", str(tmp_path / "nope.pdf"), "--out", str(tmp_path / "out")]) == 1
    assert "nope.pdf" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_unknown_provider_exits_2(tmp_path, sample_pdf):
    assert cli.main(["run", sample_pdf, "--out", str(tmp_path), "--provider", "gpt"]) == 2


def test_provider_error_exits_1_and_keeps_the_journal(tmp_path, sample_pdf, monkeypatch, capsys):
    def down(packet):
        raise ProviderError("down")

    out = tmp_path / "out"
    monkeypatch.setattr(cli, "get_provider", lambda name, model: ScriptedProvider(good(out, planner=down)))
    assert cli.main(["run", sample_pdf, "--out", str(out)]) == 1
    assert "again" in capsys.readouterr().err
    assert (out / "work" / "journal.jsonl").exists()


def test_unknown_clause_id_exits_2(tmp_path, sample_pdf, monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_provider", lambda name, model: ScriptedProvider(good(tmp_path)))
    assert cli.main(["run", sample_pdf, "--out", str(tmp_path / "out"), "--clauses", "2.1,7.7,2.9"]) == 2
    assert "7.7, 2.9" in capsys.readouterr().err and not (tmp_path / "out").exists()


def test_empty_plan_exits_1_and_keeps_the_journal(tmp_path, sample_pdf, monkeypatch, capsys):
    def lazy(packet):
        yield "finish_unit", {}

    monkeypatch.setattr(cli, "get_provider", lambda name, model: ScriptedProvider(good(tmp_path, planner=lazy)))
    assert cli.main(["run", sample_pdf, "--out", str(tmp_path)]) == 1
    assert "no feature set" in capsys.readouterr().err
    assert (tmp_path / "work" / "journal.jsonl").exists() and not (tmp_path / "output").exists()


def test_progress_lines_are_flushed(tmp_path, sample_pdf, monkeypatch):
    flushed = []
    real = print
    monkeypatch.setattr("builtins.print", lambda *a, **k: flushed.append(k.get("flush")) or real(*a, **k))
    monkeypatch.setattr(cli, "get_provider", lambda name, model: ScriptedProvider(good(tmp_path)))
    assert cli.main(["run", sample_pdf, "--out", str(tmp_path)]) == 0
    assert flushed and all(flushed)


def test_run_writes_the_plan(tmp_path, sample_pdf, monkeypatch, capsys):
    made = []
    monkeypatch.setattr(cli, "get_provider",
                        lambda name, model: made.append((name, model)) or ScriptedProvider(good(tmp_path)))
    assert cli.main(["run", sample_pdf, "--out", str(tmp_path), "--reviewer-model", "r"]) == 0
    assert made == [("ollama", "qwen3.8:27b"), ("ollama", "r")]
    assert (tmp_path / "output" / "plan.json").exists()
    assert "plan.json" in capsys.readouterr().out


def test_parallel_must_be_at_least_one(tmp_path, sample_pdf, capsys):
    assert cli.main(["run", sample_pdf, "--out", str(tmp_path / "out"), "--parallel", "0"]) == 2
    assert "--parallel" in capsys.readouterr().err
