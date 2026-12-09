import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_package_imports():
    import vericlaim

    assert vericlaim.__version__


def test_starter_data_present():
    assert (ROOT / "data/sample-claim/claim.json").is_file()
    assert (ROOT / "data/synthetic-dataset/claims.json").is_file()
    assert (ROOT / "contracts/evidence-store.schema.json").is_file()


def test_svg_rasterizer_available():
    from reportlab.graphics import renderPM
    from svglib.svglib import svg2rlg

    drawing = svg2rlg(str(ROOT / "data/sample-claim/damage-left-side.svg"))
    img = renderPM.drawToPIL(drawing)
    assert img.size[0] > 0 and img.size[1] > 0


def test_module_entry_point_runs():
    proc = subprocess.run([sys.executable, "-m", "vericlaim", "--help"], cwd=ROOT, capture_output=True)
    assert proc.returncode == 0 and b"run-synthetic" in proc.stdout
