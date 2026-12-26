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
    at = {"left": LEFT, "right": RIGHT, "hand": HAND}

    def detect(img):
        boxes = [CLOSE] if img[2, 2, 0] > 128 else [] if img[2, 60, 0] > 128 else [at["right"]]
        if img[2, 2, 0] <= 128:                          # faces are where the frame's own marks say
            boxes = [(int(img[4, 200, 0]), *at["left"][1:])] * bool(img[4, 200, 0] > 8) + boxes
        if img[2, 120, 0] > 128:
            boxes = [*boxes, at["hand"]]
        rows = [face_row(*b) for b in boxes]
        if img[2, 90, 0] > 128:                          # a profile: both eyes and the mouth on one side of the box
            for row in rows:
                if tuple(row[:4]) == tuple(at["right"]):
                    row[4:14] = [row[0] + 2, row[1] + 10] * 5
        return None, np.array(rows, dtype=np.float32)

    monkeypatch.setattr(detector, "require_model", lambda: tmp_path / "model")
    monkeypatch.setattr(cv2, "FaceDetectorYN", SimpleNamespace(create=lambda *a: SimpleNamespace(
        setInputSize=lambda size: None, detect=detect)))
    monkeypatch.setattr(cut, "_camera_cuts", lambda *a: [2.0])
    monkeypatch.setattr(cut, "_overlays", lambda *a: [])
    monkeypatch.setattr(cut, "burned_caption_top", lambda d: None)
    (tmp_path / "frames").mkdir()

    def make(left_shirt, right_shirt, turned=(), hand=(), left=LEFT, walk=None, talking=None, right=RIGHT, hand_at=HAND, missed=(), frames=270, profile=()):
        """Two seconds close on someone in red, then seven of a wide shot: the left face smiles, the right one talks."""
        at.update(left=left or LEFT, right=right, hand=hand_at)
        talking = walk is None if talking is None else talking
        for i in range(frames):
            img, beat = np.full((180, 320, 3), 90, dtype=np.uint8), i//2 % 2
            if i < 60:
                img[:10, :10] = 255
                draw(img, CLOSE, RED, 80)
            else:
                place = left if walk is None else (walk(i), *left[1:])
                if place:
                    draw(img, place, left_shirt, 80 + 40*beat)
                    img[:10, 190:210] = 0 if i in missed else place[0]
                else:
                    img[:10, 190:210] = 0
                draw(img, at["right"], right_shirt, 80 + 56*beat*talking)
                if hand:                                 # it moves all the time, and passes for a face only now and then
                    draw(img, at["hand"], (90, 90, 90), 60 + 150*beat)
                if i in hand:
                    img[:10, 110:130] = 255
                img[:10, 80:100] = 255 if i in profile else 0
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


def test_a_person_sitting_close_does_not_take_the_camera(cams):
    beside = (RIGHT[0] - 44, 40, 32, 32)
    assert {c["cx"] for c in cams(GREEN, BLUE, left=beside, turned=range(190, 215))} == {(RIGHT[0] + RIGHT[2]/2)/320}


def test_one_person_and_a_passing_hand_is_still_one_person(cams):
    assert {c["cx"] for c in cams(GREEN, BLUE, left=None, hand=range(155, 175))} == {(RIGHT[0] + RIGHT[2]/2)/320}


