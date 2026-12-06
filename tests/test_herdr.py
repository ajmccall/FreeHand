from __future__ import annotations

import io

from freehand import herdr


class TtyBuffer(io.StringIO):
    def isatty(self) -> bool:
        return True


def test_reporter_is_quiet_outside_herdr(monkeypatch):
    monkeypatch.delenv("HERDR_ENV", raising=False)
    monkeypatch.delenv("HC_TERMINAL_ID", raising=False)
    output = TtyBuffer()

    reporter = herdr.HerdrReporter("session", output=output)
    reporter.state("working")
    reporter.close()

    assert not reporter.enabled
    assert output.getvalue() == ""


def test_reporter_uses_herdr_cli_and_registers_resume(monkeypatch):
    monkeypatch.setenv("HERDR_ENV", "1")
    monkeypatch.setenv("HERDR_PANE_ID", "w1:p2")
    monkeypatch.setenv("HERDR_BIN_PATH", "/bin/herdr")
    calls: list[list[str]] = []
    monkeypatch.setattr(herdr.subprocess, "run", lambda args, **_: calls.append(args))

    reporter = herdr.HerdrReporter("session-123")
    reporter.state("working")
    reporter.close()

    assert [args[1:3] for args in calls] == [
        ["pane", "report-agent"], ["pane", "report-agent"], ["pane", "release-agent"]
    ]
    assert ["--agent", "freehand"] == calls[0][calls[0].index("--agent"):calls[0].index("--agent") + 2]
    assert calls[0][calls[0].index("--agent-session-id") + 1] == "session-123"
    assert calls[0][-3:] == ["freehand", "--resume", "session-123"]
    assert "--agent-session-id" not in calls[1]
    assert calls[2][calls[2].index("--seq") + 1] > calls[1][calls[1].index("--seq") + 1]


def test_reporter_uses_osc_for_herdr_core(monkeypatch):
    monkeypatch.delenv("HERDR_ENV", raising=False)
    monkeypatch.setenv("HC_TERMINAL_ID", "t3")
    output = TtyBuffer()

    reporter = herdr.HerdrReporter("session", output=output)
    reporter.state("working")
    reporter.state("blocked", message="Choose an option")
    reporter.close()

    text = output.getvalue()
    assert "\x1b]7501;state=idle:app=freehand\x1b\\" in text
    assert "\x1b]7501;state=working:app=freehand\x1b\\" in text
    assert "\x1b]7501;state=blocked:app=freehand:msg=Choose an option\x1b\\" in text
    assert text.endswith("\x1b]7501;state=clear:app=freehand\x1b\\")
