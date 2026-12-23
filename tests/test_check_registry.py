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
