"""Unit tests for `nspire_mcp.consent` and MCP server GUI consent gating."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

import nspire_mcp.consent as consent_mod
from nspire_mcp.consent import (
    CONSENT_DECLINED_ERROR,
    CONSENT_ENV_VAR,
    CONSENT_MB_FLAGS,
    CONSENT_TEXT,
    CONSENT_TITLE,
    IDNO,
    IDYES,
    MB_DEFBUTTON2,
    MB_ICONWARNING,
    MB_SETFOREGROUND,
    MB_TOPMOST,
    MB_YESNO,
    ConsentDeniedError,
    GuiConsentGate,
)
from nspire_mcp.docs_index import DocsIndex
from nspire_mcp.gui.nspire import GUI_LOCK
from nspire_mcp.server import create_server


EXPECTED_GUI_WARNING_SENTENCE = (
    "Before your first GUI action, warn the user in chat not to touch the keyboard, "
    "mouse or clipboard while TI-Nspire is being controlled; a Windows confirmation box "
    "will ask them to agree."
)

GATED_GUI_TOOLS: list[tuple[str, dict[str, Any]]] = [
    ("nspire_launch", {}),
    ("nspire_screenshot", {"window": "main"}),
    ("nspire_calculate", {"expression": "1+1"}),
    ("nspire_run_lua_script", {"code": "local x = 1"}),
    ("nspire_get_console", {}),
    ("nspire_send_keys", {"keys": ["enter"]}),
    ("nspire_paste_text", {"text": "hello"}),
    ("nspire_click", {"x": 0.5, "y": 0.5}),
    ("nspire_save_document", {"path": r"C:\temp\demo.tns"}),
    ("nspire_open_document", {"path": r"C:\temp\demo.tns"}),
    ("nspire_dismiss_dialog", {}),
]


class _FakeDriver:
    """Minimal stub NspireDriver recording which methods were called."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def launch(self) -> dict[str, Any]:
        self.calls.append("launch")
        return {"running": True, "title": "TI-Nspire"}

    def status(self) -> dict[str, Any]:
        self.calls.append("status")
        return {"running": False, "dpi_scale": 1.0}

    def screenshot(self, window: str = "main") -> bytes:
        self.calls.append("screenshot")
        return b"\x89PNG\r\n\x1a\n"

    def calculate(self, expression: str, approximate: bool = False) -> dict[str, Any]:
        self.calls.append("calculate")
        return {"ok": True, "expression": expression, "result": "2", "approximate": approximate}

    def run_lua_script(
        self,
        code: str,
        title: str = "mcp_script",
        new_page: bool = False,
        skip_syntax_check: bool = False,
    ) -> tuple[dict[str, Any], bytes | None]:
        self.calls.append("run_lua_script")
        return {"status": "running", "console_new": ""}, b"\x89PNG\r\n\x1a\n"

    def get_console(self) -> str:
        self.calls.append("get_console")
        return ""

    def send_keys(self, keys: list[str], window: str = "main") -> dict[str, Any]:
        self.calls.append("send_keys")
        return {"sent": keys, "window": window, "title": "TI-Nspire"}

    def paste_text(self, text: str, window: str = "main") -> dict[str, Any]:
        self.calls.append("paste_text")
        return {"pasted_chars": len(text), "window": window, "title": "TI-Nspire"}

    def click(
        self,
        x: float,
        y: float,
        window: str = "main",
        relative: bool = True,
    ) -> dict[str, Any]:
        self.calls.append("click")
        return {"clicked_screen": {"x": 10, "y": 20}, "window": window, "relative": relative}

    def save_document(self, path: str) -> dict[str, Any]:
        self.calls.append("save_document")
        return {"saved": True, "path": path}

    def open_document(self, path: str) -> dict[str, Any]:
        self.calls.append("open_document")
        return {"opened": True, "path": path}

    def dismiss_dialog(self) -> dict[str, Any]:
        self.calls.append("dismiss_dialog")
        return {"dismissed": True, "keys_sent": ["enter"]}


def test_consent_flags_default_to_no() -> None:
    expected = MB_YESNO | MB_ICONWARNING | MB_TOPMOST | MB_SETFOREGROUND | MB_DEFBUTTON2
    assert CONSENT_MB_FLAGS == expected


