"""Phase 12: the report's generated tables come from the code and results/metrics.json."""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "docs/report"


@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("report_build", REPORT / "build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    out = tmp_path_factory.mktemp("generated")
    build.GEN = out
    build.generate()
    return out


def test_every_file_the_report_inputs_is_generated(generated):
    tex = (REPORT / "report.tex").read_text(encoding="utf-8")
    names = re.findall(r"\\(?:input|lstinputlisting)\{generated/([^}]+)\}", tex)
    assert names
    missing = [n for n in names if not (generated / n).exists()]
    assert not missing


def test_every_number_macro_the_report_uses_is_defined(generated):
    tex = (REPORT / "report.tex").read_text(encoding="utf-8")
    numbers = "".join((generated / n).read_text(encoding="utf-8")
                      for n in ("numbers.tex", "vehide-numbers.tex", "attacks-numbers.tex", "final-numbers.tex"))
    used = set(re.findall(r"\\((?:HO|DEV|VD|AT|FT)[A-Za-z]+)", tex))
    defined = set(re.findall(r"\\newcommand\{\\([A-Za-z]+)\}", numbers))
    assert used <= defined, used - defined


def test_damage_model_numbers_come_from_the_kaggle_run(generated):
    v = json.loads((ROOT / "results/vehide/metrics.json").read_text(encoding="utf-8"))
    numbers = (generated / "vehide-numbers.tex").read_text(encoding="utf-8")
    assert v["smoke_test"] is False
    assert rf"\newcommand{{\VDmaskmap}}{{{v['test']['mask']['mAP50']:.2f}}}" in numbers
    assert rf"\newcommand{{\VDboxmap}}{{{v['test']['box']['mAP50']:.2f}}}" in numbers
    assert rf"\newcommand{{\VDepochs}}{{{v['epochs_run']}}}" in numbers


def test_headline_numbers_match_metrics(generated):
    m = json.loads((ROOT / "results/metrics.json").read_text(encoding="utf-8"))
    numbers = (generated / "numbers.tex").read_text(encoding="utf-8")
    assert rf"\newcommand{{\HOcases}}{{{len(m['splits']['heldout']['per_case'])}}}" in numbers
    assert r"\newcommand{\HOinvalid}{0}" in numbers


# Timings differ on every machine and every run (`python -m eval.run_eval` rewrites them in
# metrics.json), so they are left out of the comparison below. Every decision, metric and
# count must still match the committed tables exactly.
TIMING_FILES = {"latency-plot.tex"}
TIMING_MACROS = re.compile(r"^\\newcommand\{\\HO(?:meanms|pms|maxms|imagems|imageshare)\}.*\n?", re.M)


def _without_timings(name: str, text: str) -> str:
    return TIMING_MACROS.sub("", text) if name == "numbers.tex" else text


def test_timing_macros_are_the_only_ones_masked(generated):
    numbers = (generated / "numbers.tex").read_text(encoding="utf-8")
    assert len(TIMING_MACROS.findall(numbers)) == 5  # a renamed macro must not slip out of the check


def test_committed_tables_are_up_to_date(generated):
    stale = [p.name for p in generated.iterdir() if p.name not in TIMING_FILES
             and _without_timings(p.name, (REPORT / "generated" / p.name).read_text(encoding="utf-8"))
             != _without_timings(p.name, p.read_text(encoding="utf-8"))]
    assert not stale, f"run `python docs/report/build.py`: {stale}"


def test_no_email_address_is_committed_in_the_report():
    """Personal information stays out of the repository; the emailed copy reads it from a gitignored file."""
    email = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+")
    assert not email.search((REPORT / "report.tex").read_text(encoding="utf-8"))
    from pypdf import PdfReader
    text = "".join(page.extract_text() or "" for page in PdfReader(REPORT / "report.pdf").pages)
    assert not email.search(text)
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "docs/report/contacts.tex" in ignored and "docs/report/report-with-contacts.*" in ignored
