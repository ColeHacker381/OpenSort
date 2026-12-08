
import zipfile

import pytest

from opensort.archives import verify_zip


@pytest.fixture
def archive_pair(tmp_path):

    archive = tmp_path / "project.zip"
    extracted = tmp_path / "project"

    extracted.mkdir()

    return archive, extracted


def create_zip(path, files):

    with zipfile.ZipFile(
        path,
        "w",
        compression=zipfile.ZIP_DEFLATED,
    ) as archive:

        for name, content in files.items():
            archive.writestr(name, content)


def test_matching_archive(archive_pair):

    archive, extracted = archive_pair

    create_zip(archive, {
        "file.txt": b"content",
    })

    (extracted / "file.txt").write_bytes(b"content")

    report = verify_zip(archive, extracted)

    assert report.verified
    assert report.matched_files == 1
    assert report.matched_bytes == 7


def test_missing_file(archive_pair):

    archive, extracted = archive_pair

    create_zip(archive, {
        "missing.txt": b"content",
    })

    report = verify_zip(archive, extracted)

    assert not report.verified
    assert len(report.issues) == 1


def test_modified_file(archive_pair):

    archive, extracted = archive_pair

    create_zip(archive, {
        "file.txt": b"original",
    })

    (extracted / "file.txt").write_bytes(b"modified")

    assert not verify_zip(
        archive,
        extracted,
    ).verified


def test_file_size_mismatch(archive_pair):

    archive, extracted = archive_pair

    create_zip(archive, {
        "file.txt": b"123",
    })

    (extracted / "file.txt").write_bytes(b"12345")

    assert not verify_zip(
        archive,
        extracted,
    ).verified


def test_nested_directory(archive_pair):

    archive, extracted = archive_pair

    create_zip(archive, {
        "nested/file.txt": b"content",
    })

    folder = extracted / "nested"
    folder.mkdir()

    (folder / "file.txt").write_bytes(b"content")

    assert verify_zip(
        archive,
        extracted,
    ).verified


def test_strip_root(archive_pair):

    archive, extracted = archive_pair

    create_zip(archive, {
        "project/file.txt": b"content",
    })

    (extracted / "file.txt").write_bytes(b"content")

    assert verify_zip(
        archive,
        extracted,
        strip_root="project",
    ).verified


def test_additional_extracted_files(archive_pair):

    archive, extracted = archive_pair

    create_zip(archive, {
        "file.txt": b"content",
    })

    (extracted / "file.txt").write_bytes(b"content")
    (extracted / "new.txt").write_bytes(b"new work")

    assert verify_zip(
        archive,
        extracted,
    ).verified


@pytest.mark.parametrize(
    "filename",
    [
        "../outside.txt",
        "/absolute.txt",
        "nested/../../outside.txt",
        "nested\\file.txt",
    ],
)
def test_unsafe_archive_member(
    archive_pair,
    filename,
):

    archive, extracted = archive_pair

    create_zip(archive, {
        filename: b"content",
    })

    assert not verify_zip(
        archive,
        extracted,
    ).verified


def test_symlink_rejected(archive_pair):

    archive, extracted = archive_pair

    create_zip(archive, {
        "file.txt": b"content",
    })

    target = extracted.parent / "outside.txt"
    target.write_bytes(b"content")

    (extracted / "file.txt").symlink_to(target)

    assert not verify_zip(
        archive,
        extracted,
    ).verified


def test_empty_archive(archive_pair):

    archive, extracted = archive_pair

    create_zip(archive, {})

    assert not verify_zip(
        archive,
        extracted,
    ).verified


def test_corrupted_archive(archive_pair):

    archive, extracted = archive_pair

    archive.write_bytes(b"invalid archive")

    with pytest.raises(zipfile.BadZipFile):

        verify_zip(archive, extracted)


def test_verification_is_read_only(archive_pair):

    archive, extracted = archive_pair

    create_zip(archive, {
        "file.txt": b"content",
    })

    target = extracted / "file.txt"
    target.write_bytes(b"content")

    original_archive = archive.read_bytes()

    verify_zip(archive, extracted)

    assert target.read_bytes() == b"content"
    assert archive.read_bytes() == original_archive