def test_yes_grants_and_caches_for_process_lifetime(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(CONSENT_ENV_VAR, raising=False)
    calls: list[tuple[str, str, int]] = []

    def fake_box(text: str, title: str, flags: int) -> int:
        assert not GUI_LOCK.locked(), "Consent dialog must never hold GUI_LOCK while waiting"
        calls.append((text, title, flags))
        return IDYES

    gate = GuiConsentGate(message_box=fake_box)
    gate.require_consent()
    gate.require_consent()
    gate.require_consent()

    assert len(calls) == 1
    assert calls[0] == (CONSENT_TEXT, CONSENT_TITLE, CONSENT_MB_FLAGS)


def test_no_declines_with_error_and_60s_cooldown_fake_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(CONSENT_ENV_VAR, raising=False)
    now = [1000.0]
    responses = [IDNO, IDYES]
    calls: list[float] = []

    def fake_box(text: str, title: str, flags: int) -> int:
        calls.append(now[0])
        return responses.pop(0)

    gate = GuiConsentGate(clock=lambda: now[0], message_box=fake_box)

    # Initial refusal prompts once and raises the exact MCP decline message.
    with pytest.raises(ConsentDeniedError) as exc0:
        gate.require_consent()
    assert str(exc0.value) == CONSENT_DECLINED_ERROR
    assert len(calls) == 1

    # Retries within 60s must fail immediately without showing another MessageBox.
    now[0] = 1030.0
    with pytest.raises(ConsentDeniedError) as exc1:
        gate.require_consent()
    assert str(exc1.value) == CONSENT_DECLINED_ERROR
    assert len(calls) == 1

    now[0] = 1059.9
    with pytest.raises(ConsentDeniedError) as exc2:
        gate.require_consent()
    assert str(exc2.value) == CONSENT_DECLINED_ERROR
    assert len(calls) == 1

    # At 60s elapsed, a new call prompts again; clicking Yes grants and caches.
    now[0] = 1060.0
    gate.require_consent()
    assert len(calls) == 2

    now[0] = 1065.0
    gate.require_consent()
    assert len(calls) == 2


def test_env_var_pregrants_consent(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def fake_box(text: str, title: str, flags: int) -> int:
        calls.append(1)
        return IDNO

    gate = GuiConsentGate(message_box=fake_box)

    monkeypatch.setenv(CONSENT_ENV_VAR, "1")
    gate.require_consent()
    assert calls == []

    # Values other than "1" must not pre-grant consent.
    monkeypatch.setenv(CONSENT_ENV_VAR, "0")
    with pytest.raises(ConsentDeniedError):
        gate.require_consent()
    assert len(calls) == 1


def test_module_level_require_gui_consent_uses_message_box(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(CONSENT_ENV_VAR, raising=False)
    gate = consent_mod.get_consent_gate()
    gate.reset()
    calls: list[tuple[str, str, int]] = []

    def fake_box(text: str, title: str, flags: int) -> int:
        calls.append((text, title, flags))
        return IDYES

    monkeypatch.setattr(consent_mod, "_show_windows_message_box", fake_box)
    try:
        consent_mod.require_gui_consent()
        consent_mod.require_gui_consent()
        assert len(calls) == 1
    finally:
        gate.reset()


def test_server_gates_all_gui_tools_and_exempts_status(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv(CONSENT_ENV_VAR, raising=False)
    now = [500.0]
    next_response = [IDNO]
    box_calls: list[float] = []

    def fake_box(text: str, title: str, flags: int) -> int:
        assert not GUI_LOCK.locked()
        box_calls.append(now[0])
        return next_response[0]

    gate = GuiConsentGate(clock=lambda: now[0], message_box=fake_box)
    driver = _FakeDriver()
    server = create_server(
        docs_index=DocsIndex(tmp_path / "missing.json"),
        driver=driver,  # type: ignore[arg-type]
        consent_gate=gate,
    )

    # nspire_status is read-only and MUST NOT be gated by consent.
    status_res = asyncio.run(server.call_tool("nspire_status", {}))
    assert not status_res.is_error
    assert json.loads(status_res.content[0].text)["running"] is False
    assert driver.calls == ["status"]
    assert box_calls == []

    # Every GUI tool is gated; declining blocks all of them with only 1 prompt during the 60s cooldown.
    for tool_name, args in GATED_GUI_TOOLS:
        res = asyncio.run(server.call_tool(tool_name, args))
        assert res.is_error is True, f"{tool_name} should return MCP error when consent is declined"
        assert res.content[0].text == CONSENT_DECLINED_ERROR
    assert len(box_calls) == 1
    assert driver.calls == ["status"]

    # After 60s cooldown, approving grants consent for subsequent GUI calls.
    now[0] = 560.0
    next_response[0] = IDYES
    launch_res = asyncio.run(server.call_tool("nspire_launch", {}))
    assert not launch_res.is_error
    dismiss_res = asyncio.run(server.call_tool("nspire_dismiss_dialog", {}))
    assert not dismiss_res.is_error
    assert len(box_calls) == 2
    assert driver.calls == ["status", "launch", "dismiss_dialog"]


def test_server_instructions_and_gui_tool_descriptions_warn_user(tmp_path: Path) -> None:
    server = create_server(docs_index=DocsIndex(tmp_path / "missing.json"))

    instructions = getattr(server, "instructions", None) or getattr(
        getattr(server, "_mcp_server", None), "instructions", ""
    )
    assert instructions
    assert "Windows confirmation box" in instructions
    assert "keyboard, mouse" in instructions

    tools = asyncio.run(server.list_tools())
    by_name = {t.name: t for t in tools}

    # No tool may exist to grant consent programmatically.
    assert not any("consent" in name.lower() for name in by_name)

    for tool_name, _ in GATED_GUI_TOOLS:
        desc = by_name[tool_name].description or ""
        assert EXPECTED_GUI_WARNING_SENTENCE in desc, f"{tool_name} missing required GUI consent warning"

    assert EXPECTED_GUI_WARNING_SENTENCE not in (by_name["nspire_status"].description or "")
