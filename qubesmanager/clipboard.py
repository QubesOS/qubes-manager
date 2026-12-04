# The Qubes OS Project, https://www.qubes-os.org/
#
# Copyright (C) 2016  Jean-Philippe Ouellet <jpo@vt.edu>
# Copyright (C) 2012  Agnieszka Kostrzewa <agnieszka.kostrzewa@gmail.com>
# Copyright (C) 2012  Marek Marczykowski <marmarek@mimuw.edu.pl>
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

import ctypes
import fcntl
from math import log
import os
import time

# pylint: disable=import-error
from PyQt6.QtWidgets import QApplication, QMessageBox
from PyQt6.QtCore import QCoreApplication

APPVIEWER_LOCK = "/var/run/qubes/appviewer.lock"
CLIPBOARD_CONTENTS = "/var/run/qubes/qubes-clipboard.bin"
CLIPBOARD_IMAGE = CLIPBOARD_CONTENTS + ".image"
CLIPBOARD_SOURCE = CLIPBOARD_CONTENTS + ".source"
CLIPBOARD_METADATA = CLIPBOARD_CONTENTS + ".metadata"
CLIPBOARD_XEVENT = CLIPBOARD_CONTENTS + ".xevent"

MAX_CLIPBOARD_BUFFER_SIZE = 256000
PROTOCOL_VERSION = 0x00010009


class _XPropertyEvent(ctypes.Structure):  # pylint: disable=too-few-public-methods
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("atom", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("state", ctypes.c_int),
        ("_pad", ctypes.c_char * 192),
    ]


def _monotonic_ms_u32():
    """Fallback matching Xorg GetTimeInMillis() (uint32 CLOCK_MONOTONIC ms)."""
    return int(time.monotonic() * 1000) & 0xFFFFFFFF


def _load_libx11():
    x11 = ctypes.cdll.LoadLibrary("libX11.so.6")
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    x11.XDefaultRootWindow.restype = ctypes.c_ulong
    x11.XCreateSimpleWindow.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
        ctypes.c_uint,
        ctypes.c_uint,
        ctypes.c_ulong,
        ctypes.c_ulong,
    ]
    x11.XCreateSimpleWindow.restype = ctypes.c_ulong
    x11.XDestroyWindow.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    x11.XSelectInput.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_long]
    x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    x11.XInternAtom.restype = ctypes.c_ulong
    x11.XChangeProperty.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.c_ulong,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
    ]
    x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
    x11.XCheckTypedWindowEvent.argtypes = [
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_int,
        ctypes.c_void_p,
    ]
    x11.XCheckTypedWindowEvent.restype = ctypes.c_int
    return x11


def _get_x11_server_time():
    """Return current 32-bit X11 server timestamp.

    Qt6 removed QX11Info and PyQt6 does not bind QNativeInterface::QX11Application,
    so query the X11 server via a zero-length PropertyNotify on libX11; fall back
    to uint32 CLOCK_MONOTONIC ms (matching Xorg GetTimeInMillis) if X11 is
    unavailable, avoiding timestamp 0 paste drops when Xorg uptime >= 2^31 ms.
    """
    if not os.environ.get("DISPLAY"):
        return _monotonic_ms_u32()
    try:
        x11 = _load_libx11()
        dpy = x11.XOpenDisplay(None)
        if not dpy:
            return _monotonic_ms_u32()
        try:
            root = x11.XDefaultRootWindow(dpy)
            win = x11.XCreateSimpleWindow(dpy, root, 0, 0, 1, 1, 0, 0, 0)
            try:
                x11.XSelectInput(dpy, win, 1 << 22)  # PropertyChangeMask
                atom = x11.XInternAtom(dpy, b"_QUBES_TIME_PROP", 0)
                x11.XChangeProperty(dpy, win, atom, atom, 8, 2, b"", 0)
                x11.XSync(dpy, 0)
                event = _XPropertyEvent()
                if x11.XCheckTypedWindowEvent(dpy, win, 28, ctypes.byref(event)):
                    return int(event.time) & 0xFFFFFFFF
            finally:
                x11.XDestroyWindow(dpy, win)
        finally:
            x11.XCloseDisplay(dpy)
    except Exception:  # pylint: disable=broad-except
        return _monotonic_ms_u32()
    return _monotonic_ms_u32()


