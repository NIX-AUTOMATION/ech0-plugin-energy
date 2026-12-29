"""In-memory fakes of energy's ports (backend/ports), held honest by tests/test_ports_contract.py, which runs the same
cases against them and the real adapters."""

from __future__ import annotations

from pathlib import Path

from backend.domain import keep_awake as rules


class FakeSleep:
    """ports.Sleep in memory: the wish per path, who holds it, whether the child holds it, the helper's word."""

    AJUSTES = "x-settings:energy"
    GRACE = 0.0

    def __init__(self, who: str | None = "app", holds: bool = True) -> None:
        self.who, self.holds = who, holds
        self.wishes: dict[str, bool] = {}
        self._helper: tuple[str | None, float] = (None, 0.0)

    def holder(self, edition: str | None = None) -> str | None:
        return self.who

    def held(self, wait: float = 0.0) -> bool:
        return self.holds

    def read_setting(self, path: Path) -> bool:
        return self.wishes.get(str(path), False) is True

    def save_setting(self, path: Path, awake: bool, edition: str | None = None) -> None:
        self.wishes[str(path)] = bool(awake)

    def reportar(self, state: str, now: float | None = None) -> None:
        self._helper = (rules.reported(state), 0.0 if now is None else now)

    def ayudante(self, now: float | None = None) -> str | None:
        return rules.helper_now(self._helper[0], self._helper[1], self._helper[1] if now is None else now)


class FakeJournal:
    def __init__(self) -> None:
        self.said: list[str] = []

    def append(self, kind: str, detail: str, project: str | None = None) -> None:
        self.said.append(detail)
