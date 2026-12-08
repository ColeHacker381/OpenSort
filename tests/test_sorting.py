
import os
import time

from dataclasses import replace
from pathlib import Path

import pytest

from opensort.config import load_config
from opensort.scanner import scan_downloads
from opensort.classifier import Classifier
from opensort.planner import build_plan
from opensort.cli import main


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def config(tmp_path):

    source = tmp_path / "Downloads"
    source.mkdir()

    base = load_config(
        ROOT / "config" / "default.json"
    )

    return replace(
        base,
        source=source,
        settings={
            **base.settings,
            "minimum_file_age_seconds": 0,
        },
    )


def create_file(config, name, content=b"test data"):

    path = config.source / name
    path.write_bytes(content)

    return path


# ==================================================
# Scanner tests
# ==================================================

def test_scan_regular_file(config):

    path = create_file(config, "document.pdf")

    results = scan_downloads(config)

    assert len(results) == 1
    assert results[0].path == path
    assert results[0].eligible


def test_skip_empty_file(config):

    create_file(config, "empty.pdf", b"")

    result = scan_downloads(config)[0]

    assert not result.eligible
    assert result.reason == "Empty file"


def test_skip_hidden_file(config):

    create_file(config, ".hidden.pdf")

    result = scan_downloads(config)[0]

    assert not result.eligible
    assert result.reason == "Hidden file"


def test_skip_directory(config):

    (config.source / "folder").mkdir()

    result = scan_downloads(config)[0]

    assert not result.eligible
    assert result.reason == "Directory"


def test_skip_symlink(config):

    target = create_file(config, "target.pdf")

    link = config.source / "link.pdf"
    link.symlink_to(target)

    results = {
        item.path.name: item
        for item in scan_downloads(config)
    }

    assert results["target.pdf"].eligible

    assert not results["link.pdf"].eligible

    assert (
        results["link.pdf"].reason
        == "Symbolic link"
    )


def test_skip_broken_symlink(config):

    link = config.source / "broken.pdf"

    link.symlink_to(
        config.source / "missing.pdf"
    )

    result = scan_downloads(config)[0]

    assert not result.eligible
    assert result.reason == "Symbolic link"


@pytest.mark.parametrize(
    "extension",
    [
        ".part",
        ".crdownload",
        ".tmp",
        ".partial",
        ".download",
    ],
)
def test_skip_partial_download(config, extension):

    create_file(
        config,
        f"document.pdf{extension}",
    )

    result = scan_downloads(config)[0]

    assert not result.eligible

    assert (
        result.reason == "Incomplete download"
    )


def test_skip_active_download_companion(config):

    create_file(config, "document.pdf")
    create_file(config, "document.pdf.part")

    results = {
        item.path.name: item
        for item in scan_downloads(config)
    }

    assert not results["document.pdf"].eligible

    assert (
        results["document.pdf"].reason
        == "Possible active download"
    )


def test_skip_recent_file(config):

    config = replace(
        config,
        settings={
            **config.settings,
            "minimum_file_age_seconds": 120,
        },
    )

    create_file(config, "recent.pdf")

    result = scan_downloads(config)[0]

    assert not result.eligible
    assert result.reason == "File too recent"


def test_accept_old_file(config):

    config = replace(
        config,
        settings={
            **config.settings,
            "minimum_file_age_seconds": 120,
        },
    )

    path = create_file(config, "old.pdf")

    old_time = time.time() - 300

    os.utime(path, (old_time, old_time))

    # Account for the recent metadata change.
    simulated_now = time.time() + 300

    result = scan_downloads(
        config,
        now=simulated_now,
    )[0]

    assert result.eligible


def test_no_recursive_scanning(config):

    folder = config.source / "Documents"
    folder.mkdir()

    (folder / "nested.pdf").write_bytes(b"test")

    results = scan_downloads(config)

    assert len(results) == 1
    assert not results[0].eligible


