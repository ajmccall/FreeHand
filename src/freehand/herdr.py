"""Optional lifecycle reporting for sessions running inside Herdr or herdr-core."""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
from typing import Any


class HerdrReporter:
    """Report a Freehand session without making Herdr a runtime dependency."""

    SOURCE = "freehand"
    AGENT = "freehand"
    _COMMAND_TIMEOUT_S = 1.0

    def __init__(self, session_id: str, *, output: Any = None, start_idle: bool = True) -> None:
        self.session_id = session_id
        self.output = output or sys.stdout
        self._herdr = self._herdr_command()
        self._core = self._core_enabled()
        self._closed = False
        self._released = False
        self._sequence = max(1, time.time_ns() // 1_000_000)
        self._reports: queue.Queue[list[str] | None] | None = None
        self._worker: threading.Thread | None = None
        if self._herdr:
            self._reports = queue.Queue()
            self._worker = threading.Thread(target=self._run_reports, name="freehand-herdr", daemon=True)
            self._worker.start()
        if start_idle:
            self.state("idle", resume=True)

    @property
    def enabled(self) -> bool:
        return bool(self._herdr or self._core)

    def state(self, state: str, *, message: str | None = None, resume: bool = False) -> None:
        """Report a lifecycle state; failures are deliberately invisible to Freehand."""
        if self._closed or not self.enabled:
            return
        sequence = self._next_sequence()
        message = self._safe_message(message)
        if self._herdr:
            args = [
                *self._herdr,
                "pane",
                "report-agent",
                os.environ["HERDR_PANE_ID"],
                "--source",
                self.SOURCE,
                "--agent",
                self.AGENT,
                "--state",
                state,
                "--seq",
                str(sequence),
            ]
            if message:
                args.extend(("--message", message))
            if resume:
                args.extend(("--agent-session-id", self.session_id, "--", "freehand", "--resume", self.session_id))
            self._enqueue(args)
        if self._core:
            self._write_osc("clear" if state == "clear" else state, message)

    def release(self) -> None:
        """Release this pane when the Freehand process is actually leaving."""
        if self._closed or self._released or not self.enabled:
            return
        self._released = True
        sequence = self._next_sequence()
        if self._herdr:
            self._enqueue([
                *self._herdr,
                "pane",
                "release-agent",
                os.environ["HERDR_PANE_ID"],
                "--source",
                self.SOURCE,
                "--agent",
                self.AGENT,
                "--seq",
                str(sequence),
            ])
        if self._core:
            self._write_osc("clear", None)

    def close(self) -> None:
        if self._closed:
            return
        self.release()
        self._closed = True
        if self._reports is not None:
            self._reports.put(None)
        if self._worker is not None:
            self._worker.join(self._COMMAND_TIMEOUT_S)

    def _herdr_command(self) -> list[str] | None:
        if os.environ.get("HERDR_ENV") != "1":
            return None
        if not os.environ.get("HERDR_PANE_ID"):
            return None
        path = os.environ.get("HERDR_BIN_PATH")
        return [path] if path else None

    def _core_enabled(self) -> bool:
        if os.environ.get("HERDR_ENV") == "1" or not os.environ.get("HC_TERMINAL_ID"):
            return False
        try:
            return bool(self.output.isatty())
        except (AttributeError, OSError):
            return False

    @staticmethod
    def _safe_message(message: str | None) -> str | None:
        if not message:
            return None
        clean = "".join(" " if ord(char) < 32 else char for char in message)
        return clean.replace(":", " ")[:256]

    def _next_sequence(self) -> int:
        self._sequence = max(self._sequence + 1, time.time_ns() // 1_000_000)
        return self._sequence

    def _enqueue(self, args: list[str]) -> None:
        if self._reports is not None:
            self._reports.put(args)

    def _run_reports(self) -> None:
        assert self._reports is not None
        while True:
            args = self._reports.get()
            if args is None:
                return
            try:
                subprocess.run(
                    args,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=False,
                    timeout=self._COMMAND_TIMEOUT_S,
                )
            except (OSError, subprocess.SubprocessError):
                pass

    def _write_osc(self, state: str, message: str | None) -> None:
        fields = [f"state={state}", f"app={self.AGENT}"]
        if message:
            fields.append(f"msg={message.replace(':', ' ')}")
        try:
            self.output.write("\x1b]7501;" + ":".join(fields) + "\x1b\\")
            self.output.flush()
        except (OSError, AttributeError):
            pass

    def __enter__(self) -> "HerdrReporter":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()
