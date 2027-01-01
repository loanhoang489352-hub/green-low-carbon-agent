"""Isolated test/measurement process. Run with -B -I from the checkout."""
import os
import shutil
from pathlib import Path
import sys
import tempfile


def main():
    root = Path(__file__).resolve().parents[3]
    work = root / ".dev-run" / "green-lean-20261216"
    work.mkdir(exist_ok=True, parents=True)
    tree = Path(sys.argv[1]).resolve()
    assert tree == root or tree.is_relative_to(work)
    src = tree / "src"
    assert (src / "agent/core.py").is_file()
    tmp = Path(tempfile.mkdtemp(dir=work, prefix="isolated-")).resolve()
    os.chdir(tree)
    tempfile.tempdir = str(tmp)
    sys.path[:0] = [str(src), str(tree)]
    os.environ.update(DATA_DIR=str(tmp), KNOWLEDGE_BASE_DIR=str(tmp / "kb"),
                      ENV_FILE=str(tmp / "empty.env"), PYTHONDONTWRITEBYTECODE="1",
                      LLM_MOCK="true", JEV_ENERGY_RANKING_MODE="off", JEV_ROUTING_MODE="off",
                      UNDERSTANDING_MODE="rules", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1",
                      PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    # Tests verify citations against the shipped, public knowledge files.
    # The paired measurement intentionally uses the same empty KG on both arms.
    if sys.argv[2] == "measure":
        (tmp / "kb").mkdir()
    else:
        shutil.copytree(tree / "knowledge_base", tmp / "kb")
    (tmp / "empty.env").touch()
    blocked = []

    def guard(event, args):
        if event in ("socket.connect", "socket.getaddrinfo"):
            blocked.append(event)
            raise RuntimeError("offline")
        if event == "sqlite3.connect" and args[0] != ":memory:":
            raw = os.fsdecode(args[0])
            location = (Path.from_uri(raw.partition("?")[0]) if raw.startswith("file:")
                        else Path(raw)).resolve()
            if not location.is_relative_to(tmp):
                blocked.append(event)
                raise RuntimeError("database outside fixture")
    sys.addaudithook(guard)
    if sys.argv[2] == "measure":
        sys.path.append(str(Path(__file__).resolve().parent))
        from measure import measure
        measure(root, tmp, work / (tree.name + ".json"))
        code = 0
    else:
        import pytest
        code = pytest.main(["-q", "-p", "no:cacheprovider", "--tb=short",
                            "--basetemp", str(tmp / "pytest"), *sys.argv[2:]])
    print("Blocked boundary attempts:", len(blocked), sorted(set(blocked)))
    return code or int(bool(blocked))


if __name__ == "__main__":
    sys.exit(main())
