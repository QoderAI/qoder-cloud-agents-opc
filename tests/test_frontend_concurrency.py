from pathlib import Path


def test_project_refresh_discards_stale_async_snapshot():
    source = (
        Path(__file__).resolve().parents[1] / "app" / "api" / "static" / "app.js"
    ).read_text(encoding="utf-8")
    start = source.index("async function renderProject(pid)")
    end = source.index("\nfunction delResource", start)
    render = source[start:end]
    assert "const generation = ++_projRenderGeneration" in render
    assert "if (generation !== _projRenderGeneration) return" in render
    assert render.index("await Promise.all") < render.index(
        "if (generation !== _projRenderGeneration) return"
    ) < render.index("window._projData =")