# ==================================================
# Classification tests
# ==================================================

@pytest.mark.parametrize(
    "filename, category",
    [
        ("test.pdf", "Documents"),
        ("test.PDF", "Documents"),
        ("test.docx", "Documents"),
        ("image.jpg", "Images"),
        ("video.mp4", "Media"),
        ("package.rpm", "Installers"),
        ("package.AppImage", "Installers"),
        ("archive.zip", "Archives"),
        ("archive.tar.gz", "Archives"),
        ("model.stl", "Models"),
        ("model.3mf", "Models"),
        ("firmware.bin", "Firmware"),
        ("data.csv", "Data"),
        ("source.cpp", "Code"),
        ("font.ttf", "Fonts"),
        ("unknown.xyz", "Review"),
        ("README", "Review"),
    ],
)
def test_extension_classification(
    config,
    filename,
    category,
):

    classifier = Classifier(config)

    result = classifier.classify(
        Path(filename)
    )

    assert result.category == category

    assert (
        result.directory
        == config.source / category
    )


def test_compound_extension(config):

    classifier = Classifier(config)

    result = classifier.classify(
        Path("archive.tar.gz")
    )

    assert result.category == "Archives"
    assert result.reason == "Extension: .tar.gz"


def test_contextual_rule(config, tmp_path):

    config = replace(
        config,
        contextual_rules=(
            {
                "pattern": "ece468*",
                "extensions": [".pdf"],
                "destination": "Education/ECE468",
            },
        ),
    )

    classifier = Classifier(
        config,
        home=tmp_path,
    )

    result = classifier.classify(
        Path("ECE468_HW1.PDF")
    )

    assert result.category == "Contextual"

    assert (
        result.directory
        == tmp_path / "Education/ECE468"
    )


def test_contextual_extension_restriction(
    config,
    tmp_path,
):

    config = replace(
        config,
        contextual_rules=(
            {
                "pattern": "ece468*",
                "extensions": [".pdf"],
                "destination": "Education/ECE468",
            },
        ),
    )

    classifier = Classifier(
        config,
        home=tmp_path,
    )

    result = classifier.classify(
        Path("ECE468.py")
    )

    assert result.category == "Code"


def test_contextual_rule_priority(
    config,
    tmp_path,
):

    config = replace(
        config,
        contextual_rules=(
            {
                "pattern": "specific.pdf",
                "destination": "Specific",
            },
            {
                "pattern": "*.pdf",
                "destination": "General",
            },
        ),
    )

    classifier = Classifier(
        config,
        home=tmp_path,
    )

    result = classifier.classify(
        Path("specific.pdf")
    )

    assert result.directory == tmp_path / "Specific"


@pytest.mark.parametrize(
    "destination",
    [
        "/etc",
        "../outside",
        "Documents/../../outside",
        "",
        ".",
        "~/Documents",
    ],
)
def test_reject_unsafe_destination(
    config,
    destination,
):

    config = replace(
        config,
        contextual_rules=(
            {
                "pattern": "*.pdf",
                "destination": destination,
            },
        ),
    )

    with pytest.raises(ValueError):
        Classifier(config)


# ==================================================
# Planner tests
# ==================================================

def test_build_plan(config):

    path = create_file(config, "document.pdf")

    plan = build_plan(config)

    assert len(plan) == 1

    operation = plan[0]

    assert operation.ready
    assert operation.source == path

    assert (
        operation.destination
        == config.source
        / "Documents"
        / "document.pdf"
    )


def test_plan_does_not_move_files(config):

    path = create_file(config, "document.pdf")

    build_plan(config)

    assert path.exists()

    assert not (
        config.source / "Documents"
    ).exists()


