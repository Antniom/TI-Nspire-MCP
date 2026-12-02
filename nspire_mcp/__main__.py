"""CLI entrypoint for `python -m nspire_mcp` — runs the MCP server over stdio."""

from __future__ import annotations

import logging
import sys


def _configure_stderr_logging() -> None:
    """Route all Python logging strictly to stderr so stdout remains clean for MCP stdio."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
        force=True,
    )


def main() -> None:
    _configure_stderr_logging()
    from .server import mcp

    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
