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

import asyncio
from unittest import mock

import pytest
import qasync
from PyQt6.QtWidgets import QMessageBox

# qui is in another package, not installed for the tests
with mock.patch.dict("sys.modules", {"qui": mock.Mock(), "qui.utils": mock.Mock()}):
    from .. import qvm_template_gui


@pytest.fixture
def loop(qapp):
    # closing the dialog must not end the test
    qapp.setQuitOnLastWindowClosed(False)
    event_loop = qasync.QEventLoop(qapp)
    asyncio.set_event_loop(event_loop)
    with event_loop:
        yield event_loop
    asyncio.set_event_loop(None)
    qapp.setQuitOnLastWindowClosed(True)


async def wait_for(condition):
    for _ in range(100):
        if condition():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("timed out")


def dialog_for(script, *args):
    dialog = qvm_template_gui.TemplateInstallProgressDialog(
        ["sh", "-c", script, *args]
    )
    dialog.show()
    dialog.install()
    return dialog


def messages(dialog):
    return [
        box.text()
        for box in dialog.findChildren(QMessageBox)
        if box.isVisible()
    ]


def test_close_keeps_download(loop):
    async def check():
        dialog = dialog_for("echo Downloading; sleep 1; echo done")
        await wait_for(lambda: "Downloading" in dialog.textEdit.toPlainText())
        dialog.close()
        assert dialog.isVisible()
        assert len(messages(dialog)) == 1
        assert "Abort" in messages(dialog)[0]
        # the progress is still shown
        await wait_for(lambda: "done" in dialog.textEdit.toPlainText())
        await wait_for(dialog.task.done)
        assert dialog.process.returncode == 0
        dialog.close()
        assert not dialog.isVisible()

    loop.run_until_complete(check())


def test_abort_stops_download(loop):
    async def check():
        dialog = dialog_for("echo Downloading; sleep 60; echo done")
        await wait_for(lambda: "Downloading" in dialog.textEdit.toPlainText())
        dialog.abort_button.click()
        assert dialog.isVisible()
        await wait_for(lambda: not dialog.isVisible())
        assert dialog.process.returncode not in (None, 0)
        assert "done" not in dialog.textEdit.toPlainText()

    loop.run_until_complete(check())


def test_abort_before_start(loop):
    async def check():
        dialog = dialog_for("sleep 60")
        assert dialog.process is None
        dialog.abort_button.click()
        assert dialog.isVisible()
        await wait_for(lambda: not dialog.isVisible())
        assert dialog.process.returncode not in (None, 0)

    loop.run_until_complete(check())


def test_no_abort_during_install(loop):
    async def check():
        dialog = dialog_for("echo \"Installing template 'x'...\"; sleep 1")
        await wait_for(lambda: not dialog.abort_button.isEnabled())
        dialog.close()
        assert dialog.isVisible()
        assert len(messages(dialog)) == 1
        assert "Abort" not in messages(dialog)[0]
        await wait_for(dialog.task.done)
        assert dialog.process.returncode == 0
        dialog.close()
        assert not dialog.isVisible()

    loop.run_until_complete(check())


def test_character_split_between_reads(loop):
    async def check():
        # the dialog reads 100 bytes at a time
        dialog = dialog_for("printf '%099d\\342\\226\\210' 0")
        await wait_for(dialog.task.done)
        assert dialog.textEdit.toPlainText().endswith("0\u2588")
        assert dialog.process.returncode == 0
        dialog.close()

    loop.run_until_complete(check())


def test_no_abort_for_remove(loop):
    async def check():
        dialog = dialog_for("true", "remove")
        assert not dialog.abort_button.isEnabled()
        await wait_for(dialog.task.done)
        dialog.close()

    loop.run_until_complete(check())