def test_a_speaker_who_walks_is_followed_from_where_they_start(cams):
    got = cams(RED, BLUE, walk=lambda i: 20 + (i-60)*130//210)
    assert got[0]["cx"] == pytest.approx((20 + 16)/320, abs=.03)
    assert got[-1]["cx"] >= .3 and [c["cx"] for c in got] == sorted(c["cx"] for c in got)


def test_a_speaker_who_walks_far_past_a_quiet_guest_is_still_followed(cams):
    got = cams(RED, BLUE, left=(50, 40, 18, 18), right=(230, 40, 18, 18), walk=lambda i: 20 + (i-60)*160//210)
    assert got[0]["cx"] < .2 and got[-1]["cx"] > .4
    assert all(abs(c["cx"] - 239/320) > .05 for c in got)


def test_a_hand_beside_a_guest_does_not_borrow_their_place(cams):
    got = cams(GREEN, BLUE, hand=range(155, 175), hand_at=(94, 75, 31, 31))
    assert {c["cx"] for c in got} == {(RIGHT[0] + RIGHT[2]/2)/320}


def test_a_guest_seen_before_the_talker_does_not_take_the_camera(cams):
    """The talker is turned away as the shot starts, and the guest then leans back in their chair."""
    got = cams(GREEN, BLUE, turned=range(60, 75), walk=lambda i: 80 if i < 75 else 50, talking=True)
    assert {c["cx"] for c in got} == {(RIGHT[0] + RIGHT[2]/2)/320}


def talker(c, right=RIGHT):
    return c["cx"] == (right[0] + right[2]/2)/320


def test_a_speaker_who_takes_big_steps_is_followed(cams):
    got = cams(RED, BLUE, left=(50, 40, 18, 18), right=(230, 40, 18, 18), walk=lambda i: 40 + min(120, max(0, (i-165)*28//15)))
    assert got[0]["cx"] == 49/320 and got[-1]["cx"] == pytest.approx(169/320, abs=.05)


def test_a_hand_does_not_stand_in_for_a_guest_who_is_missed(cams):
    assert all(map(talker, cams(GREEN, BLUE, hand=range(155, 175), hand_at=(160, 80, 31, 31), missed=range(155, 175))))


def test_a_talker_missed_in_a_few_frames_keeps_the_camera(cams):
    assert all(map(talker, cams(GREEN, RED, turned=[81, 122, 206])))


def test_people_dressed_alike_are_told_apart_by_place(cams):
    beside = (RIGHT[0] - 44, 40, 32, 32)
    assert all(map(talker, cams(GREEN, GREEN, left=beside, turned=range(190, 215))))
    assert all(map(talker, cams(GREEN, GREEN, turned=range(170, 230))))


def test_a_walker_whose_clothes_are_out_of_the_picture_is_followed_by_place(cams):
    low = (50, 140, 32, 32)
    got = cams(RED, BLUE, left=low, right=(230, 140, 32, 32), walk=lambda i: 20 + (i-60)*130//210, talking=False)
    assert got[0]["cx"] == pytest.approx(36/320, abs=.03) and got[-1]["cx"] > .3


@pytest.mark.parametrize("frames,hand", [(105, range(78, 87)), (120, range(86, 95))])
def test_a_hand_in_a_short_shot_is_not_a_speaker(cams, frames, hand):
    assert all(map(talker, cams(GREEN, BLUE, hand=hand, frames=frames)))


def test_a_speaker_alone_in_a_tile_keeps_the_tile(cams, monkeypatch):
    """The other one was hardly ever found, so nobody else is left to say where the tiles are."""
    monkeypatch.setattr(cut, "_grid_tiles", lambda images, faces: [[0, 0, .5, 1], [.5, 0, 1, 1]] if len(faces) > 1 else [])
    got = cams(GREEN, BLUE, missed=[i for i in range(60, 270) if not 160 <= i < 172])
    assert got and all(talker(c) and c["tile"] == [.5, 0, 1, 1] for c in got)


def test_a_talker_in_profile_is_still_in_the_picture(cams):
    """Facing the guest, their landmarks fail the frontal check while the detector stays sure of the face."""
    for c in cams(GREEN, RED, profile=[*range(60, 129), *range(172, 240)], frames=240):
        assert c["cx"] > .5


def test_clothes_that_barely_show_do_not_choose_the_speaker(cams):
    for c in cams(RED, BLUE, left=(50, 140, 32, 32)):
        assert c["cx"] > .5


def test_nothing_private_is_saved(cams):
    assert not {"heads", "others"} & {k for c in cams(GREEN, BLUE) for k in c}
