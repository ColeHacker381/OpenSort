
import json
import os
import uuid

from datetime import datetime, timezone
from pathlib import Path

from opensort.paths import state_directory


def default_state_directory() -> Path:
    return state_directory()


class Journal:

    def __init__(self, state_directory: Path):

        directory = state_directory / "journals"

        directory.mkdir(
            parents=True,
            exist_ok=True,
            mode=0o700,
        )

        timestamp = datetime.now().strftime(
            "%Y%m%d_%H%M%S"
        )

        session = uuid.uuid4().hex[:12]

        self.path = (
            directory
            / f"sort_{timestamp}_{session}.jsonl"
        )

        fd = os.open(
            self.path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
        )

        os.close(fd)

        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)

        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def record(self, event: str, **data) -> None:
        """Persist a journal event before continuing."""

        record = {
            "timestamp": datetime.now(
                timezone.utc
            ).isoformat(),
            "event": event,
            **data,
        }

        with self.path.open(
            "a",
            encoding="utf-8",
        ) as file:

            file.write(
                json.dumps(record, ensure_ascii=True)
                + "\n"
            )

            file.flush()
            os.fsync(file.fileno())
