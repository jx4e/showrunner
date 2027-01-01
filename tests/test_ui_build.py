"""showrunner/ui/ is built from ui/ and committed, since installing with uv can't build it."""
import shutil
import subprocess
from pathlib import Path

import pytest

UI = Path(__file__).parents[1] / "ui"
BUILT = UI.parent / "showrunner" / "ui"


def files(folder):
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.mark.skipif(not (UI / "node_modules").is_dir() or not shutil.which("npm"),
                    reason="needs `npm install` in ui/")
def test_committed_build_is_up_to_date(tmp_path):
    subprocess.run(["npm", "run", "build", "--", "--outDir", str(tmp_path / "ui")], cwd=UI,
                   check=True, capture_output=True)
    new, old = files(tmp_path / "ui"), files(BUILT)
    assert new.keys() == old.keys() and all(new[k] == old[k] for k in new), \
        "run `npm run build` in ui/ and commit showrunner/ui/"
