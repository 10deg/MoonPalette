import json

import cv2
import numpy as np
import pytest

from moonpalette.core import Settings
from moonpalette.files import read
from moonpalette.server import Workspace


def test_session_reference_export_and_recovery():
    ws = Workspace()
    img = np.zeros((256, 256, 3), "uint16")
    cv2.circle(img, (128, 128), 100, (14000, 21000, 20000), -1)
    data = cv2.imencode(".png", img)[1].tobytes()
    cfg = Settings(auto_align=False, use_anchor=False)
    first = json.loads(ws.run("/open", None, cfg, data, ""))
    assert first["before"].startswith("data:image/png")
    with pytest.raises(ValueError):
        ws.run("/open", None, cfg, b"x", "")
    second = json.loads(ws.run("/reference", first["token"], cfg, data, ""))
    assert second["report"]["method"] == "distribution"
    with pytest.raises(ValueError):
        ws.run("/export", first["token"], cfg, b"", "tiff")
    out = read(ws.run("/export", second["token"], cfg, b"", "linear"))
    assert out.shape == img.shape and out.dtype == img.dtype
    result = json.loads(ws.run("/standard", second["token"], cfg, b"", ""))
    assert result["report"]["method"] == "standard"


def test_inspect_before_fit_preserves_previous_token_and_precision():
    ws = Workspace()
    img = np.full((128, 192, 3), 15000, "uint16")
    data = cv2.imencode(".png", img)[1].tobytes()
    ws.token = "active"
    result = json.loads(ws.run("/inspect", None, Settings(), data, ""))
    assert result["size"] == [192, 128]
    assert result["dtype"] == "uint16"
    assert result["before"].startswith("data:image/png")
    assert ws.token == "active"
    with pytest.raises(ValueError):
        ws.run("/inspect", None, Settings(), b"bad", "")
    assert ws.token == "active"
