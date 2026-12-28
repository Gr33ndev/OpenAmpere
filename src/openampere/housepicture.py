# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""The picture of the owner's house on the overview (#793). Kept in the database, so a backup has it too. It identifies
the installation: readable only after login, never in a report or in the interface for other apps."""

from __future__ import annotations

import base64

META = "house_picture"
MAX_BYTES = 500_000  # the app makes the picture smaller before it sends it
# what a JPEG needs to be shown: JFIF (APP0), the colour profile (APP2) and Adobe's colour transform (APP14)
KEPT_APPS = {0xE0, 0xE2, 0xEE}
COMMENT = 0xFE
START_OF_SCAN = 0xDA


def without_metadata(jpeg: bytes) -> bytes | None:
    """The JPEG without what the camera stored in it (Exif with the place, comments). The app draws the picture anew,
    but some browsers write Exif of their own, and the server must not rely on the app. None: not a JPEG."""
    if not jpeg.startswith(b"\xff\xd8\xff") or not jpeg.endswith(b"\xff\xd9"):
        return None
    out, at = bytearray(jpeg[:2]), 2
    while at + 4 <= len(jpeg):
        marker, length = jpeg[at + 1], int.from_bytes(jpeg[at + 2:at + 4], "big")
        end = at + 2 + length
        if jpeg[at] != 0xFF or length < 2 or end > len(jpeg):
            break
        if marker == START_OF_SCAN:  # the picture itself, up to the end
            return bytes(out + jpeg[at:])
        if not (marker == COMMENT or 0xE0 <= marker <= 0xEF) or marker in KEPT_APPS:
            out += jpeg[at:end]
        at = end
    return None


def decode(encoded) -> bytes | None:
    try:
        return base64.b64decode(encoded, validate=True)
    except (TypeError, ValueError):  # also binascii.Error
        return None


def store(storage, encoded: str) -> None:
    """Checks and keeps the picture (base64 of a JPEG); ValueError with a text for the owner."""
    jpeg = decode(encoded)
    if jpeg is not None and len(jpeg) > MAX_BYTES:
        raise ValueError("Das Bild ist zu groß. Bitte ein kleineres Foto auswählen.")
    picture = without_metadata(jpeg or b"")
    if picture is None:
        raise ValueError("Das ist kein Bild, das OpenAmpere verwenden kann. Bitte ein anderes Foto auswählen.")
    storage.set_meta(META, base64.b64encode(picture).decode())


def load(storage) -> str | None:
    """The picture as a data URL, None without one. Checked again: a restored backup can hold anything."""
    kept = storage.get_meta(META)
    if not isinstance(kept, str) or without_metadata(decode(kept) or b"") is None:
        return None
    return f"data:image/jpeg;base64,{kept}"
