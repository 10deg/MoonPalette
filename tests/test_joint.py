"""Regression tests of shared-colour fitting and the local batch workspace."""

import json
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest

from moonpalette.analysis import luminance
from moonpalette.core import Processor, Settings
from moonpalette.files import encode, linear, read
from moonpalette.joint import _predict, _scatter, _solve, calibrate
from moonpalette.server import JointWorkspace


@pytest.mark.parametrize("legacy", [True, False])
def test_three_epoch_shared_signal_and_symmetry(legacy):
    rng = np.random.default_rng(93)
    grid = rng.uniform(-0.7, 0.7, (600, 2))
    common = rng.normal(0, 0.05, (600, 2))
    levels = rng.uniform(-1, 1, (3, 600, 1))
    base = common + np.array([-0.036, 0, 0.036])[:, None, None] * grid
    design = np.stack(
        [
            np.column_stack([grid, level, grid * level, common, np.ones(600)])
            if legacy
            else np.column_stack([grid, level, b, np.zeros_like(b), np.ones(600)])
            for level, b in zip(levels, base)
        ]
    )
    coeff, gain = _solve(base, design, legacy=legacy)
    pred = _predict(base, design, coeff, gain)
    assert np.median(_scatter(pred)) < 0.25 * np.median(_scatter(base))
    assert np.median(np.abs(pred.mean(0) - common)) < 0.003
    assert gain >= 1
    reverse, scale = _solve(base[::-1], design[::-1], legacy=legacy)
    np.testing.assert_allclose(coeff, reverse[::-1], atol=1e-9)
    assert abs(gain - scale) < 1e-9


@pytest.fixture(scope="module")
def observations():
    x = read(Path(__file__).parents[1] / "tests/fixtures/legacy-disc.png")
    x = 0.76 * linear(cv2.resize(x, (640, 640), interpolation=cv2.INTER_AREA), "linear")
    u = np.linspace(-1, 1, 640, dtype="f")
    y = x.copy()
    y[:, :, 0] *= np.exp(0.035 * u)
    y[:, :, 2] *= np.exp(0.035 * u[:, None])
    return x, y


def test_joint_preserves_independent_and_luminance(observations):
    jobs = [Processor(x) for x in observations]
    cfg = Settings(auto_align=False, encoding="linear")
    independent = jobs[0].render(cfg)
    joint = calibrate(jobs, [cfg, cfg])
    assert joint.diagnostics["common"] > 500
    assert joint.sites.shape == (joint.diagnostics["common"], 6)
    np.testing.assert_array_equal(jobs[0].render(cfg), independent)
    doc = joint.report()
    json.dumps(doc, allow_nan=False)
    res = joint.calibrated[0]
    result = res.render(cfg)
    np.testing.assert_allclose(
        luminance(result.astype("f")), luminance(independent.astype("f")), atol=2.0
    )
    assert len(joint.site_csv().splitlines()) == len(joint.sites) + 1
    np.testing.assert_allclose(result, res.render(cfg, strip=106), atol=1)


def test_no_change_for_duplicates(observations):
    cfg = Settings(auto_align=False, encoding="linear")
    job = Processor(observations[0])
    j = calibrate([job, job], [cfg, cfg])
    assert not j.diagnostics["accepted"]
    np.testing.assert_array_equal(j.calibrated[0].render(cfg), j.independent[0].render(cfg))
    with pytest.raises(ValueError):
        calibrate([job], [cfg])
    with pytest.raises(ValueError):
        calibrate([job, Processor(*observations)], [cfg, cfg])


def test_joint_upload_preview_and_export(observations):
    ws = JointWorkspace()
    cfg = Settings(auto_align=False)
    parts = [encode(np.rint(x * 65535).astype("uint16"), "linear") for x in observations]
    payload = b"".join(parts)
    manifest = json.dumps([dict(size=len(p)) for p in parts])
    with pytest.raises(ValueError):
        ws.run("/joint/fit", None, cfg, payload[:-1], {}, manifest)
    answer = json.loads(ws.run("/joint/fit", None, cfg, payload, {}, manifest))
    assert len(answer["previews"]) == 2
    assert answer["report"]["joint"]["algorithm"] == "surface"
    with pytest.raises(ValueError, match="未知联合校准算法"):
        ws.run("/joint/fit", None, cfg, payload, {"algorithm": ["bad"]}, manifest)
    token = answer["token"]
    with pytest.raises(ValueError):
        ws.run("/joint/csv", "stale", cfg, b"", {}, "")
    with pytest.raises(ValueError):
        ws.run("/joint/export", token, cfg, b"", {"index": ["3"]}, "")
    result = ws.run("/joint/export", token, cfg, b"", {"index": ["1"]}, "")
    assert read(result).shape == observations[1].shape
    update = json.loads(ws.run("/joint/preview", token, replace(cfg, saturation=8), b"", {}, ""))
    assert update["report"]["observations"][0]["output"]["settings"]["saturation"] == 8


