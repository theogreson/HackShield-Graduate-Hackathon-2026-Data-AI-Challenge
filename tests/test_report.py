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
    numbers = (generated / "numbers.tex").read_text(encoding="utf-8")
    used = set(re.findall(r"\\((?:HO|DEV)[A-Za-z]+)", tex))
    defined = set(re.findall(r"\\newcommand\{\\([A-Za-z]+)\}", numbers))
    assert used <= defined, used - defined


def test_headline_numbers_match_metrics(generated):
    m = json.loads((ROOT / "results/metrics.json").read_text(encoding="utf-8"))
    numbers = (generated / "numbers.tex").read_text(encoding="utf-8")
    assert rf"\newcommand{{\HOcases}}{{{len(m['splits']['heldout']['per_case'])}}}" in numbers
    assert r"\newcommand{\HOinvalid}{0}" in numbers


def test_committed_tables_are_up_to_date(generated):
    stale = [p.name for p in generated.iterdir()
             if (REPORT / "generated" / p.name).read_text(encoding="utf-8") != p.read_text(encoding="utf-8")]
    assert not stale, f"run `python docs/report/build.py`: {stale}"
