"""Access codes and daily question caps, for sharing the app.

Configured from the environment (see deploy/.env.example):
  ACCESS_CODES           "name:code,name:code". Empty or unset: no gate (local development).
  ACCESS_OPEN            "1": no codes needed, but the caps still apply, counted under the
                         name "public" (an open link that cannot run up an unlimited bill).
  DAILY_LIMIT_PER_CODE   questions per code per day (default 30)
  DAILY_LIMIT_TOTAL      questions per day across all codes (default 100)
  USAGE_LOG              JSON-lines log (default data/state/usage.jsonl): one "ask" line when
                         a question is counted, one "answer" line when the agent finishes
                         (answer text, final SQL, status, seconds, token usage). Today's
                         counts are reloaded from the "ask" lines at startup, so a restart
                         does not reset the caps.

A "day" is a calendar day in US Eastern time (when NBA games are played and the nightly
update runs). Only questions are counted: browsing metadata and tag search is free.
"""
from __future__ import annotations

import hmac
import json
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
DAY_TZ = ZoneInfo("America/New_York")


def parse_codes(spec: str | None) -> dict[str, str]:
    """'alice:abc123,bob:def456' -> {'abc123': 'alice', 'def456': 'bob'}."""
    out: dict[str, str] = {}
    for part in (spec or "").split(","):
        part = part.strip()
        if not part:
            continue
        name, sep, code = part.partition(":")
        if not sep or not name.strip() or len(code.strip()) < 8:
            raise ValueError("ACCESS_CODES entries must be name:code with a code of 8+ characters")
        out[code.strip()] = name.strip()
    return out


class AccessDenied(Exception):
    """No or unknown access code (HTTP 401)."""


class LimitReached(Exception):
    """A daily cap is used up (HTTP 429)."""


@dataclass
class Access:
    codes: dict[str, str]                 # code -> name
    per_code: int = 30
    total: int = 100
    log_path: Path | None = None
    open: bool = False                    # no codes, caps on
    clock: callable = time.time
    _used: dict[str, int] = field(default_factory=dict)
    _day: str = ""
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @classmethod
    def from_env(cls) -> "Access":
        log = os.environ.get("USAGE_LOG") or str(ROOT / "data" / "state" / "usage.jsonl")
        a = cls(codes=parse_codes(os.environ.get("ACCESS_CODES")),
                per_code=int(os.environ.get("DAILY_LIMIT_PER_CODE", 30)),
                total=int(os.environ.get("DAILY_LIMIT_TOTAL", 100)),
                log_path=Path(log),
                open=os.environ.get("ACCESS_OPEN", "").strip().lower() in ("1", "true", "yes"))
        a._load_today()
        return a

    @property
    def enabled(self) -> bool:
        """A code is required."""
        return bool(self.codes) and not self.open

    @property
    def capped(self) -> bool:
        return self.enabled or self.open

    def _today(self) -> str:
        return datetime.fromtimestamp(self.clock(), DAY_TZ).date().isoformat()

    def _roll(self) -> None:
        day = self._today()
        if day != self._day:
            self._day, self._used = day, {}

    def _load_today(self) -> None:
        self._roll()
        if not self.log_path or not self.log_path.exists():
            return
        for line in self.log_path.read_text().splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("day") == self._day and e.get("event") == "ask":
                self._used[e["name"]] = self._used.get(e["name"], 0) + 1

    def identify(self, code: str | None) -> str:
        """The name for a code. Raises AccessDenied. Without codes configured: 'local'."""
        if self.open:
            return "public"
        if not self.enabled:
            return "local"
        for known, name in self.codes.items():
            if code and hmac.compare_digest(code.encode(), known.encode()):
                return name
        raise AccessDenied("Enter a valid access code.")

    def status(self, name: str) -> dict:
        with self._lock:
            self._roll()
            used = self._used.get(name, 0)
            total_used = sum(self._used.values())
            left = min(self.per_code - used, self.total - total_used)
            return {"name": name, "used_today": used, "limit_per_day": self.per_code,
                    "remaining_today": max(0, left) if self.capped else None}

    def charge(self, name: str, question: str) -> dict:
        """Count one question for `name`, or raise LimitReached. Returns the new status."""
        with self._lock:
            self._roll()
            if self.capped:
                if self._used.get(name, 0) >= self.per_code:
                    raise LimitReached(
                        f"You've used all {self.per_code} questions for today. "
                        "The limit resets at midnight US Eastern.")
                if sum(self._used.values()) >= self.total:
                    raise LimitReached("The app's daily question limit is used up. "
                                       "It resets at midnight US Eastern.")
            if self.log_path:  # log first: a failed write must not use up a question
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                with self.log_path.open("a") as f:
                    f.write(json.dumps({"ts": round(self.clock(), 3), "day": self._day,
                                        "name": name, "event": "ask",
                                        "question": question[:300]}) + "\n")
            self._used[name] = self._used.get(name, 0) + 1
        return self.status(name)

    def record(self, name: str, question: str, **fields) -> None:
        """Log how a question ended (an "answer" line; never counted toward the caps).

        Best effort: a failed write must not lose an answer the agent already produced.
        """
        if not self.log_path:
            return
        with self._lock:
            entry = {"ts": round(self.clock(), 3), "day": self._today(), "name": name,
                     "event": "answer", "question": question[:300], **fields}
            try:
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                with self.log_path.open("a") as f:
                    f.write(json.dumps(entry, default=str) + "\n")
            except OSError:
                pass
