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


def contrast(crop):
    light = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB)[..., 0].astype(np.float32)
    return np.median(light) - np.percentile(light, 2)


@pytest.mark.parametrize("bg, fg", [(ORANGE_OBS, RED_TEXT_OBS), (ORANGE_CARD, RED_TEXT_CARD)], ids=["obs", "capture card"])
def test_dark_text_on_a_team_row_is_found_also_with_little_contrast(bg, fg):
    crop = row(bg, "xc Amity", fg)
    assert ocr.dark_text_row(crop)


def test_the_capture_card_row_is_in_the_range_that_was_missed_before(monkeypatch):
    crop = row(ORANGE_CARD, "xc Amity", RED_TEXT_CARD)
    assert 25 < contrast(crop) < 30
    monkeypatch.setattr(ocr, "TEAM_TEXT_DARKER", 30)
    assert not ocr.dark_text_row(crop)


def test_your_own_row_in_white_is_left_alone_even_with_a_one_letter_name_on_yellow():
    yellow, white, shadow = (20, 200, 235), (250, 250, 250), (20, 120, 150)
    assert not ocr.dark_text_row(row(yellow, "N", white, outline_bgr=shadow), "name")
    assert not ocr.dark_text_row(row(yellow, "Nolanimati", white, outline_bgr=shadow), "name")
