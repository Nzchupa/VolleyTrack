"""Tests for LocalStorage.

DE: Tests für LocalStorage.
"""

from __future__ import annotations

import pytest

from volleytrack.core.storage import LocalStorage


@pytest.fixture
def storage(tmp_path):
    return LocalStorage(tmp_path / "data")


def test_save_writes_bytes_and_returns_path(storage) -> None:
    path = storage.save("users/u1/videos/v1/thumb.jpg", b"\xff\xd8\xff")
    assert path == storage.path_for("users/u1/videos/v1/thumb.jpg")
    assert path.read_bytes() == b"\xff\xd8\xff"


def test_save_creates_parent_directories(storage) -> None:
    storage.save("a/b/c.txt", b"x")
    assert storage.path_for("a/b/c.txt").parent.is_dir()


def test_open_roundtrips(storage) -> None:
    storage.save("file.bin", b"hello")
    with storage.open("file.bin") as f:
        assert f.read() == b"hello"


def test_exists_and_delete_tree(storage) -> None:
    storage.save("dir/inner.txt", b"x")
    assert storage.exists("dir")
    storage.delete_tree("dir")
    assert not storage.exists("dir")


def test_delete_tree_removes_single_file(storage) -> None:
    storage.save("single.txt", b"x")
    storage.delete_tree("single.txt")
    assert not storage.exists("single.txt")


def test_delete_missing_key_is_noop(storage) -> None:
    storage.delete_tree("nope")


def test_key_outside_root_is_rejected(storage) -> None:
    with pytest.raises(ValueError, match="escapes root"):
        storage.path_for("../secret.txt")
