"""Start the TI-Nspire MCP server from an installed plugin.

The first run creates a private Python environment under
%LOCALAPPDATA%\\nspire-mcp\\venv-<hash> and installs the server's packages there
(about a minute, needs internet). Later runs start immediately. Logs go to
%LOCALAPPDATA%\\nspire-mcp\\logs unless NSPIRE_MCP_LOG_DIR is set.

Only the Python standard library is used here, so any Python 3.10+ can run it.
stdout is reserved for the MCP protocol: everything this script prints goes to stderr.
"""
from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import venv
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
REQUIREMENTS = PLUGIN_ROOT / "requirements-runtime.txt"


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


def main() -> int:
    if sys.platform != "win32":
        log("The TI-Nspire MCP server drives the Windows desktop app and only runs on Windows.")
        return 1
    py = ensure_env()
    env = dict(os.environ)
    env["PYTHONPATH"] = str(PLUGIN_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    env.setdefault("NSPIRE_MCP_LOG_DIR", str(data_dir() / "logs"))
    env["PYTHONUNBUFFERED"] = "1"
    # Inherit stdin/stdout so the client talks to the server directly.
    return subprocess.call([str(py), "-m", "nspire_mcp"], env=env, cwd=str(PLUGIN_ROOT))


if __name__ == "__main__":
    sys.exit(main())
