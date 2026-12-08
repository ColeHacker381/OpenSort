
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

from opensort.config import (
    SortConfig,
    normalize_extension,
)


@dataclass(frozen=True)
class Classification:
    """Classification result for a single file."""

    category: str
    directory: Path
    reason: str


@dataclass(frozen=True)
class ContextRule:
    """Validated contextual filename rule."""

    pattern: str
    destination: Path
    extensions: tuple[str, ...]


class Classifier:

    def __init__(
        self,
        config: SortConfig,
        home: Path | None = None,
    ):
        self.config = config

        self.home = (
            Path.home() if home is None else home
        )

        self.extension_map = {
            extension: category
            for category, extensions
            in config.categories.items()
            for extension in extensions
        }

        # Match compound extensions before shorter
        # extensions, such as .tar.gz before .gz.
        self.extensions = sorted(
            self.extension_map,
            key=len,
            reverse=True,
        )

        self.contextual_rules = tuple(
            self._parse_rule(rule)
            for rule in config.contextual_rules
        )

    def _parse_rule(self, raw: dict) -> ContextRule:
        """Validate contextual rules before classification."""

        if not isinstance(raw, dict):
            raise ValueError("Invalid contextual rule")

        pattern = raw.get("pattern")

        if (
            not isinstance(pattern, str)
            or not pattern.strip()
            or "/" in pattern
            or "\\" in pattern
            or "\x00" in pattern
        ):
            raise ValueError(
                "Invalid contextual filename pattern"
            )

        destination = raw.get("destination")

        if (
            not isinstance(destination, str)
            or not destination.strip()
            or "\\" in destination
            or "\x00" in destination
        ):
            raise ValueError(
                "Invalid contextual destination"
            )

        relative = Path(destination)

        if (
            relative.is_absolute()
            or ".." in relative.parts
            or relative == Path(".")
            or destination.startswith("~")
        ):
            raise ValueError(
                f"Unsafe destination: {destination}"
            )

        extensions = raw.get("extensions", [])

        if not isinstance(extensions, list):
            raise ValueError(
                "Invalid contextual extension list"
            )

        return ContextRule(
            pattern=pattern.casefold(),
            destination=self.home / relative,
            extensions=tuple(
                normalize_extension(extension)
                for extension in extensions
            ),
        )

    def classify(self, path: Path) -> Classification:
        """Determine the intended destination of a file."""

        name = path.name.casefold()

        # 1. Contextual classification.
        for rule in self.contextual_rules:

            if not fnmatchcase(name, rule.pattern):
                continue

            if (
                rule.extensions
                and not name.endswith(rule.extensions)
            ):
                continue

            return Classification(
                category="Contextual",
                directory=rule.destination,
                reason=f"Pattern: {rule.pattern}",
            )

        # 2. Extension-based classification.
        for extension in self.extensions:

            if name.endswith(extension):

                category = self.extension_map[extension]

                return Classification(
                    category=category,
                    directory=self.config.source / category,
                    reason=f"Extension: {extension}",
                )

        # 3. Fallback classification.
        return Classification(
            category=self.config.fallback,
            directory=(
                self.config.source / self.config.fallback
            ),
            reason="No matching rule",
        )
