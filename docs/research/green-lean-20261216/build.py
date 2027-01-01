"""Build a local-only snapshot from pinned files, never switch a service."""
from datetime import datetime, timezone
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[3]
WORK = ROOT / ".dev-run/green-lean-20261216"
BASE = ROOT / ".public-run/releases/20261213-104055-8aed00"
MANIFEST = "f141e2ce64cf91ee6b747d91c0e500077349f6cfaef247638e397917fd3ddae5"
TARGETS = {
    "src/agent/context_builder.py", "src/agent/core.py", "src/agent/llm_reasoner.py",
    "src/agent/energy/handler.py", "src/agent/energy/task_state.py",
    "src/user_profile/conversation_facts.py", "src/user_profile/domain_mining.py",
    "src/agent/tool_dispatcher.py", "src/llm/client.py", "src/agent/reflector.py",
}
ADDED = {"src/agent/travel/observation.py"}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def build(name):
    assert name.isascii() and name.isalnum() and name != "original"
    manifest = BASE / "manifest.json"
    assert digest(manifest) == MANIFEST
    files = json.loads(manifest.read_text(encoding="utf8"))["files"]
    assert TARGETS <= files.keys() and not ADDED.intersection(files)
    assert all(digest(BASE / key) == sha for key, sha in files.items())
    spec = importlib.util.spec_from_file_location("release_filter", ROOT / "scripts/public_server.py")
    copier = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(copier)
    copier.ROOT = BASE
    dest = WORK / name
    dest.mkdir(parents=True, exist_ok=False)
    for asset in copier.ASSETS:
        shutil.copytree(BASE / asset, dest / asset, ignore=copier._ignore_release_files)
    for key in ("requirements.txt", "LICENSE"):
        shutil.copy2(BASE / key, dest / key)
    removed = {key for key in files if key.startswith(("src/data/reports/", "src/data/vector_db/"))}
    kept = {key: value for key, value in files.items() if key not in removed}
    assert len(removed) == 299
    assert {p.relative_to(dest).as_posix(): digest(p) for p in dest.rglob("*") if p.is_file()} == kept
    if name != "reference":
        for key in TARGETS | ADDED:
            shutil.copy2(ROOT / key, dest / key)
    result = {p.relative_to(dest).as_posix(): digest(p) for p in sorted(dest.rglob("*")) if p.is_file()}
    hashes = {k: v for k, v in result.items() if kept.get(k) != v}
    assert set(hashes) == (set() if name == "reference" else TARGETS | ADDED)
    def metrics(path, names):
        code = [key for key in names if key.startswith("src/") and key.endswith(".py")]
        return dict(files=len(names), bytes=sum((path / key).stat().st_size for key in names),
                    python_files=len(code), python_lines=sum(len((path / k).read_bytes().splitlines()) for k in code))
    record = dict(base_id=BASE.name, base_manifest=MANIFEST, before=metrics(BASE, files),
                  filtered=metrics(BASE, kept), excluded=metrics(BASE, removed),
                  candidate=metrics(dest, result), unchanged=len(result) - len(hashes), changes=hashes,
                  builder=digest(ROOT / "scripts/public_server.py"))
    new_manifest = dest / "manifest.json"
    new_manifest.write_text(json.dumps({"created_at": datetime.now(timezone.utc).isoformat(),
                                        "files": result}, indent=2, ensure_ascii=False), encoding="utf8")
    record["manifest_sha256"] = digest(new_manifest)
    (WORK / (name + "-build.json")).write_text(json.dumps(record, indent=2), encoding="utf8")
    print(record["before"], record["candidate"], record["unchanged"], record["manifest_sha256"])
    # Keep harness files outside the release tree. pytest imports this exact
    # source through a separate test checkout, with its own DATA_DIR.
    test = WORK / (name + "-test")
    shutil.copytree(dest, test)
    for subdir in ("tests", "scripts"):
        (test / subdir).mkdir()
    for path in (ROOT / "tests").glob("*.py"):
        shutil.copy2(path, test / "tests" / path.name)
    cases = "tests/eval/agent_stage_cases_v1.json"
    (test / "tests/eval").mkdir()
    shutil.copy2(ROOT / cases, test / cases)
    shutil.copy2(ROOT / "scripts/public_server.py", test / "scripts/public_server.py")
    assert all(digest(test / key) == sha for key, sha in result.items())


if __name__ == "__main__":
    build(sys.argv[1])
