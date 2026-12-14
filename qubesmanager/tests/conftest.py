# The Qubes OS Project, https://www.qubes-os.org/
#
# Copyright (C) 2024 Marta Marczykowska-Górecka
#                                       <marmarta@invisiblethingslab.com>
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

import pytest
from PyQt6 import QtWidgets
from qubesadmin.tests.mock_app import MockQubesComplete


@pytest.fixture
def test_qubes_app():
    test_qapp = MockQubesComplete()
    test_qapp._qubes['sys-usb'].features[
        'supported-feature.keyboard-layout'] = '1'
    test_qapp._qubes['test-standalone'].features['prohibit-start'] = \
        'Control qube which should be start prohibited from Manager launch'
    test_qapp.update_vm_calls()

    return test_qapp


@pytest.fixture(params=[
    'tar: <b>read</b> error &amp; exit\n  second line',
    "tar: can't read 'R&D' -> exit 2",
], ids=['markup', 'no-markup'])
def untrusted_text(request):
    """Text from another qube, which dialogs have to show as it is"""
    return request.param


@pytest.fixture
def shown_text(qapp):
    """Return what a widget that guesses the text format shows for a text"""
    def shown(text):
        # QTextEdit.setText() guesses the format like a message box does
        widget = QtWidgets.QTextEdit()
        widget.setText(text)
        return widget.toPlainText()
    return shown
