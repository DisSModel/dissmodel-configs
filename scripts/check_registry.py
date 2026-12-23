#!/usr/bin/env python3
"""
Check every spec in models/ before it reaches the platform.

    python3 scripts/check_registry.py            # structure only (CI)
    python3 scripts/check_registry.py --install  # also pip install and import

Structure: the file parses, [model] has the registry keys, name == class
== file name, package names one version (``dist==X`` or a git URL pinned
to a 40-hex commit) and ``dissmodel`` is a valid version range.

``--install`` installs each package into the current environment with
``--no-deps`` and checks that ``executor_module`` imports and registers
``name``. Use it in a throwaway virtualenv that already has dissmodel.
"""
from __future__ import annotations

import argparse
import importlib
import pkgutil
import re
import subprocess
import sys
import tomllib
from pathlib import Path

REQUIRED = ("executor_module", "name", "class", "description", "package", "dissmodel")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
EXACT = re.compile(r"^[A-Za-z0-9_.\-\[\]]+==[0-9][A-Za-z0-9.\-+]*$")


def package_is_pinned(package: str) -> bool:
    if package.startswith("git+"):
        return "@" in package and bool(COMMIT.match(package.rsplit("@", 1)[1]))
    return bool(EXACT.match(package))


def check_spec(path: Path) -> list[str]:
    problems: list[str] = []
    try:
        spec = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        return [f"does not parse: {exc}"]

    model = spec.get("model")
    if not isinstance(model, dict):
        return ["no [model] table"]

    for key in REQUIRED:
        if not model.get(key):
            problems.append(f"[model].{key} is missing")

    name = model.get("name")
    if name and model.get("class") and model["class"] != name:
        problems.append(f"class '{model['class']}' differs from name '{name}'")
    if name and name != path.stem:
        problems.append(f"file name '{path.stem}' differs from name '{name}' (clients send the file name)")

    package = model.get("package")
    if package and not package_is_pinned(package):
        problems.append(f"package '{package}' is not pinned to one version (dist==X or git+...@<40-hex commit>)")

    required = model.get("dissmodel")
    if required:
        try:
            from packaging.specifiers import SpecifierSet
            SpecifierSet(required)
        except ImportError:
            pass
        except Exception as exc:  # noqa: BLE001
            problems.append(f"dissmodel '{required}' is not a version range: {exc}")
    return problems


def import_executors(module_name: str) -> None:
    mod = importlib.import_module(module_name)
    for info in pkgutil.iter_modules(getattr(mod, "__path__", [])):
        if not info.name.startswith("_"):
            importlib.import_module(f"{module_name}.{info.name}")


def check_install(path: Path) -> list[str]:
    model = tomllib.loads(path.read_text(encoding="utf-8"))["model"]
    cmd = [sys.executable, "-m", "pip", "install", "--quiet", "--no-deps", model["package"]]
    if subprocess.run(cmd, check=False).returncode != 0:
        return [f"pip could not install '{model['package']}'"]
    try:
        import_executors(model["executor_module"])
        from dissmodel.executor.registry import ExecutorRegistry
        ExecutorRegistry.get(model["name"])
    except Exception as exc:  # noqa: BLE001
        return [f"executor '{model['name']}' not available after install: {exc}"]
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--install", action="store_true")
    parser.add_argument("--models", type=Path, default=Path(__file__).resolve().parent.parent / "models")
    args = parser.parse_args(argv)

    failed = 0
    for path in sorted(args.models.glob("*.toml")):
        problems = check_spec(path)
        if not problems and args.install:
            problems = check_install(path)
        status = "ok" if not problems else "FAIL"
        print(f"{status:4}  {path.name}")
        for p in problems:
            print(f"      - {p}")
        failed += bool(problems)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