def test_dark_pair_guard_ignores_bright_pixels_and_disputed_colors():
    from moonpalette.joint import _dark_pairs, _pair_penalty

    rng = np.random.default_rng(203)
    tiles = np.repeat(np.arange(20), 12)
    base = np.repeat(rng.normal(0, 0.04, (20, 2)), 12, axis=0)
    base = np.stack([base, base, base])
    design = np.zeros((3, len(tiles), 8))
    design[:, :, 2] = np.tile(np.arange(12), 20)
    design[:, :, 3:5] = base
    dark = _dark_pairs(base, design, tiles)
    assert dark is not None
    assert dark[0].shape[1] > 50
    # A uniform ten-percent contraction must be detected on every retained pair.
    test = np.zeros((8, 2))
    test[3:5] = -0.1 * np.eye(2)
    projection = np.einsum("npk,k->np", _pair_penalty(dark), test.ravel())
    np.testing.assert_allclose(projection, -0.1 * np.linalg.norm(dark[0], axis=2), atol=1e-12)
    base[:, design[0, :, 2] > 2] += rng.normal(0, 1, (3, 180, 2))
    np.testing.assert_array_equal(_dark_pairs(base, design, tiles)[0], dark[0])
    base[2] *= -1
    assert _dark_pairs(base, design, tiles) is None


def test_three_date_protection_and_composition():
    from moonpalette.joint import _dark_pairs, _merge
    from moonpalette.matching import disc_basis

    rng = np.random.default_rng(10)
    xy = rng.uniform(-0.8, 0.8, (1000, 2))
    tiles = np.floor((xy[:, 0] + 1) * 4) + 8 * np.floor((xy[:, 1] + 1) * 4)
    original = rng.normal(0, 0.045, (1000, 2))
    smooth = np.array([-0.012, 0, 0.012])[:, None, None] * xy
    base = original + smooth
    shapes = [
        np.column_stack([xy, rng.uniform(-1, 1, len(xy)), b, f, np.ones(len(xy))])
        for b, f in zip(base, smooth)
    ]
    design = np.stack(shapes)
    co, gain = _solve(base, design, tiles)
    other, g = _solve(base[::-1], design[::-1], tiles)
    np.testing.assert_allclose(co, other[::-1], atol=1e-8)
    assert gain == pytest.approx(g)
    assert np.linalg.svd(np.eye(2) + co[:, 3:5], compute_uv=False).min() >= 0.6
    assert gain >= 1
    end = _predict(base, design, co, gain)
    assert np.median(_scatter(end)) < 0.2 * np.median(_scatter(base))
    start, dx = _dark_pairs(base, design, tiles)
    ratios = (
        gain
        * np.linalg.norm(start + np.einsum("nmp,npk->nmk", dx, co), axis=2)
        / np.linalg.norm(start, axis=2)
    )
    assert (np.percentile(ratios, 5, axis=1) > 0.999).all()
    # Recompose a model including the original gradients, target and response.
    model = dict(
        field=rng.normal(0, 0.003, (12, 2)).tolist(),
        target=[0.01, -0.01],
        matrix=[[1.5, 0.2], [0.1, 2.0]],
    )
    basis = disc_basis((xy + 1) * 50 - 0.5, (100, 100), [])
    light = design[0, :, 2:3]
    fields = np.column_stack([basis, light, xy * light])
    offset = np.einsum("ij,jk->ik", fields, model["field"]) + model["target"]
    chroma = np.einsum("ij,jk->ik", original, model["matrix"]) + offset
    d = np.column_stack([xy, light, chroma, offset, np.ones(len(xy))])
    merged = _merge(model, [], co[0], gain)
    actual = (
        merged["target"]
        + np.einsum("ij,jk->ik", fields, merged["field"])
        + np.einsum("ij,jk->ik", original, merged["matrix"])
    )
    np.testing.assert_allclose(
        actual, gain * (chroma + np.einsum("ij,jk->ik", d, co[0])), atol=1e-12
    )


