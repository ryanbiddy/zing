"""In a wide shot the camera follows the main speaker when they are in it, and whoever is talking when they are not."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from myzing.factory import cut
from myzing.layout import detector

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")

RED, GREEN, BLUE = (40, 40, 220), (60, 200, 60), (220, 60, 40)
CLOSE = (130, 30, 60, 60)
LEFT, RIGHT = (50, 40, 32, 32), (230, 40, 30, 30)
HAND = (122, 100, 31, 31)                       # taken for a face while it is up


def face_row(x, y, w, h):
    return [x, y, w, h, x + w*.3, y + h*.35, x + w*.7, y + h*.35, x + w*.5, y + h*.55, x + w*.35, y + h*.75, x + w*.65, y + h*.75, .9]


def draw(img, box, shirt, lips):
    x, y, w, h = box
    cv2.rectangle(img, (x - w, y + h), (x + 2*w, 179), shirt, -1)
    cv2.rectangle(img, (x, y), (x + w, y + h), (150, 170, 200), -1)
    cv2.rectangle(img, (x + w//5, y + int(h*.65)), (x + w*4//5, y + h - 2), (lips, lips, lips), -1)


@pytest.fixture
def cams(tmp_path, monkeypatch):
    def detect(img):
        boxes = [CLOSE] if img[2, 2, 0] > 128 else [LEFT] if img[2, 60, 0] > 128 else [LEFT, RIGHT]
        if img[2, 120, 0] > 128:
            boxes = [*boxes, HAND]
        return None, np.array([face_row(*b) for b in boxes], dtype=np.float32)

    monkeypatch.setattr(detector, "require_model", lambda: tmp_path / "model")
    monkeypatch.setattr(cv2, "FaceDetectorYN", SimpleNamespace(create=lambda *a: SimpleNamespace(
        setInputSize=lambda size: None, detect=detect)))
    monkeypatch.setattr(cut, "_camera_cuts", lambda *a: [2.0])
    monkeypatch.setattr(cut, "_overlays", lambda *a: [])
    monkeypatch.setattr(cut, "burned_caption_top", lambda d: None)
    (tmp_path / "frames").mkdir()

    def make(left_shirt, right_shirt, turned=(), hand=()):
        """Two seconds close on someone in red, then seven of a wide shot: the left face smiles, the right one talks."""
        for i in range(270):
            img, beat = np.full((180, 320, 3), 90, dtype=np.uint8), i//2 % 2
            if i < 60:
                img[:10, :10] = 255
                draw(img, CLOSE, RED, 80)
            else:
                draw(img, LEFT, left_shirt, 80 + 40*beat)
                draw(img, RIGHT, right_shirt, 80 + 56*beat)
                if hand:                                 # it moves all the time, and passes for a face only now and then
                    draw(img, HAND, (90, 90, 90), 60 + 150*beat)
                if i in hand:
                    img[:10, 110:130] = 255
                if i in turned:
                    img[:10, 50:70] = 255
            cv2.imwrite(str(tmp_path / "frames" / f"{i+1:05d}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, 100])
        return [c for c in cut.cams(tmp_path)["cams"] if c["from"] >= 2]

    return make


def test_the_talker_is_framed_when_the_close_ups_are_of_someone_else(cams):
    assert {c["cx"] for c in cams(GREEN, BLUE)} == {(RIGHT[0] + RIGHT[2]/2)/320}


def test_the_main_speaker_is_still_framed_when_they_are_in_the_wide_shot(cams):
    assert {c["cx"] for c in cams(RED, BLUE)} == {(LEFT[0] + LEFT[2]/2)/320}


def test_the_camera_does_not_slide_to_the_next_person_when_a_face_is_lost(cams):
    """A head turned away for a second is still that person."""
    assert {c["cx"] for c in cams(GREEN, BLUE, turned=range(190, 225))} == {(RIGHT[0] + RIGHT[2]/2)/320}


def test_a_hand_that_looks_like_a_face_for_a_moment_is_not_a_speaker(cams):
    assert {c["cx"] for c in cams(GREEN, BLUE, hand=range(155, 175))} == {(RIGHT[0] + RIGHT[2]/2)/320}
