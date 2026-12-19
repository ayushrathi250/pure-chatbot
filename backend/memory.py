"""Bounded in-memory session history, rate limiter, and jailbreak strike tracker."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from dataclasses import dataclass, field


@dataclass
class SessionState:
    history: deque[tuple[str, str]] = field(default_factory=lambda: deque(maxlen=6))
    strikes: int = 0
    blocked_until: float = 0.0
    last_seen: float = field(default_factory=time.time)


class SessionManager:
    def __init__(self, max_turns: int = 6, max_rpm: int = 25, max_strikes: int = 3) -> None:
        self.max_turns = max_turns
        self.max_rpm = max_rpm
        self.max_strikes = max_strikes
        self._sessions: dict[str, SessionState] = {}
        self._rate_hits: dict[str, deque[float]] = defaultdict(deque)

    def _get(self, session_id: str) -> SessionState:
        now = time.time()
        st = self._sessions.get(session_id)
        if st is None:
            st = SessionState(history=deque(maxlen=self.max_turns), last_seen=now)
            self._sessions[session_id] = st
        st.last_seen = now
        return st

    def check_rate_limit(self, key: str) -> bool:
        """Returns True if allowed, False if rate-limited."""
        now = time.time()
        q = self._rate_hits[key]
        while q and now - q[0] > 60.0:
            q.popleft()
        if len(q) >= self.max_rpm:
            return False
        q.append(now)
        return True

    def is_blocked(self, session_id: str) -> bool:
        st = self._get(session_id)
        if st.blocked_until and time.time() < st.blocked_until:
            return True
        if st.blocked_until and time.time() >= st.blocked_until:
            st.blocked_until = 0.0
            st.strikes = 0
        return False

    def record_strike(self, session_id: str) -> int:
        st = self._get(session_id)
        st.strikes += 1
        if st.strikes >= self.max_strikes:
            st.blocked_until = time.time() + 300.0  # 5-minute cooldown
        return st.strikes

    def add_turn(self, session_id: str, user_msg: str, assistant_msg: str) -> None:
        st = self._get(session_id)
        st.history.append((user_msg, assistant_msg))

    def get_history(self, session_id: str) -> list[tuple[str, str]]:
        return list(self._get(session_id).history)
