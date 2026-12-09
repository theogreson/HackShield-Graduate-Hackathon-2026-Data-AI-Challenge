"""Phase 11 CLI demo: readable per-claim view, the 3 demo cases, nothing written to disk."""

import re
from pathlib import Path

import pytest

from vericlaim import orchestrator
from vericlaim.cli import main
from vericlaim.demo import DEMO_CASES, render

ROOT = Path(__file__).resolve().parents[1]
ANSI = re.compile(r"\x1b\[[0-9;]*m")
SECTIONS = ["1. Pipeline", "2. Specialist outputs -> EvidenceStore", "3. Error states recorded",
            "4. Consistency and fraud signals", "5. Decision"]


@pytest.fixture(scope="module")
def cases():
    return {c.key: c.run() for c in DEMO_CASES}


@pytest.fixture(scope="module")
def texts(cases):
    return {k: render(r, letter=True) for k, r in cases.items()}


def test_demo_cases_are_the_three_of_the_plan(cases):
    assert list(cases) == ["normal", "suspect", "missing-file"]
    assert (cases["normal"].decision.decision, cases["normal"].decision.route) == ("covered", "automatic")
    assert cases["suspect"].decision.route == "fraud_review"
    assert cases["missing-file"].decision.route == "human_review"


@pytest.mark.parametrize("key", ["normal", "suspect", "missing-file"])
def test_every_section_in_order(texts, key):
    text = texts[key]
    positions = [text.index(s) for s in SECTIONS + ["6. Draft letter"]]
    assert positions == sorted(positions)
    assert not ANSI.search(text)  # color is off by default


@pytest.mark.parametrize("key", ["normal", "suspect", "missing-file"])
def test_every_citation_is_shown_with_what_it_says(cases, texts, key):
    result, text = cases[key], texts[key]
    decision_part = text[text.index("5. Decision"):text.index("6. Draft letter")]
    for c in result.decision.citations:
        line = next(line for line in decision_part.splitlines() if line.strip().startswith(c + " "))
        if c.startswith("ev-"):
            assert result.store.get(c).claim.split()[0] in line  # the evidence's own text
    assert "NOT IN THE STORE" not in text


@pytest.mark.parametrize("key", ["normal", "suspect", "missing-file"])
def test_every_evidence_id_is_listed_and_cited_ones_are_marked(cases, texts, key):
    result, text = cases[key], render(cases[key], full=True)
    for ev in result.store.evidences:
        line = next(line for line in text.splitlines() if f" {ev.evidence_id} " in line)
        by_clause = ev.evidence_id.startswith("ev-contract-c-") and ev.attributes.get("clause_id") in result.decision.citations
        cited = ev.evidence_id in result.decision.citations or by_clause
        assert line.lstrip().startswith("*") == cited, ev.evidence_id


def test_uncited_clauses_are_folded_unless_full(cases):
    short, full = render(cases["normal"]), render(cases["normal"], full=True)
    assert "clause(s) retrieved, not cited" in short and "ev-contract-c-02" not in short
    assert "ev-contract-c-02" in full and "not cited" not in full
    suspect = render(cases["suspect"])  # C-01 and C-04 are cited by clause id: shown, not folded
    assert "* ev-contract-c-04" in suspect and "C-04 Fraud review" not in suspect.split("not cited")[-1][:200]


def test_suspect_case_shows_signals_with_their_evidence(cases, texts):
    text = texts["suspect"]
    for sig in cases["suspect"].store.fraud.signal_details:
        assert f"- {sig.id} (+{sig.weight:g})" in text
        assert all(i in text for i in sig.evidence_ids)
    assert "risk high" in text and "a signal is not proof of fraud" in text
    letter = text[text.index("6. Draft letter"):].lower()
    assert "fraud" not in letter.split("(for the claims handler to check")[1]  # the letter never says fraud


def test_missing_file_case_shows_the_gap(texts):
    text = texts["missing-file"]
    doc = text[text.index("Document agent"):text.index("Image agent")]
    assert "no evidence written" in doc
    assert "invalid_input [ingest] attachment not found" in text
    assert "please send us: repair estimate amount" in text


def test_no_local_path_in_the_output(texts):
    for text in texts.values():
        assert str(ROOT) not in text and ROOT.as_posix() not in text and str(Path.home()) not in text
        assert "vericlaim-" not in text  # the temporary folder of the missing-file case


def test_color_only_when_asked(cases):
    assert ANSI.search(render(cases["suspect"], color=True))


def test_cli_demo_writes_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    before = sorted(p.name for p in (ROOT / "results").iterdir())
    assert main(["demo", "--no-color"]) == 0
    out = capsys.readouterr().out
    assert out.count("1. Pipeline") == 3 and "Draft letter" not in out
    assert list(tmp_path.iterdir()) == [] and sorted(p.name for p in (ROOT / "results").iterdir()) == before


def test_cli_demo_on_a_path_and_filters(capsys):
    assert main(["demo", str(ROOT / "data/synthetic-dataset"), "--claim", "CLM-SYN-004", "--letter"]) == 0
    out = capsys.readouterr().out
    assert "CLM-SYN-004" in out and "CLM-SYN-001" not in out and "6. Draft letter" in out
    assert main(["demo", "--case", "suspect"]) == 0
    assert capsys.readouterr().out.count("1. Pipeline") == 1
    assert main(["demo", str(ROOT / "data/synthetic-dataset"), "--claim", "CLM-NOPE"]) == 2


def test_cli_demo_on_the_sample_claim(capsys):
    assert main(["demo", str(ROOT / "data/sample-claim")]) == 0
    assert "CLM-DEMO-001" in capsys.readouterr().out


def test_render_survives_an_unreadable_claim(tmp_path):
    (tmp_path / "claim.json").write_text("{not json", encoding="utf-8")
    [result] = orchestrator.run_path(tmp_path)
    text = render(result)
    assert "skipped" in text and "human_review" in text