def test_destination_collision(config):

    create_file(config, "document.pdf")

    folder = config.source / "Documents"
    folder.mkdir()

    existing = folder / "document.pdf"
    existing.write_bytes(b"existing file")

    plan = build_plan(config)

    operation = next(
        item
        for item in plan
        if item.source.name == "document.pdf"
    )

    assert operation.status == "BLOCKED"

    assert (
        operation.reason
        == "Destination already exists"
    )

    assert existing.read_bytes() == b"existing file"


def test_destination_symlink(config, tmp_path):

    create_file(config, "document.pdf")

    outside = tmp_path / "outside"
    outside.mkdir()

    (config.source / "Documents").symlink_to(
        outside,
        target_is_directory=True,
    )

    operation = next(
        item
        for item in build_plan(config)
        if item.source.name == "document.pdf"
    )

    assert operation.status == "BLOCKED"


def test_destination_parent_is_file(config):

    create_file(config, "document.pdf")
    create_file(config, "Documents")

    operation = next(
        item
        for item in build_plan(config)
        if item.source.name == "document.pdf"
    )

    assert operation.status == "BLOCKED"


def test_plan_includes_skipped_files(config):

    create_file(config, "empty.pdf", b"")

    operation = build_plan(config)[0]

    assert operation.status == "SKIP"
    assert operation.destination is None


# ==================================================
# CLI tests
# ==================================================

def test_cli_sort(config, tmp_path, capsys):

    import json

    path = create_file(config, "document.pdf")

    raw = json.loads(
        (ROOT / "config" / "default.json")
        .read_text()
    )

    raw["source"] = str(config.source)

    raw["settings"][
        "minimum_file_age_seconds"
    ] = 0

    config_file = tmp_path / "cli_config.json"

    config_file.write_text(json.dumps(raw))

    result = main([
        "sort",
        "--config",
        str(config_file),
    ])

    output = capsys.readouterr().out

    assert result == 0
    assert "DRY RUN" in output
    assert "document.pdf" in output
    assert "No files were modified" in output
    assert path.exists()


def test_cli_missing_config(tmp_path):

    result = main([
        "sort",
        "--config",
        str(tmp_path / "missing.json"),
    ])

    assert result == 1



# ==================================================
# Filesystem fingerprint regression tests
# ==================================================

def test_scanner_provides_identity(config):

    from opensort.scanner import file_identity

    path = create_file(config, "document.pdf")

    entry = scan_downloads(config)[0]

    assert entry.eligible
    assert entry.identity is not None
    assert entry.identity == file_identity(path.lstat())


def test_planner_preserves_identity(config):

    create_file(config, "document.pdf")

    entry = scan_downloads(config)[0]
    operation = build_plan(config)[0]

    assert operation.ready
    assert operation.identity is not None
    assert operation.identity == entry.identity


def test_identity_stable_between_scans(config):

    create_file(config, "document.pdf")

    first = scan_downloads(config)[0]
    second = scan_downloads(config)[0]

    assert first.identity is not None
    assert first.identity == second.identity


def test_identity_changes_after_write(config):

    path = create_file(config, "document.pdf")

    original = scan_downloads(config)[0]

    path.write_bytes(b"modified file contents")

    modified = scan_downloads(config)[0]

    assert original.identity != modified.identity


def test_ready_operation_has_valid_identity(config):

    create_file(config, "document.pdf")
    create_file(config, "archive.zip")
    create_file(config, "image.png")

    for operation in build_plan(config):

        assert operation.ready
        assert operation.identity is not None
        assert len(operation.identity) == 6


def test_missing_identity_blocks_operation(
    config,
    monkeypatch,
):

    from opensort.scanner import ScanEntry

    path = create_file(config, "document.pdf")

    monkeypatch.setattr(
        "opensort.planner.scan_downloads",
        lambda *args, **kwargs: [
            ScanEntry(
                path=path,
                size=path.stat().st_size,
                identity=None,
            )
        ],
    )

    operation = build_plan(config)[0]

    assert not operation.ready
    assert operation.status == "BLOCKED"
    assert operation.reason == "Missing source fingerprint"
