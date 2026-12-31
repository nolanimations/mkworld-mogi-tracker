import cv2
import numpy as np
import pytest

from mogi_tracker import ocr


def row(bg_bgr, text, text_bgr, outline_bgr=None):
    crop = np.zeros((ocr.CROP_H, 400, 3), np.uint8)
    crop[:] = bg_bgr
    if outline_bgr is not None:
        cv2.putText(crop, text, (12, 50), cv2.FONT_HERSHEY_DUPLEX, 1.5, outline_bgr, 7, cv2.LINE_AA)
    cv2.putText(crop, text, (12, 50), cv2.FONT_HERSHEY_DUPLEX, 1.5, text_bgr, 3, cv2.LINE_AA)
    return cv2.GaussianBlur(crop, (3, 3), 0)


ORANGE_OBS, RED_TEXT_OBS = (43, 70, 229), (40, 40, 160)
ORANGE_CARD, RED_TEXT_CARD = (50, 84, 254), (52, 60, 210)        # brighter reds
ORANGE_BLOWN, RED_TEXT_BLOWN = (20, 83, 255), (7, 33, 248)


def contrast(crop):
    light = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB)[..., 0].astype(np.float32)
    return np.median(light) - np.percentile(light, 2)


@pytest.mark.parametrize("bg, fg", [(ORANGE_OBS, RED_TEXT_OBS), (ORANGE_CARD, RED_TEXT_CARD), (ORANGE_BLOWN, RED_TEXT_BLOWN)],
                         ids=["obs", "capture card", "blown out red"])
def test_low_contrast_team_text(bg, fg):
    crop = row(bg, "xc Amity", fg)
    assert ocr.dark_text_row(crop)


def test_recover_overexposed_red_text():
    crop = row(ORANGE_BLOWN, "xc Amity", RED_TEXT_BLOWN)
    assert contrast(crop) < ocr.TEAM_TEXT_DARKER
    assert ocr.dark_text_row(crop)
    light = ocr.white_text(crop)[..., 0]
    assert np.percentile(light, 99) > 200 and np.median(light) < 60


def test_preserve_white_text_on_yellow():
    yellow, white, shadow = (20, 200, 235), (250, 250, 250), (20, 120, 150)
    assert not ocr.dark_text_row(row(yellow, "N", white, outline_bgr=shadow), "name")
    assert not ocr.dark_text_row(row(yellow, "Nolanimati", white, outline_bgr=shadow), "name")


def test_ignore_gain_and_rank_shadows(monkeypatch):
    img = np.zeros((1080, 1920, 3), np.uint8)
    crop = row((150, 200, 80), "15", (130, 220, 225), outline_bgr=(90, 130, 40))
    for kind in ("gain", "rank"):
        x0, x1 = ocr.FIELD_CROPS[kind]
        img[:ocr.CROP_H, x0:x1] = crop[:, :x1 - x0]
        assert ocr.dark_text_row(crop[:, :x1 - x0], kind)
    top = -ocr.CROP_TOP_IN_ROW
    plain = ocr.crop_field(img, "rank", top)
    assert (ocr.crop_field(img, "gain", top, team=True) == ocr.crop_field(img, "gain", top)).all()

    class Reader:
        def recognise(self, crops):
            return [("1", 1.0) if (c == plain).all() else ("", 0.0) for c in crops]

    monkeypatch.setattr(ocr, "get_reader", Reader)
    assert ocr.rank_at(img, top, team=True) == 1
