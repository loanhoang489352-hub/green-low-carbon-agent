"""Regression tests for Wave 13 Desktop Split-Pane Live Artifact Canvas."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(r"d:\green-agent")


def test_wave13_split_pane_artifact_canvas_wired():
    html = (ROOT / "web/index.html").read_text(encoding="utf-8")
    assert 'id="ga-artifact-pane"' in html
    assert 'id="ga-ap-iframe"' in html
    assert "window.ArtifactCanvas" in html
    assert "window.ArtifactCanvas?.syncFromMessage?.(messageEl, toolResult || null);" in html
    assert "window.ArtifactCanvas?.reset?.();" in html

    css = (ROOT / "web/codex-ui.css").read_text(encoding="utf-8")
    assert "@media (min-width: 1180px)" in css
    assert ".main-content.has-artifact-pane" in css
    assert ".ga-artifact-pane { display: none; }" in css
