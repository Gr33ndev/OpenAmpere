# SPDX-FileCopyrightText: Copyright the OpenAmpere contributors
# SPDX-License-Identifier: MIT
"""The picture of the owner's house on the overview (#793)."""

import base64

import pytest
from fastapi.testclient import TestClient

from openampere import housepicture
from openampere.api import create_app
from openampere.runtime import Runtime
from openampere.storage import Storage


def segment(marker: int, data: bytes) -> bytes:
    return bytes([0xFF, marker]) + (len(data) + 2).to_bytes(2, "big") + data


JFIF, SCAN = segment(0xE0, b"JFIF\x00"), segment(0xDA, b"\x01") + b"pixels" + b"\xff\xd9"
CLEAN = b"\xff\xd8" + JFIF + segment(0xDB, b"table") + SCAN
CAMERA = b"\xff\xd8" + JFIF + segment(0xE1, b"Exif GPS") + segment(0xFE, b"comment") + segment(0xDB, b"table") + SCAN


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def test_what_the_camera_stored_is_removed():
    assert housepicture.without_metadata(CAMERA) == CLEAN
    assert housepicture.without_metadata(CLEAN) == CLEAN


def test_nor_does_anything_between_the_scans_or_after_the_end_stay():
    """A progressive JPEG has several scans; 0xFF within the pixels is followed by 0 or a restart marker."""
    first, second = (segment(0xDA, b"\x01") + pixels for pixels in (b"a\xff\x00b\xff\xd0c", b"d"))
    exif = segment(0xE1, b"Exif GPS")
    start, table, end = b"\xff\xd8" + JFIF, segment(0xC4, b"table"), b"\xff\xd9"
    assert (housepicture.without_metadata(start + first + exif + segment(0xFE, b"note") + table + second + end + b"more")
            == start + first + table + second + end)


@pytest.mark.parametrize("data", [b"", b"\x89PNG\r\n", b"<svg onload=x>", CLEAN[:-2], b"\xff\xd8\xff\xd9",
                                  b"\xff\xd8\xff\xe1\xff\xffshort\xff\xd9"])
def test_only_a_jpeg_is_taken(data):
    assert housepicture.without_metadata(data) is None


def test_kept_shown_and_removed(tmp_path):
    storage = Storage(tmp_path / "t.db")
    client = TestClient(create_app(Runtime({}, storage)), headers={"X-OpenAmpere": "1"})
    assert client.get("/api/house-picture").status_code == 401  # only after login: it identifies the house
    assert client.put("/api/house-picture", json={"picture": b64(CLEAN)}).status_code == 401
    assert client.post("/api/auth/setup", json={"password": "correct horse battery"}).status_code == 200

    assert client.get("/api/house-picture").json() == {"picture": None}
    shown = client.put("/api/house-picture", json={"picture": b64(CAMERA)}).json()["picture"]
    assert shown == f"data:image/jpeg;base64,{b64(CLEAN)}"
    assert client.get("/api/house-picture").json()["picture"] == shown

    for wrong, text in (("not base64!", "kein Bild"), (b64(b"text"), "kein Bild"),
                        (b64(b"\xff\xd8\xff" + bytes(housepicture.MAX_BYTES)), "zu groß")):
        answer = client.put("/api/house-picture", json={"picture": wrong})
        assert answer.status_code == 400 and text in answer.json()["detail"]
    assert client.get("/api/house-picture").json()["picture"] == shown  # a refused one changes nothing

    assert client.delete("/api/house-picture").json() == {"picture": None}
    assert client.get("/api/house-picture").json() == {"picture": None}


@pytest.mark.parametrize("kept", ["%%%", b64(b"<svg/>"), 5, {"a": 1}])
def test_a_restored_backup_can_hold_anything(tmp_path, kept):
    storage = Storage(tmp_path / "t.db")
    storage.set_meta(housepicture.META, kept)
    assert housepicture.load(storage) is None
