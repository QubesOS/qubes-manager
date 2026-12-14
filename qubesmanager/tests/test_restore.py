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
import logging
import queue
from unittest import mock

import pytest
from PyQt6 import QtGui
from qubesadmin import exc
from qubesmanager import restore


@pytest.fixture
def restore_dlg(qapp, test_qubes_app):
    logger = logging.getLogger('qubesadmin.backup')
    handlers, level = logger.handlers[:], logger.level
    with mock.patch('sys.argv', ['qubes-backup-restore']):
        dlg = restore.RestoreVMsWindow(qapp, test_qubes_app)
    # the wizard has no current page until it is shown
    dlg.show()
    yield dlg
    dlg.close()
    # the window adds a handler to this logger and sets its level
    logger.handlers[:] = handlers
    logger.setLevel(level)


@mock.patch('PyQt6.QtWidgets.QMessageBox.warning')
def test_00_unreadable_backup_shown_as_plain_text(
        mock_warning, restore_dlg, untrusted_text, shown_text):
    with mock.patch('qubesadmin.backup.restore.BackupRestore',
                    side_effect=exc.QubesException(untrusted_text)):
        restore_dlg.next()

    assert shown_text(mock_warning.call_args[0][2]) == untrusted_text


@mock.patch('PyQt6.QtWidgets.QMessageBox.warning')
def test_01_restore_error_shown_as_plain_text(
        mock_warning, restore_dlg, untrusted_text, shown_text):
    backup_restore = mock.Mock()
    backup_restore.restore_do.side_effect = exc.QubesException(untrusted_text)
    restore_dlg.thread = restore.RestoreThread(backup_restore, {})
    restore_dlg.thread.run()

    restore_dlg.thread_finished()

    expected = 'Finished with errors!\n' + untrusted_text + '\n'
    assert shown_text(mock_warning.call_args[0][2]).startswith(expected)
    assert restore_dlg.commit_text_edit.toPlainText().startswith(expected)


def test_02_log_shown_as_plain_text(restore_dlg, untrusted_text):
    # a record put on the window's multiprocessing queue can't be read at once
    restore_dlg.feedback_queue = queue.Queue()
    for level in (logging.INFO, logging.ERROR):
        restore_dlg.feedback_queue.put(logging.makeLogRecord(
            {'levelno': level, 'msg': untrusted_text}))

    restore_dlg.update_log()

    log = restore_dlg.commit_text_edit
    assert log.toPlainText() == untrusted_text + '\n' + untrusted_text
    # only the error is red
    first, last = QtGui.QTextCursor(log.document()), log.textCursor()
    last.movePosition(QtGui.QTextCursor.MoveOperation.End)
    assert first.charFormat().foreground().color().name() != '#ff0000'
    assert last.charFormat().foreground().color().name() == '#ff0000'
