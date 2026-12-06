import numpy as np
from PIL import Image

from autorotate import model

from .conftest import StubClassifier, make_image


def red_corner(img: Image.Image) -> tuple[bool, bool]:
    a = np.asarray(img.convert("RGB"), dtype=np.int16)
    ys, xs = np.nonzero((a[..., 0] > 150) & (a[..., 1] < 80))
    return ys.mean() < a.shape[0] / 2, xs.mean() < a.shape[1] / 2


def test_rotate_cw_is_clockwise():
    img = make_image(0)
    assert red_corner(img) == (True, True)
    # top-left goes to top-right when turned clockwise
    assert red_corner(model.rotate_cw(img, 90)) == (True, False)
    assert red_corner(model.rotate_cw(img, 180)) == (False, False)
    assert red_corner(model.rotate_cw(img, 270)) == (False, True)
    assert model.rotate_cw(img, 90).size == (img.height, img.width)


def test_correction_restores_upright():
    for needs in (90, 180, 270):
        assert red_corner(model.rotate_cw(make_image(needs), needs)) == (True, True)


def test_preprocess_shape_and_normalisation():
    x = model.preprocess(Image.new("RGB", (1000, 600), (124, 116, 104)))
    assert x.shape == (3, 384, 384)
    assert x.dtype == np.float32
    assert abs(float(x.mean())) < 0.05  # ImageNet mean colour normalises to ~0


def test_classify_candidates_and_verification():
    imgs = [make_image(n) for n in (0, 90, 180, 270)]
    res = model.classify(StubClassifier(), imgs, 0.6)
    assert [r["candidate"] for r in res] == [False, True, True, True]
    assert [r["pred_angle"] for r in res] == [0, 90, 180, 270]
    assert [r["verified"] for r in res] == [None, 1, 1, 1]


def test_threshold_blocks_low_confidence():
    class Unsure:
        def predict(self, images):
            return np.tile(np.array([0.45, 0.55, 0.0, 0.0], dtype=np.float32), (len(images), 1))

    r = model.classify(Unsure(), [make_image(0)], 0.6)[0]
    assert r["candidate"] is False
    assert r["pred_angle"] == 90  # argmax, but not a candidate


def test_load_image_flattens_alpha():
    import io

    rgba = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    buf = io.BytesIO()
    rgba.save(buf, "PNG")
    img = model.load_image(buf.getvalue())
    assert img.mode == "RGB"
    assert img.getpixel((5, 5)) == (255, 255, 255)
