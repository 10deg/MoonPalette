"""The offline desktop regression owns only its temporary observation inputs."""

import io
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile

from native import check_workspace as check
from tools import stress_observations as stress


def test_heavy_inputs_keep_geometry_and_profile(monkeypatch):
    rgb = np.full((160, 192, 3), 0.25, dtype="f")
    pose = {"transform": [[1, 0, 47.75], [0, 1, 39.75]], "radius_px": 76}
    job = SimpleNamespace(
        prepare_auto=lambda cfg: cfg,
        report=lambda cfg: {"pose": pose},
        source=SimpleNamespace(scale=0.5),
    )
    monkeypatch.setattr(stress, "observation_source", lambda p: (job, rgb, b"fixture ICC"))
    source = Path("sample.tif")
    [(name, data)] = stress.heavy_inputs(source, ["multiple"])
    assert name == "sample-multiple-2.tif"
    reference = stress.Observation(rgb, (96, 80), 76, 21).generate("multiple", True)
    assert data == stress.serialize(reference.image, b"fixture ICC")
    with tifffile.TiffFile(io.BytesIO(data)) as tif:
        assert tif.pages[0].dtype == np.uint16
        assert tif.pages[0].tags[34675].value == b"fixture ICC"


@pytest.fixture
def tiny_inputs(monkeypatch, tmp_path):
    def generate(source, cases):
        for kind in cases:
            yield f"{source.stem}-{kind}-2.tif", kind.encode()

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(check, "heavy_inputs", generate)
    return tmp_path / "inputs"


def test_only_owned_files_are_removed(tiny_inputs):
    with check.temporary_inputs(tiny_inputs) as folder:
        assert len(list(folder.glob("*.tif"))) == len(check.CASES) == 29
        sentinel = folder / "unrelated.tif"
        sentinel.write_bytes(b"keep")
        with pytest.raises(FileExistsError), check.temporary_inputs(folder):
            pytest.fail("must reject an existing directory")
    assert list(folder.iterdir()) == [sentinel]
    assert sentinel.read_bytes() == b"keep"


def test_generation_failure_cleans_partial_set(tmp_path, monkeypatch):
    def interrupted(source, cases):
        yield "multiple.tif", b"first"
        raise OSError("disk full")

    monkeypatch.setattr(check, "heavy_inputs", interrupted)
    with pytest.raises(OSError, match="disk full"), check.temporary_inputs(tmp_path / "cases"):
        pytest.fail("must not launch with incomplete inputs")
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("keep", [True, False])
@pytest.mark.parametrize("fail", [True, False])
def test_runner_cleans_inputs_on_exit(tiny_inputs, monkeypatch, keep, fail):
    def run(cmd, **kwargs):
        if cmd[1] == "--cases":
            assert len(list(cmd[2].glob("*.tif"))) == 29
            (cmd[3] / "cases.csv").write_text("diagnostics")
            if fail:
                raise subprocess.CalledProcessError(1, cmd)

    def verify(root, inputs):
        assert check.samples(inputs)["discs"].read_bytes() == b"multiple"
        assert (root / "stress/cases.csv").is_file()
        assert not list(root.glob("bands-*"))

    def check_bands(folder, command):
        assert command == ["desktop"]
        (folder / "IR.tif").write_bytes(b"temporary band")

    monkeypatch.setattr(check, "prepare", lambda root, inputs: None)
    monkeypatch.setattr(check, "check_bands", check_bands)
    monkeypatch.setattr(check, "verify", verify)
    monkeypatch.setattr(check.subprocess, "run", run)
    args = ["report"] if keep else []
    monkeypatch.setattr(sys, "argv", ["workspace", *args, "--run", "desktop"])
    if fail:
        with pytest.raises(subprocess.CalledProcessError):
            check.main()
    else:
        check.main()
    assert not list(Path.cwd().rglob("*.tif"))
    assert Path("report/stress/cases.csv").is_file() == keep
    assert not list(Path.cwd().rglob("workspace-*"))


def test_legacy_command_gets_inputs_and_exit_code(tiny_inputs, monkeypatch):
    command = (
        "from pathlib import Path; import sys; sys.exit(7 if Path(sys.argv[1]).exists() else 8)"
    )
    path = str(check.samples(check.LEGACY_INPUTS)["discs"])
    monkeypatch.setattr(
        sys, "argv", ["workspace", "--with-inputs", sys.executable, "-c", command, path]
    )
    with pytest.raises(SystemExit) as result:
        check.main()
    assert result.value.code == 7
    assert not check.LEGACY_INPUTS.exists()
