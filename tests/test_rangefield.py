"""Training-only covariance, support taper and shared multi-epoch response."""

import numpy as np

from moonpalette import rangefield, surface


def scene():
    rng = np.random.default_rng(1301)
    xy = rng.uniform(-0.42, 0.42, (500, 2))
    normal = surface.normals(xy, 0.5)
    common = rng.normal(0, 0.04, (500, 2))
    cast = 0.006 * np.sin(8 * xy)
    samples = common + np.array([-1.0, 0.25, 0.75])[:, None, None] * cast
    return samples, normal


def test_symmetry_and_training_exclusion():
    z, n = scene()
    train = np.arange(len(n)) % 4 != 1
    w = np.ones(len(n))
    w[~train] = 0
    field = rangefield.Field(z, w, n)
    step = field.evaluate(n[~train])
    corrected = z[:, ~train] + step
    assert corrected.std(0).mean() < z[:, ~train].std(0).mean()
    assert abs(step).max() <= 0.006
    # Neither brightness outliers nor unknown colours at non-training points
    # may influence the local covariance, length or predictions.
    z[:, ~train] += 100
    new = rangefield.Field(z, w, n)
    assert new.report() == field.report()
    np.testing.assert_array_equal(new.evaluate(n[~train]), step)
    order = [1, 2, 0]
    changed = rangefield.Field(z[order], w, n)
    np.testing.assert_allclose(changed.evaluate(n[~train]), step[order], atol=1e-10)
    # Only differenced residuals enter the local stage.
    shared = np.arange(len(n))[:, None] * 0.01
    moved = rangefield.Field(z + shared, w, n)
    np.testing.assert_allclose(moved.evaluate(n[~train]), step, atol=1e-10)


def test_length_responds_to_spatial_dependence():
    z, n = scene()
    weights = np.ones(len(n))
    correlated = rangefield.Field(z, weights, n)
    shuffled = rangefield.Field(np.random.default_rng(5).permutation(z, axis=1), weights, n)
    assert np.median(correlated.length) > np.median(shuffled.length)
    assert np.median(correlated.strength) > np.median(shuffled.strength)
    info = []
    # The clean sinusoid reaches the length ceiling everywhere. Add a
    # second, uncorrelated terrain to test the within-frame adaptation.
    mixed = z.copy()
    mixed[:, n[:, 0] < 0] += np.random.default_rng(17).normal(0, 0.009, mixed[:, n[:, 0] < 0].shape)
    result = rangefield.Field(mixed, weights, n).evaluate(n, details=info)
    assert np.ptp(np.vstack(info)[:, 3]) > 0.1
    assert np.max(abs(result)) > 0


def test_support_limits_and_no_signal():
    z, n = scene()
    for count in [0, 5, 15]:
        field = rangefield.Field(z, (np.arange(len(n)) < count).astype(float), n)
        assert not field.report()["supported"]
        np.testing.assert_array_equal(field.evaluate(n), 0)
    w = np.ones(len(n))
    field = rangefield.Field(z, w, n)
    np.testing.assert_allclose(field.evaluate(np.array([[1.0, 0.0, 0.0]])), 0, atol=1e-9)
    assert field.evaluate(n[:0]).shape == (3, 0, 2)
    zero = rangefield.Field(z * 0, w, n)
    np.testing.assert_array_equal(zero.evaluate(n), 0)
    assert np.isfinite(zero.length).all()


def test_rotated_camera_grid_and_chunking():
    z, n = scene()
    field = rangefield.Field(z, np.ones(len(n)), n)
    pts = np.vstack([n, n])
    predicted = field.evaluate(pts)
    np.testing.assert_array_equal(predicted[:, :500], predicted[:, 500:])
    np.testing.assert_allclose(
        field.evaluate(n[:, ::-1], camera=n[:, ::-1]), predicted[:, :500], atol=1e-8
    )
