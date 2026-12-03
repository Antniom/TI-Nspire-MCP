"""Assemble the installable plugin and the Claude.ai skill zip into dist/.

  dist/ti-nspire/              plugin folder (Claude Code: --plugin-dir)
  dist/ti-nspire.plugin        same folder zipped (Cowork / Claude desktop: install from file)
  dist/ti-nspire-lua-skill.zip skill only (Claude.ai: Settings > Capabilities > Skills > Upload)

Run: python scripts/build_plugin.py
"""
from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
OUT = DIST / "ti-nspire"
IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".pytest_cache")


def zip_dir(src: Path, dest: Path, arc_root: str = "") -> None:
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(src.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts:
                zf.write(p, (Path(arc_root) / p.relative_to(src)).as_posix())


def main() -> None:
    # The repository root is the plugin (GitHub installs use it as is); this copies only the
    # files an installed plugin needs. TI's guide text is not bundled: the launcher downloads
    # the guides and builds the search index on first start.
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    for d in (".claude-plugin", "nspire_mcp", "skills"):
        shutil.copytree(ROOT / d, OUT / d, ignore=IGNORE)
    (OUT / "scripts").mkdir()
    for f in (".mcp.json", "requirements-runtime.txt", "README.md",
              "scripts/launch_server.py", "scripts/build_docs.py"):
        shutil.copy2(ROOT / f, OUT / f)

    zip_dir(OUT, DIST / "ti-nspire.plugin")
    zip_dir(ROOT / "skills" / "ti-nspire-lua", DIST / "ti-nspire-lua-skill.zip", "ti-nspire-lua")
    for f in ("ti-nspire.plugin", "ti-nspire-lua-skill.zip"):
        print(f"{DIST / f}  {(DIST / f).stat().st_size // 1024} KB")
    print(f"{OUT}")


if __name__ == "__main__":
    main()