def test_refinement_weak_axis_and_coupled_adjustment():
    from moonpalette.joint import _constrain_response

    n, p = 3, 15
    normal = np.eye(n * p * 2)
    normal[6, 0] = normal[0, 6] = 0.4
    t = np.zeros((n, p, 2))
    t[0, 3, 0] = -0.25
    t[2, 4, 1] = -0.4
    M = np.stack([np.diag([0.65, 1]), np.eye(2), np.diag([1, 0.71])])
    c = _constrain_response(normal, t.copy(), M)
    net = np.einsum("nij,njk->nik", M, np.eye(2) + c[:, 3:5])
    np.testing.assert_allclose(np.linalg.svd(net, compute_uv=False)[:, 1], [0.6, 1, 0.6], atol=1e-9)
    assert c[0, 0, 0] < 0
    np.testing.assert_array_equal(c[1], t[1])


def test_second_pass_recomposes_and_reorders():
    from moonpalette.joint import _merge_residual, _residual_basis
    from moonpalette.matching import disc_basis

    rng = np.random.default_rng(730)
    xy = rng.uniform(-0.7, 0.7, (850, 2))
    tiles = np.floor((xy[:, 0] + 1) * 4) + 8 * np.floor((xy[:, 1] + 1) * 4)
    common = rng.normal(0, 0.045, (850, 2))
    field = np.array([-0.034, 0, 0.034])[:, None, None] * (xy**2 - 0.16)
    base = common + field
    design = np.stack([np.column_stack([xy, rng.uniform(-0.7, 0.7, len(xy))]) for _ in base])
    u = _residual_basis(base, design)
    start = np.repeat(np.eye(2)[None], 3, axis=0)
    c, g = _solve(base, u, tiles, transition=start)
    reverse, other = _solve(base[::-1], u[::-1], tiles, transition=start[::-1])
    np.testing.assert_allclose(c, reverse[::-1], atol=1e-9)
    assert g == pytest.approx(other)
    assert np.median(_scatter(_predict(base, u, c, g))) < np.median(_scatter(base))
    model = dict(
        field=rng.normal(0, 0.002, (12, 2)).tolist(),
        matrix=[[2, 0.05], [-0.1, 2.2]],
        target=[0.01, -0.01],
    )
    basis = disc_basis((xy + 1) * 50 - 0.5, (100, 100), [])
    level = design[0, :, 2:3]
    features = np.column_stack([basis, level, xy * level])

    def apply(model):
        return (
            model["target"]
            + np.einsum("ij,jk->ik", features, model["field"])
            + np.einsum("ij,jk->ik", common, model["matrix"])
        )

    single = apply(model)
    query = _residual_basis(single[None], design[:1])
    np.testing.assert_allclose(
        apply(_merge_residual(model, c[0], g)),
        _predict(single[None], query, c[:1], g)[0],
        atol=1e-12,
    )


def test_adaptive_rejection_preserves_protected_result(observations, monkeypatch):
    import moonpalette.joint as joint

    cfg = Settings(auto_align=False, encoding="linear")
    jobs = [Processor(x) for x in observations]
    protected = calibrate(jobs, [cfg, cfg], algorithm="protected")
    original = joint._validate

    def reject(*args, **kwargs):
        report, ok = original(*args, **kwargs)
        report["refinement"]["passed"] = False
        return report, ok

    monkeypatch.setattr(joint, "_validate", reject)
    result = calibrate(jobs, [cfg, cfg], algorithm="adaptive")
    assert not result.diagnostics["refinement"]["accepted"]
    assert result.diagnostics["applied"] == protected.diagnostics["applied"]
    np.testing.assert_array_equal(result.sites, protected.sites)
    for p, q in zip(result.calibrated, protected.calibrated):
        np.testing.assert_array_equal(p.render(cfg), q.render(cfg))


def test_near_pairs_detect_opposite_directions_and_exclude_bright_sites():
    from moonpalette.joint import _near_pairs, _pair_penalty

    cells = np.repeat(np.arange(20), 8)
    colors = np.column_stack([cells * 0.001, np.zeros(len(cells))])
    x = np.stack([colors, -colors])
    design = np.zeros((2, len(cells), 15))
    design[:, :, 2] = np.tile(np.arange(8), 20)
    design[:, :, 3:5] = x
    pairs = _near_pairs(x, design, cells)
    c, _ = pairs
    assert len(c[0]) >= 6
    np.testing.assert_allclose(c[0], -c[1])
    assert np.max(abs(c)) < 0.005
    t = np.zeros((15, 2))
    t[3:5] = -np.eye(2)
    np.testing.assert_allclose(
        np.einsum("nmp,p->nm", _pair_penalty(pairs), t.ravel()), -np.linalg.norm(c, axis=2)
    )
    x[:, design[0, :, 2] >= 4] = 100
    np.testing.assert_array_equal(_near_pairs(x, design, cells)[0], c)
    assert _near_pairs(x * 0, design, cells) is None
    assert _near_pairs(x, design, cells * 0) is None


