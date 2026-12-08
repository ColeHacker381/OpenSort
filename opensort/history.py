
import json

from dataclasses import dataclass
from pathlib import Path

from opensort.journal import default_state_directory


@dataclass(frozen=True)
class SortSession:

    path: Path
    timestamp: str
    source: Path
    action: str
    events: tuple[dict, ...]

    @property
    def completed(self) -> tuple[dict, ...]:

        return tuple(
            event
            for event in self.events
            if event["event"] == "completed"
        )

    @property
    def failed(self) -> int:

        return sum(
            event["event"] == "failed"
            for event in self.events
        )

    @property
    def moved(self) -> int:
        return len(self.completed)

    @property
    def bytes_moved(self) -> int:

        return sum(
            event.get("size", 0)
            for event in self.completed
        )

    @property
    def interrupted(self) -> bool:

        pending = {
            event["operation_id"]
            for event in self.events
            if event["event"] == "pending"
        }

        resolved = {
            event["operation_id"]
            for event in self.events
            if event["event"] in {
                "completed",
                "failed",
            }
        }

        finished = any(
            event["event"] == "session_completed"
            for event in self.events
        )

        return not finished or bool(
            pending - resolved
        )


def read_session(path: Path) -> SortSession:
    """Load a persistent sorting journal."""

    events = tuple(
        json.loads(line)
        for line in path.read_text(
            encoding="utf-8"
        ).splitlines()
        if line.strip()
    )

    if not events:
        raise ValueError(f"Empty journal: {path}")

    start = events[0]

    if start["event"] != "session_started":
        raise ValueError(f"Invalid journal: {path}")

    return SortSession(
        path=path,
        timestamp=start["timestamp"],
        source=Path(start["source"]),
        action=start.get("action", "sort"),
        events=events,
    )


def load_sessions(
    state_directory: Path | None = None,
) -> list[SortSession]:

    if state_directory is None:
        state_directory = default_state_directory()

    directory = state_directory / "journals"

    if not directory.exists():
        return []

    sessions = [
        read_session(path)
        for path in directory.glob("sort_*.jsonl")
        if path.is_file()
        and not path.is_symlink()
    ]

    return sorted(
        sessions,
        key=lambda session: session.timestamp,
    )


def latest_sort_session(
    sessions: list[SortSession],
) -> SortSession:

    for session in reversed(sessions):

        if session.action != "sort":
            continue

        if session.moved or session.interrupted:
            return session

    raise ValueError(
        "No sorting session available to undo"
    )
