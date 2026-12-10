# The Qubes OS Project, https://www.qubes-os.org/
#
# This program is free software; you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation; either version 2 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License along
# with this program; if not, write to the Free Software Foundation, Inc.,
# 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301 USA.

import fcntl
import json
import os
import re
import stat
from unittest import mock

from qubesmanager import clipboard


def _patch_paths(monkeypatch, tmp_path):
    data = tmp_path / "qubes-clipboard.bin"
    monkeypatch.setattr(clipboard, "APPVIEWER_LOCK", str(tmp_path / "lock"))
    monkeypatch.setattr(clipboard, "CLIPBOARD_CONTENTS", str(data))
    monkeypatch.setattr(
        clipboard, "CLIPBOARD_IMAGE", str(data) + ".image", raising=False
    )
    monkeypatch.setattr(clipboard, "CLIPBOARD_SOURCE", str(data) + ".source")
    monkeypatch.setattr(
        clipboard, "CLIPBOARD_METADATA", str(data) + ".metadata", raising=False
    )
    monkeypatch.setattr(
        clipboard, "CLIPBOARD_XEVENT", str(data) + ".xevent", raising=False
    )
    return data


def test_copy_clears_stale_image_and_writes_guid_compatible_metadata(
    monkeypatch, tmp_path
):
    data = _patch_paths(monkeypatch, tmp_path)
    img = tmp_path / "qubes-clipboard.bin.image"
    meta = tmp_path / "qubes-clipboard.bin.metadata"
    xev = tmp_path / "qubes-clipboard.bin.xevent"
    src = tmp_path / "qubes-clipboard.bin.source"
    lock = tmp_path / "lock"

    img.write_bytes(b"\xff\x00\x00\xff" * 4)
    src.write_text("untrusted", encoding="ascii")
    meta.write_text(
        '{\n"vmname":"untrusted",\n"data_type":1\n}\n', encoding="ascii"
    )

    prev_umask = os.umask(0o022)
    try:
        with mock.patch.object(clipboard.QMessageBox, "warning") as warn_mock:
            clipboard.copy_text_to_qubes_clipboard("dom0 text é")
    finally:
        restored = os.umask(prev_umask)
    assert restored == 0o022

    warn_mock.assert_not_called()
    assert data.read_bytes() == "dom0 text é".encode("utf-8")
    assert img.read_bytes() == b""
    assert src.read_text(encoding="ascii") == "dom0"

    for created in (lock, data, xev):
        assert stat.S_IMODE(created.stat().st_mode) == 0o660

    raw_meta = meta.read_text(encoding="ascii")
    lines = raw_meta.splitlines()
    assert lines[0] == "{"
    assert lines[-1] == "}"
    for idx, line in enumerate(lines[1:-1]):
        if idx < len(lines) - 3:
            assert line.endswith(",")
            line = line[:-1]
        assert re.fullmatch(r'"[A-Za-z0-9_-]+":("dom0"|[0-9]+)', line), line

    parsed = json.loads(raw_meta)
    assert parsed["vmname"] == "dom0"
    ts = parsed["xevent_timestamp"]
    assert 0 <= ts <= 0xFFFFFFFF
    assert xev.read_text(encoding="ascii") == f"{ts}\n"
    assert parsed["data_type"] == 0
    assert parsed["cleared"] == 0
    assert parsed["sent_size"] == len("dom0 text é".encode("utf-8"))
    assert parsed["buffer_size"] == clipboard.MAX_CLIPBOARD_BUFFER_SIZE


def test_copy_succeeds_without_existing_image_file(monkeypatch, tmp_path):
    data = _patch_paths(monkeypatch, tmp_path)
    img = tmp_path / "qubes-clipboard.bin.image"
    meta = tmp_path / "qubes-clipboard.bin.metadata"
    src = tmp_path / "qubes-clipboard.bin.source"

    prev_umask = os.umask(0o022)
    try:
        with mock.patch.object(clipboard.QMessageBox, "warning") as warn_mock:
            clipboard.copy_text_to_qubes_clipboard("plain ascii")
    finally:
        os.umask(prev_umask)

    warn_mock.assert_not_called()
    assert data.read_bytes() == b"plain ascii"
    assert not img.exists()
    for created in (data, meta, src):
        assert stat.S_IMODE(created.stat().st_mode) == 0o660


def test_copy_rejects_empty_text(monkeypatch, tmp_path):
    data = _patch_paths(monkeypatch, tmp_path)
    data.write_bytes(b"existing")

    with mock.patch.object(clipboard.QMessageBox, "warning") as warn_mock:
        clipboard.copy_text_to_qubes_clipboard("")

    warn_mock.assert_called_once()
    assert data.read_bytes() == b"existing"


def test_copy_rejects_oversized_utf8_bytes(monkeypatch, tmp_path):
    data = _patch_paths(monkeypatch, tmp_path)
    data.write_bytes(b"existing")

    # 90,000 3-byte UTF-8 characters = 270,000 bytes (> 256,000)
    with mock.patch.object(clipboard.QMessageBox, "warning") as warn_mock:
        clipboard.copy_text_to_qubes_clipboard("\u20ac" * 90000)

    warn_mock.assert_called_once()
    assert data.read_bytes() == b"existing"


def test_copy_error_paths_release_lock_and_umask_before_dialog(
    monkeypatch, tmp_path
):
    data = _patch_paths(monkeypatch, tmp_path)
    lock_path = tmp_path / "lock"
    real_flock = fcntl.flock
    observed = []

    def check_dialog_state(*_args):
        cur_umask = os.umask(0o022)
        os.umask(cur_umask)
        lock_free = None
        if lock_path.exists():
            fd = os.open(str(lock_path), os.O_RDWR)
            try:
                real_flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                real_flock(fd, fcntl.LOCK_UN)
                lock_free = True
            except BlockingIOError:
                lock_free = False
            finally:
                os.close(fd)
        observed.append((cur_umask, lock_free))

    prev_umask = os.umask(0o022)
    try:
        with (
            mock.patch("os.open", side_effect=OSError("perm")),
            mock.patch.object(
                clipboard.QMessageBox, "warning", side_effect=check_dialog_state
            ) as warn_mock,
        ):
            clipboard.copy_text_to_qubes_clipboard("abc")
        warn_mock.assert_called_once()

        with (
            mock.patch("fcntl.flock", side_effect=OSError("lock")),
            mock.patch.object(
                clipboard.QMessageBox, "warning", side_effect=check_dialog_state
            ) as warn_mock,
        ):
            clipboard.copy_text_to_qubes_clipboard("abc")
        warn_mock.assert_called_once()

        data.mkdir()
        with mock.patch.object(
            clipboard.QMessageBox, "warning", side_effect=check_dialog_state
        ) as warn_mock:
            clipboard.copy_text_to_qubes_clipboard("abc")
        warn_mock.assert_called_once()
    finally:
        os.umask(prev_umask)

    assert observed == [(0o022, None), (0o022, True), (0o022, True)]
