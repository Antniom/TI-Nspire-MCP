"""CLI entrypoint for `python -m nspire_mcp` — runs the MCP server over stdio."""

from __future__ import annotations

import logging
import logging.handlers
import os
import sys
from pathlib import Path

LOG_FORMAT = "%(asctime)s %(levelname)s [%(threadName)s] %(name)s: %(message)s"


def default_log_dir() -> Path:
    override = os.environ.get("NSPIRE_MCP_LOG_DIR", "").strip()
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[1] / "logs"


def configure_logging(log_dir: Path | None = None) -> Path | None:
    """Log to stderr (INFO) and a rotating file (DEBUG). Never to stdout (MCP stdio protocol)."""
    root = logging.getLogger()
    for h in list(root.handlers):
        root.removeHandler(h)
    root.setLevel(logging.DEBUG)

    stderr_handler = logging.StreamHandler(sys.stderr)
    stderr_handler.setLevel(logging.INFO)
    stderr_handler.setFormatter(logging.Formatter(LOG_FORMAT))
    root.addHandler(stderr_handler)

    log_path: Path | None = None
    try:
        directory = log_dir if log_dir is not None else default_log_dir()
        directory.mkdir(parents=True, exist_ok=True)
        log_path = directory / "nspire_mcp.log"
        file_handler = logging.handlers.RotatingFileHandler(
            log_path, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(logging.Formatter(LOG_FORMAT))
        root.addHandler(file_handler)
    except OSError as exc:
        logging.getLogger(__name__).warning("File logging disabled: %s", exc)
        log_path = None

    # Third-party chatter stays out of the debug log.
    for noisy in ("comtypes", "PIL", "anyio", "httpx", "mcp"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return log_path


_CRASH_FILE = None


def enable_crash_tracebacks(log_dir: Path | None = None) -> None:
    """On a native crash (access violation, heap corruption...) write every thread's Python
    stack to logs/crash.log, so the failing call can be found."""
    global _CRASH_FILE
    import faulthandler

    try:
        directory = log_dir if log_dir is not None else default_log_dir()
        directory.mkdir(parents=True, exist_ok=True)
        _CRASH_FILE = open(directory / "crash.log", "a", encoding="utf-8")  # kept open for faulthandler
        _CRASH_FILE.write(f"\n=== nspire-mcp pid {os.getpid()} started ===\n")
        _CRASH_FILE.flush()
        faulthandler.enable(file=_CRASH_FILE, all_threads=True)
    except OSError:
        faulthandler.enable(file=sys.stderr, all_threads=True)


def main() -> None:
    log_path = configure_logging()
    enable_crash_tracebacks()
    if log_path is not None:
        logging.getLogger("nspire_mcp").info("Logging to %s", log_path)
    from .server import mcp

    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
