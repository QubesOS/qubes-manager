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
#
import json
import re
from unittest import mock

import pytest

from qubesmanager import clipboard


@pytest.fixture
def clipboard_dir(tmp_path):
    with mock.patch.multiple(
            clipboard,
            APPVIEWER_LOCK=str(tmp_path / "appviewer.lock"),
            CLIPBOARD_CONTENTS=str(tmp_path / "qubes-clipboard.bin"),
            CLIPBOARD_IMAGE=str(tmp_path / "qubes-clipboard.bin.image"),
            CLIPBOARD_METADATA=str(tmp_path / "qubes-clipboard.bin.metadata"),
            CLIPBOARD_SOURCE=str(tmp_path / "qubes-clipboard.bin.source")):
        yield tmp_path


@mock.patch('PyQt6.QtWidgets.QMessageBox.warning')
def test_00_copy_after_image(mock_warning, clipboard_dir):
    # what qubes-guid leaves after a qube copied an image
    (clipboard_dir / "qubes-clipboard.bin.image").write_bytes(b"\xff" * 16)
    (clipboard_dir / "qubes-clipboard.bin.metadata").write_text(
        '{\n"vmname":"work",\n"data_type":1\n}\n')

    with mock.patch('time.monotonic', return_value=4294967.5):
        clipboard.copy_text_to_qubes_clipboard("log line \u00e9")

    mock_warning.assert_not_called()
    assert (clipboard_dir / "qubes-clipboard.bin").read_bytes() == \
        "log line \u00e9".encode()
    assert (clipboard_dir / "qubes-clipboard.bin.source").read_text() == "dom0"
    assert (clipboard_dir / "qubes-clipboard.bin.image").read_bytes() == b""

    text = (clipboard_dir / "qubes-clipboard.bin.metadata").read_text()
    # qubes-guid reads braces on their own lines, one "key":value per line
    lines = text.splitlines()
    assert lines[0] == "{" and text.endswith("\n}\n")
    for line in lines[1:-1]:
        assert re.fullmatch(r'"[a-z_]+":("dom0"|[0-9]+),?', line)
    metadata = json.loads(text)
    assert metadata["vmname"] == "dom0"
    assert metadata["data_type"] == 0
    assert metadata["cleared"] == 0
    assert metadata["sent_size"] == 11
    # milliseconds, wrapped to 32 bits like the X server time
    assert metadata["xevent_timestamp"] == 204


@pytest.mark.parametrize("text, copied", [
    ("a" * 256000, True),
    ("a" * 256001, False),
    ("\u00e9" * 128001, False),
], ids=["256000-bytes", "256001-bytes", "256002-bytes-utf8"])
@mock.patch('PyQt6.QtWidgets.QMessageBox.warning')
def test_01_size_limit(mock_warning, clipboard_dir, text, copied):
    contents = clipboard_dir / "qubes-clipboard.bin"
    contents.write_bytes(b"earlier copy")

    clipboard.copy_text_to_qubes_clipboard(text)

    assert contents.read_bytes() == (
        text.encode() if copied else b"earlier copy")
    assert mock_warning.called != copied


def test_02_copy_empty(clipboard_dir):
    clipboard.copy_text_to_qubes_clipboard("")

    metadata = json.loads(
        (clipboard_dir / "qubes-clipboard.bin.metadata").read_text())
    # recorded as qubes-guid records an empty copy from a qube
    assert metadata["cleared"] == 1
    assert metadata["sent_size"] == 0
