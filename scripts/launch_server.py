"""Start the TI-Nspire MCP server from an installed plugin.

The first run creates a private Python environment under
%LOCALAPPDATA%\\nspire-mcp\\venv-<hash> and installs the server's packages there
(about a minute, needs internet). Later runs start immediately. Logs go to
%LOCALAPPDATA%\\nspire-mcp\\logs unless NSPIRE_MCP_LOG_DIR is set.

The Lua API search index is not shipped (it is TI's text). The first start downloads TI's two
official PDF guides and builds it in the background, so the server starts at once and the search
tools work about a minute later. A failed build only affects the search tools; it is retried on a
later start.

Only the Python standard library is used here, so any Python 3.10+ can run it.
stdout is reserved for the MCP protocol: everything this script prints goes to stderr.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import time
import venv
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
REQUIREMENTS = PLUGIN_ROOT / "requirements-runtime.txt"
DETACHED_PROCESS, CREATE_NEW_PROCESS_GROUP, CREATE_NO_WINDOW = 0x8, 0x200, 0x08000000


def log(msg: str) -> None:
    print(f"[nspire-mcp launcher] {msg}", file=sys.stderr, flush=True)


def data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "nspire-mcp"


def venv_python(env_dir: Path) -> Path:
    return env_dir / "Scripts" / "python.exe"


def ensure_env() -> Path:
    req_text = REQUIREMENTS.read_text(encoding="utf-8")
    tag = hashlib.sha256((req_text + sys.version).encode("utf-8")).hexdigest()[:10]
    env_dir = data_dir() / f"venv-{tag}"
    marker = env_dir / ".installed"
    py = venv_python(env_dir)
    if marker.is_file() and py.is_file():
        return py

    log(f"First run: creating Python environment in {env_dir} (about a minute)...")
    env_dir.parent.mkdir(parents=True, exist_ok=True)
    venv.EnvBuilder(with_pip=True, clear=True).create(env_dir)
    cmd = [str(py), "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", str(REQUIREMENTS)]
    # pip output must not reach stdout (the MCP channel).
    result = subprocess.run(cmd, stdout=sys.stderr, stderr=sys.stderr)
    if result.returncode != 0:
        raise SystemExit(
            f"pip install failed (exit {result.returncode}). Check the internet connection, "
            f"then delete {env_dir} and restart the client."
        )
    marker.write_text(req_text, encoding="utf-8")
    log("Environment ready.")
    return py


def ensure_docs(py: Path) -> Path:
    """Return the search index path; start a background build if it does not exist yet."""
    bundled = PLUGIN_ROOT / "docs" / "generated" / "sections.json"
    if bundled.is_file():  # a clone where the index was built locally
        return bundled
    docs_dir = data_dir() / "docs"
    out = docs_dir / "sections.json"
    if out.is_file():
        return out
    docs_dir.mkdir(parents=True, exist_ok=True)
    # One build at a time: a build started in the last 10 minutes is still running (or failed
    # and will be retried after that).
    stamp = docs_dir / "build-started"
    if stamp.is_file() and time.time() - stamp.stat().st_mtime < 600:
        return out
    stamp.write_text(str(os.getpid()), encoding="ascii")
    log("Building the Lua API search index in the background (downloads TI's guides)...")
    with open(docs_dir / "docs-build.log", "w", encoding="utf-8") as logf:
        subprocess.Popen(
            [str(py), str(PLUGIN_ROOT / "scripts" / "build_docs.py"),
             "--output", str(out), "--pdf-cache", str(docs_dir / "pdf")],
            stdin=subprocess.DEVNULL, stdout=logf, stderr=logf, close_fds=True,
            creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
        )
    return out


def main() -> int:
    if sys.platform != "win32":
        log("The TI-Nspire MCP server drives the Windows desktop app and only runs on Windows.")
        return 1
    py = ensure_env()
    env = dict(os.environ)
    env["PYTHONPATH"] = str(PLUGIN_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env.setdefault("NSPIRE_MCP_LOG_DIR", str(data_dir() / "logs"))
    if "NSPIRE_DOCS_PATH" not in env:
        try:
            env["NSPIRE_DOCS_PATH"] = str(ensure_docs(py))
        except Exception as exc:  # never block the server on the docs
            log(f"Could not start the docs build: {exc}")
    env["PYTHONUNBUFFERED"] = "1"
    # Inherit stdin/stdout so the client talks to the server directly.
    return subprocess.call([str(py), "-m", "nspire_mcp"], env=env, cwd=str(PLUGIN_ROOT))


if __name__ == "__main__":
    sys.exit(main())