def test_near_score_rejects_gain_only():
    from moonpalette.joint import _near_score

    cells = np.repeat(np.arange(20), 8)
    x = np.stack([np.column_stack([cells * 0.002, np.zeros(len(cells))])] * 2)
    design = np.zeros((2, len(cells), 3))
    previous = x.copy()
    previous[:, cells == 1] = 0
    assert not _near_score(x, previous, previous * 2, design, cells)["passed"]
    assert _near_score(x, previous, x, design, cells)["passed"]
    assert not _near_score(x, previous, x, design, cells * 0)["passed"]


def test_local_symmetry_with_three_dates():
    from moonpalette.joint import _near_pairs, _residual_basis

    rng = np.random.default_rng(880)
    cells = np.repeat(np.arange(50), 24)
    xy = rng.uniform(-0.6, 0.6, (50, 2))[cells]
    c = rng.normal(0, 0.03, (50, 2))[cells]
    base = c + np.array([-0.012, 0, 0.012])[:, None, None] * xy
    u = np.stack([np.column_stack([xy, rng.uniform(-1, 1, len(cells))]) for _ in base])
    v = _residual_basis(base, u)
    assert _near_pairs(base, v, cells) is not None
    trans = np.stack([np.eye(2)] * 3)
    co, g = _solve(base, v, cells // 2, transition=trans, cells=cells)
    rev, h = _solve(base[::-1], v[::-1], cells // 2, transition=trans, cells=cells)
    np.testing.assert_allclose(co, rev[::-1], atol=1e-9)
    assert g == pytest.approx(h)
    assert np.median(_scatter(_predict(base, v, co, g))) < np.median(_scatter(base))


def test_local_rejection_preserves_adaptive_result(observations, monkeypatch):
    import moonpalette.joint as joint

    cfg = Settings(auto_align=False, encoding="linear")
    jobs = [Processor(x) for x in observations]
    old = calibrate(jobs, [cfg, cfg], algorithm="adaptive")
    monkeypatch.setattr(joint, "_near_score", lambda *a, **kw: dict(count=0, passed=False))
    new = calibrate(jobs, [cfg, cfg])
    assert not new.diagnostics["local"]["accepted"]
    assert old.diagnostics["applied"] == new.diagnostics["applied"]
    np.testing.assert_array_equal(new.sites, old.sites)


def test_local_cannot_restore_rejected_second_pass(observations, monkeypatch):
    import moonpalette.joint as joint

    cfg = Settings(auto_align=False, encoding="linear")
    jobs = [Processor(x) for x in observations]
    baseline = calibrate(jobs, [cfg, cfg], algorithm="protected")
    original = joint._validate

    def reject(*args, **kwargs):
        report, ok = original(*args, **kwargs)
        report["refinement"]["passed"] = False
        report["local"]["passed"] = True
        return report, ok

    monkeypatch.setattr(joint, "_validate", reject)
    new = calibrate(jobs, [cfg, cfg])
    assert not new.diagnostics["local"]["accepted"]
    assert new.diagnostics["applied"] == baseline.diagnostics["applied"]
    np.testing.assert_array_equal(new.sites, baseline.sites)


def test_stratified_pairs_include_cross_brightness_neighbors():
    from moonpalette.joint import _near_pairs

    cells = np.repeat(np.arange(24), 16)
    levels = np.tile(np.repeat(np.arange(4), 4), 24)
    color = np.stack([cells * 0.002 + levels * 0.0005, levels * 0.001], axis=1)
    x = np.stack([color, color])
    design = np.zeros((2, len(cells), 5))
    design[:, :, 2] = levels
    design[:, :, 3:] = x
    dim = _near_pairs(x, design, cells)
    bands = _near_pairs(x, design, cells, stratified=True)
    assert np.max(abs(dim[1][:, :, 2])) == 0
    assert np.max(abs(bands[1][:, :, 2])) == 3
    np.testing.assert_allclose(bands[0], bands[1][:, :, 3:])
    assert _near_pairs(x * 0, design, cells, stratified=True) is None


def test_balanced_prior_symmetry_three_epochs():
    from moonpalette.joint import _residual_basis

    rng = np.random.default_rng(202609)
    cells = np.repeat(np.arange(50), 24)
    xy = rng.uniform(-0.65, 0.65, (50, 2))[cells]
    light = rng.uniform(-0.9, 0.6, len(cells))
    source = rng.normal(0, 0.035, (50, 2))[cells]
    base = source + np.array([-0.025, 0, 0.025])[:, None, None] * (xy**2 - 0.12)
    design = _residual_basis(base, np.stack([np.column_stack([xy, light])] * 3))
    trans = np.stack([np.eye(2)] * 3)
    prior, g = _solve(base, design, cells // 2, transition=trans)
    for order in [np.array([0, 1, 2]), np.array([2, 0, 1])]:
        t, h = _solve(
            base[order],
            design[order],
            cells // 2,
            transition=trans,
            cells=cells,
            spatial_prior=prior[order],
        )
        if order[0] == 0:
            target, g = t, h
        else:
            np.testing.assert_allclose(t, target[order], atol=1e-9)
            assert g == pytest.approx(h)
        assert np.median(_scatter(_predict(base[order], design[order], t, h))) < np.median(
            _scatter(base)
        )


def test_balanced_rejection_preserves_local(observations, monkeypatch):
    import moonpalette.joint as joint

    cfg = Settings(auto_align=False, encoding="linear")
    jobs = [Processor(x) for x in observations]
    old = calibrate(jobs, [cfg, cfg], algorithm="local")
    original = joint._near_score

    def reject(*args, **kwargs):
        if kwargs.get("stratified"):
            return dict(count=0, passed=False)
        return original(*args, **kwargs)

    monkeypatch.setattr(joint, "_near_score", reject)
    new = calibrate(jobs, [cfg, cfg], algorithm="balanced")
    assert new.diagnostics["algorithm"] == "balanced"
    assert not new.diagnostics["balanced"]["accepted"]
    assert new.diagnostics["applied"] == old.diagnostics["applied"]
    np.testing.assert_array_equal(new.sites, old.sites)


@pytest.mark.parametrize(
    "algorithm",
    [
        "interaction",
        "termwise",
        "mixture",
        "contrast",
        "prior",
        "regional",
        "material",
        "coverage",
        "components",
        "vector",
        "neighbors",
        "dualgraph",
        "modes",
        "response",
        "branches",
        "hybrid",
    ],
)
def test_interaction_without_time_matches_surface(observations, algorithm):
    jobs = [Processor(x) for x in observations]
    cfg = Settings(auto_align=False, encoding="linear")
    old = calibrate(jobs, [cfg, cfg], algorithm="surface")
    result = calibrate(jobs, [cfg, cfg], algorithm=algorithm)
    assert not result.diagnostics[algorithm]["solar_geometry"]
    assert not result.diagnostics[algorithm]["accepted"]
    assert result.diagnostics["applied"] == old.diagnostics["applied"]
    np.testing.assert_array_equal(result.sites, old.sites)


def test_studio_preview_matches_batch_and_single_exports(observations):
    import io
    import zipfile

    ws = JointWorkspace()
    parts = [encode(np.rint(x * 65535).astype("uint16"), "linear") for x in observations]
    manifest = json.dumps([dict(size=len(p)) for p in parts])
    cfg = Settings(auto_align=False, saturation=6, stretch=True)

    def fit(name):
        return ws.run(
            "/joint/fit",
            None,
            cfg,
            b"".join(parts),
            {"algorithm": [name], "studio": ["1"]},
            manifest,
        )

    for key in ("mixture", "contrast", "modes"):
        with pytest.raises(ValueError):
            fit(key)
    result = json.loads(fit("surface"))
    assert len(result["photos"]) == 2
    assert result["joint"]["algorithm"] == "surface"
    token = result["token"]
    fitted = ws.result
    adjusted = replace(
        cfg, strength=0.87, saturation=4.8, stretch=False, sigma=3.5, palette="copper"
    )

    def run(route, **query):
        return ws.run("/joint/" + route, token, adjusted, b"", {"studio": ["1"], **query}, "")

    preview = json.loads(run("preview"))
    assert preview["photos"][0]["after"] != result["photos"][0]["after"]
    report = json.loads(run("report"))
    archive = zipfile.ZipFile(io.BytesIO(run("archive", fmt=["linear"])))
    assert len(archive.namelist()) == 2
    for i, name in enumerate(archive.namelist()):
        opts = preview["photos"][i]["report"]["settings"]
        assert opts == report["observations"][i]["output"]["settings"]
        assert opts["strength"] == adjusted.strength and opts["sigma"] == adjusted.sigma
        rgb = read(run("export", index=[str(i)], fmt=["linear"]))
        np.testing.assert_array_equal(rgb, read(archive.read(name)))
        np.testing.assert_array_equal(rgb, fitted.calibrated[i].render(Settings(**opts)))
    assert ws.result is fitted
    with pytest.raises(ValueError):
        ws.run("/joint/archive", "expired", cfg, b"", {}, "")