def _write_metadata(sent_size, xevent_time):
    fields = {
        "xevent_timestamp": int(xevent_time) & 0xFFFFFFFF,
        "successful": 1,
        "copy_action": 1,
        "paste_action": 0,
        "malformed_request": 0,
        "oversized_request": 0,
        "cleared": 0,
        "qrexec_clipboard": 0,
        "sent_size": int(sent_size),
        "buffer_size": MAX_CLIPBOARD_BUFFER_SIZE,
        "data_type": 0,
        "image_width": 0,
        "image_height": 0,
        "protocol_version_xside": PROTOCOL_VERSION,
        "protocol_version_vmside": PROTOCOL_VERSION,
    }
    lines = ['"vmname":"dom0"']
    lines += [f'"{key}":{int(value)}' for key, value in fields.items()]
    with open(CLIPBOARD_METADATA, "w", encoding="ascii") as meta:
        meta.write("{\n" + ",\n".join(lines) + "\n}\n")


def do_dom0_copy():
    copy_text_to_qubes_clipboard(QApplication.clipboard().text())


def copy_text_to_qubes_clipboard(text):
    if not text:
        QMessageBox.warning(
            None,
            QCoreApplication.translate("Clipboard", "Warning!"),
            QCoreApplication.translate("Clipboard", "Dom0 clipboard is empty!"),
        )
        return

    text_enc = text.encode("utf-8")
    sent_size = len(text_enc)
    if sent_size > MAX_CLIPBOARD_BUFFER_SIZE:
        QMessageBox.warning(
            None,
            QCoreApplication.translate("Clipboard", "Warning!"),
            QCoreApplication.translate(
                "Clipboard",
                "Selected text is too big for Qubes clipboard (maximum 256 KB)!",
            ),
        )
        return

    old_umask = os.umask(0o007)
    try:
        # inter-appviewer lock
        try:
            file = os.open(APPVIEWER_LOCK, os.O_RDWR | os.O_CREAT, 0o0660)
        except Exception:  # pylint: disable=broad-except
            QMessageBox.warning(
                None,
                QCoreApplication.translate("Clipboard", "Warning!"),
                QCoreApplication.translate(
                    "Clipboard", "Error while accessing Qubes clipboard!"
                ),
            )
            return

        try:
            try:
                fcntl.flock(file, fcntl.LOCK_EX)
            except Exception:  # pylint: disable=broad-except
                QMessageBox.warning(
                    None,
                    QCoreApplication.translate("Clipboard", "Warning!"),
                    QCoreApplication.translate(
                        "Clipboard", "Error while locking Qubes clipboard!"
                    ),
                )
                return
            try:
                xevent_time = _get_x11_server_time()
                with open(CLIPBOARD_CONTENTS, "wb") as contents:
                    contents.write(text_enc)
                try:
                    os.truncate(CLIPBOARD_IMAGE, 0)
                except FileNotFoundError:
                    pass
                with open(CLIPBOARD_XEVENT, "w", encoding="ascii") as timestamp:
                    timestamp.write(f"{xevent_time}\n")
                _write_metadata(sent_size, xevent_time)
                with open(CLIPBOARD_SOURCE, "w", encoding="ascii") as source:
                    source.write("dom0")
            except Exception:  # pylint: disable=broad-except
                QMessageBox.warning(
                    None,
                    QCoreApplication.translate("Clipboard", "Warning!"),
                    QCoreApplication.translate(
                        "Clipboard", "Error while writing to Qubes clipboard!"
                    ),
                )
            finally:
                fcntl.flock(file, fcntl.LOCK_UN)
        finally:
            os.close(file)
    finally:
        os.umask(old_umask)


# pylint: disable=invalid-name
def get_qubes_clipboard_formatted_size():
    units = ["B", "KiB", "MiB", "GiB"]

    try:
        file_size = os.path.getsize(CLIPBOARD_CONTENTS)
    except Exception:  # pylint: disable=broad-except
        QMessageBox.warning(
            None,
            QCoreApplication.translate("Clipboard", "Warning!"),
            QCoreApplication.translate(
                "Clipboard", "Error while accessing Qubes clipboard!"
            ),
        )
    else:
        formatted_bytes = QCoreApplication.translate(
            "Clipboard", "%n byte(s)", "", file_size
        )
        if file_size > 0:
            magnitude = min(int(log(file_size) / log(2) * 0.1), len(units) - 1)
            if magnitude > 0:
                return "%s (%.1f %s)" % (
                    formatted_bytes,
                    file_size / (2.0 ** (10 * magnitude)),
                    units[magnitude],
                )
        return "%s" % formatted_bytes

    return QCoreApplication.translate("Clipboard", "? bytes")
