
import json

from pathlib import Path

import pytest

from opensort.config import load_config


ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "config" / "default.json"


@pytest.fixture
def raw_config():
    return json.loads(DEFAULT.read_text())


def write_config(tmp_path, data):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(data))
    return path


def test_load_default_configuration():
    config = load_config(DEFAULT)

    assert config.version == 1
    assert config.source.is_absolute()
    assert config.fallback == "Review"


def test_default_is_safe():
    config = load_config(DEFAULT)

    assert config.settings["dry_run"]
    assert not config.settings["overwrite"]
    assert not config.settings["automatic_deletion"]


def test_document_category():
    config = load_config(DEFAULT)

    assert ".pdf" in config.categories["Documents"]


def test_compound_extension():
    config = load_config(DEFAULT)

    assert ".tar.gz" in config.categories["Archives"]


def test_hidden_files_ignored():
    config = load_config(DEFAULT)

    assert config.settings["ignore_hidden"]


def test_invalid_version(tmp_path, raw_config):
    raw_config["version"] = 99

    with pytest.raises(ValueError):
        load_config(write_config(tmp_path, raw_config))


def test_duplicate_extension(tmp_path, raw_config):
    raw_config["categories"]["Images"].append(".pdf")

    with pytest.raises(ValueError):
        load_config(write_config(tmp_path, raw_config))


@pytest.mark.parametrize(
    "category",
    ["..", ".", "../outside", "/absolute", ""],
)
def test_invalid_category(
    tmp_path, raw_config, category
):
    raw_config["categories"][category] = [".custom"]

    with pytest.raises(ValueError):
        load_config(write_config(tmp_path, raw_config))


def test_invalid_extension(tmp_path, raw_config):
    raw_config["categories"]["Documents"].append("pdf")

    with pytest.raises(ValueError):
        load_config(write_config(tmp_path, raw_config))


@pytest.mark.parametrize("age", [-1, True, "120"])
def test_invalid_file_age(tmp_path, raw_config, age):
    raw_config["settings"][
        "minimum_file_age_seconds"
    ] = age

    with pytest.raises(ValueError):
        load_config(write_config(tmp_path, raw_config))


@pytest.mark.parametrize(
    "setting",
    ["overwrite", "automatic_deletion"],
)
def test_unsafe_settings(tmp_path, raw_config, setting):
    raw_config["settings"][setting] = True

    with pytest.raises(ValueError):
        load_config(write_config(tmp_path, raw_config))


def test_extension_normalization(tmp_path, raw_config):
    raw_config["categories"]["Documents"] = [".PDF"]

    config = load_config(
        write_config(tmp_path, raw_config)
    )

    assert config.categories["Documents"] == (".pdf",)
