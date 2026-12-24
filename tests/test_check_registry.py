import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import check_registry as cr  # noqa: E402


def test_pinned_forms():
    assert cr.package_is_pinned("disslucc==0.6.0")
    assert cr.package_is_pinned("git+https://github.com/o/r@" + "a" * 40)
    for loose in ("disslucc", "disslucc>=0.6", "git+https://github.com/o/r@main",
                  "git+https://github.com/o/r", "git+https://github.com/o/r@v0.5.0", "/src/pkg"):
        assert not cr.package_is_pinned(loose), loose


def _spec(tmp_path, name, body):
    p = tmp_path / f"{name}.toml"
    p.write_text(body)
    return p


GOOD = '''[model]
executor_module = "m"
name = "x"
class = "x"
description = "d"
package = "pkg==1.0"
dissmodel = ">=0.6.0,<0.8.0"
'''


def test_good_spec(tmp_path):
    assert cr.check_spec(_spec(tmp_path, "x", GOOD)) == []


def test_branch_and_name_mismatch_are_reported(tmp_path):
    bad = GOOD.replace('"pkg==1.0"', '"git+https://github.com/o/r@main"')
    problems = cr.check_spec(_spec(tmp_path, "other", bad))
    assert any("not pinned" in p for p in problems)
    assert any("file name" in p for p in problems)


def test_registry_is_clean():
    assert cr.main([]) == 0


# ── Official cubes, steps and pipelines ───────────────────────────────────────

HOSTS = {"zenodo.org"}
PIPE = 'schema = 1\nname = "x"\n[[source]]\nid = "s"\ntype = "file"\npath = "a.nc"\n' \
       'url = "https://zenodo.org/a.nc"\nsha256 = "' + "a" * 64 + '"\n' \
       '[[derive]]\ntarget = "forest"\nsource = "s"\noperator = "mean"\n'


def _cube(tmp_path, pipeline=PIPE, extra=""):
    folder = tmp_path / "cubes" / "demo"
    folder.mkdir(parents=True)
    (folder / "pipeline.toml").write_text(pipeline)
    (folder / "cube.toml").write_text('[cube]\nname = "demo"\ntitle = "t"\ndescription = "d"\n'
                                      'variables = ["forest"]\n' + extra)
    return folder


def test_good_cube_and_its_id(tmp_path):
    folder = _cube(tmp_path)
    assert cr.check_cube(folder, HOSTS)[0] == []
    import hashlib
    assert cr.cube_id(folder) == hashlib.sha256(PIPE.encode() + b"\0").hexdigest()


def test_cube_problems(tmp_path):
    folder = _cube(tmp_path, PIPE.replace("zenodo.org", "example.com").replace('sha256 = "' + "a" * 64 + '"\n', ""),
                   'values_sha256 = "short"\n')
    problems = cr.check_cube(folder, HOSTS)[0]
    assert any("not in allowed_domains" in p for p in problems)
    assert any("no sha256" in p for p in problems)
    assert any("values_sha256" in p for p in problems)
    local = tmp_path / "other"
    folder2 = _cube(local, PIPE.replace('url = "https://zenodo.org/a.nc"\n', ""))
    assert any("file of the server" in p for p in cr.check_cube(folder2, HOSTS)[0])


def test_step_and_pipeline(tmp_path):
    import hashlib

    step = tmp_path / "steps" / "copy"
    step.mkdir(parents=True)
    (step / "run.py").write_text("print(1)\n")
    sha = hashlib.sha256(b"print(1)\n").hexdigest()
    (step / "step.toml").write_text(
        '[step]\nname = "copy"\ntitle = "t"\nentry = "run.py"\nargs = ["{in:src}", "{out:dst}"]\n'
        '[step.inputs]\nsrc = "x"\n[step.outputs]\ndst = "d.tif"\n'
        f'[[step.file]]\npath = "run.py"\nsha256 = "{sha}"\n[step.origin]\nrepository = "r"\n')
    problems, meta = cr.check_step(step, HOSTS)
    assert problems == []
    (step / "run.py").write_text("print(2)\n")
    assert any("does not match" in p for p in cr.check_step(step, HOSTS)[0])

    pipe = tmp_path / "pipelines" / "p"
    pipe.mkdir(parents=True)
    body = ('[pipeline]\nname = "p"\ntitle = "t"\n[input]\ncube = "demo"\n'
            '[[step]]\nid = "a"\nuse = "copy"\n[step.inputs]\nsrc = "cube"\n'
            '[model]\nname = "m"\ninput = "a.dst"\n')
    (pipe / "pipeline.toml").write_text(body)
    cubes, steps = {"demo": {}}, {"copy": meta}
    assert cr.check_pipeline(pipe, cubes, steps, {"m"}) == []
    (pipe / "pipeline.toml").write_text(body.replace('input = "a.dst"', 'input = "b.dst"')
                                        .replace('cube = "demo"', 'cube = "nope"'))
    problems = cr.check_pipeline(pipe, cubes, steps, {"m"})
    assert any("not a folder of cubes" in p for p in problems)
    assert any("'b.dst'" in p for p in problems)


def test_model_input_must_agree_with_the_cube():
    cubes = {"demo": {"values_sha256": "a" * 64}}
    assert cr.check_input({"cube": "demo", "values_sha256": "a" * 64}, cubes) == []
    assert any("differs" in p for p in cr.check_input({"cube": "demo", "values_sha256": "b" * 64}, cubes))
    assert any("not a folder" in p for p in cr.check_input({"cube": "x"}, cubes))
