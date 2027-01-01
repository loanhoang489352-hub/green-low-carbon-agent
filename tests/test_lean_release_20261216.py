"""Exercise the real asset copier in a synthetic checkout."""
import hashlib
import json
from pathlib import Path

from tests.test_public_server_control import control


def test_runtime_directories_do_not_ship(control):
    keep = ["src/module/data/example.json", "web/data/file.js", "src/paths.py"]
    skip = ["src/data/reports/report.html", "src/data/vector_db/index.bin",
            "src/data/extra.dat", "src/.env.private", "src/module/db.db-wal"]
    for name in keep + skip:
        path = control.ROOT / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name, encoding="utf-8")
    release = Path(control.prepare()["release"])
    files = json.loads((release / "manifest.json").read_text(encoding="utf-8"))["files"]
    for name in keep:
        assert files[name] == hashlib.sha256(name.encode()).hexdigest()
    for name in skip:
        assert not (release / name).exists() and name not in files
        assert (control.ROOT / name).read_text(encoding="utf-8") == name
    assert not (release / "src/data").exists()
