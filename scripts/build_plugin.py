"""Build a private, source-only plugin archive and an isolated local marketplace."""

import argparse
import json
from pathlib import Path
import shutil
import zipfile


def build(destination):
    root = Path(__file__).resolve().parents[1]
    destination = Path(destination).resolve()
    if destination.exists():
        raise ValueError("Choose a new build directory")
    plugin = destination/"plugins"/"cell-counting"
    plugin.mkdir(parents=True)
    for name in ("plugin.json", "pyproject.toml", "requirements.lock", "README.md"):
        shutil.copy2(root/name, plugin/name)
    for name in (".codex-plugin", "skills", "src/cell_counting"):
        shutil.copytree(root/name, plugin/name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    manifest = json.loads((plugin/"plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "cell-counting"
    assert len(manifest["extensions"]["com.openai"]["interface"]["shortDescription"]) <= 30
    compatibility = json.loads((plugin/".codex-plugin/plugin.json").read_text(encoding="utf-8"))
    assert (compatibility["name"], compatibility["version"]) == (manifest["name"], manifest["version"])
    archive = destination/f"cell-counting-{manifest['version']}.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as packed:
        for source in sorted(plugin.rglob("*")):
            if source.is_file():
                packed.write(source, source.relative_to(plugin).as_posix())
    with zipfile.ZipFile(archive) as packed:
        assert {"plugin.json", ".codex-plugin/plugin.json", "skills/count-cells/SKILL.md", "src/cell_counting/chat.py", "src/cell_counting/criteria.json"} <= set(packed.namelist())
        assert not any(name.startswith(("data/", "outputs/", "local_validation/", ".git/", ".venv/")) for name in packed.namelist())
        assert packed.testzip() is None
    catalog = destination/".agents/plugins/marketplace.json"
    catalog.parent.mkdir(parents=True)
    catalog.write_text(json.dumps(dict(name="rimwoo-cell-counting-local", interface=dict(displayName="Cell Counting (local)"), plugins=[dict(name="cell-counting", source=dict(source="local", path="./plugins/cell-counting"), policy=dict(installation="AVAILABLE", authentication="ON_INSTALL"), category="Productivity")]), indent=2), encoding="utf-8")
    print(json.dumps(dict(marketplace=str(destination), archive=str(archive)), ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    build(parser.parse_args().destination)
