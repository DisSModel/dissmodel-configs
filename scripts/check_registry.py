#!/usr/bin/env python3
"""
Check every spec in models/ and every official cube in cubes/ before they reach the platform.

    python3 scripts/check_registry.py            # structure only (CI)
    python3 scripts/check_registry.py --install  # also pip install and import

Structure: the file parses, [model] has the registry keys, name == class
== file name, package names one version (``dist==X`` or a git URL pinned
to a 40-hex commit) and ``dissmodel`` is a valid version range.

An optional top-level ``[input]`` table names the official cube a model
reads (``cube = "<name>"``, a folder of cubes/) and may declare the
``values_sha256`` it expects; both must agree with cubes/<name>/cube.toml.

Cubes: ``cubes/<name>/`` holds ``cube.toml`` (metadata, see the README),
``pipeline.toml`` and optionally ``sources.toml``, the DisSCube files the
platform builds. ``[cube].name`` is the folder name; every ``type =
"file"`` source must be downloaded (``url``) and declare its ``sha256``,
so the cube never depends on a file of one server.

Steps: ``steps/<name>/step.toml`` (see the README) pins every file of a
step by SHA-256; a file with ``url`` must be on a host of
``allowed_domains.toml``, one without must be in the step's folder and
match its sha256. Pipelines: ``pipelines/<name>/pipeline.toml`` may only
name official cubes, registered steps and a registered model (or a spec
beside it), and its connections must point to earlier outputs.

``--validate`` also runs ``disscube validate`` on every cube's files (no
download), and ``--fetch-steps`` downloads every step file and checks its
SHA-256.

``--install`` installs each package into the current environment with
``--no-deps`` and checks that ``executor_module`` imports and registers
``name``. Use it in a throwaway virtualenv that already has dissmodel.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import pkgutil
import re
import subprocess
import sys
import tomllib
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

REQUIRED = ("executor_module", "name", "class", "description", "package", "dissmodel")
COMMIT = re.compile(r"^[0-9a-f]{40}$")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
CUBE_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
CUBE_REQUIRED = ("name", "title", "description", "variables")
STEP_REQUIRED = ("name", "title", "entry", "args")
PLACEHOLDER = re.compile(r"\{(in|out):([A-Za-z0-9_]+)\}")
REF = re.compile(r"^(cube|[a-z0-9][a-z0-9_-]{0,63}\.[A-Za-z0-9_]+)$")


def allowed_hosts(root: Path) -> set[str] | None:
    path = root / "allowed_domains.toml"
    if not path.exists():
        return None
    return {str(h).lower() for h in tomllib.loads(path.read_text(encoding="utf-8")).get("hosts", [])}


def _host_problem(label: str, url: str, hosts: set[str] | None) -> list[str]:
    parsed = urlparse(str(url))
    if parsed.scheme != "https":
        return [f"{label}: {url} is not https"]
    if hosts is not None and (parsed.hostname or "").lower() not in hosts:
        return [f"{label}: host {parsed.hostname} is not in allowed_domains.toml"]
    return []
EXACT = re.compile(r"^[A-Za-z0-9_.\-\[\]]+==[0-9][A-Za-z0-9.\-+]*$")


def package_is_pinned(package: str) -> bool:
    if package.startswith("git+"):
        return "@" in package and bool(COMMIT.match(package.rsplit("@", 1)[1]))
    return bool(EXACT.match(package))


def check_spec(path: Path, cubes: dict[str, dict] | None = None, check_file_name: bool = True) -> list[str]:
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
    if check_file_name and name and name != path.stem:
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

    problems += check_input(spec.get("input"), cubes)
    return problems


def check_input(table, cubes: dict[str, dict] | None) -> list[str]:
    """The optional ``[input]`` table of a model spec."""
    if table is None:
        return []
    if not isinstance(table, dict):
        return ["[input] must be a table"]
    problems: list[str] = []
    name = table.get("cube")
    if not name:
        return ["[input].cube is missing"]
    expected = table.get("values_sha256")
    if expected is not None and not HEX64.match(str(expected)):
        problems.append("[input].values_sha256 is not 64 lowercase hex digits")
    if cubes is not None:
        cube = cubes.get(name)
        if cube is None:
            problems.append(f"[input].cube '{name}' is not a folder of cubes/")
        elif expected and cube.get("values_sha256") and expected != cube["values_sha256"]:
            problems.append(f"[input].values_sha256 differs from cubes/{name}/cube.toml")
    return problems


# ── Official cubes ────────────────────────────────────────────────────────────

def cube_id(folder: Path) -> str:
    """The platform's cube id: SHA-256 of pipeline.toml, a zero byte and sources.toml (or nothing)."""
    h = hashlib.sha256()
    h.update((folder / "pipeline.toml").read_bytes())
    h.update(b"\0")
    sources = folder / "sources.toml"
    h.update(sources.read_bytes() if sources.exists() else b"")
    return h.hexdigest()


def _check_sources(label: str, text: str, hosts: set[str] | None = None) -> list[str]:
    problems: list[str] = []
    for source in tomllib.loads(text).get("source", []):
        sid = source.get("id")
        if source.get("url"):
            problems += _host_problem(f"{label}: source '{sid}'", source["url"], hosts)
        if source.get("type") != "file":
            continue
        if not source.get("url"):
            problems.append(f"{label}: source '{sid}' reads a file of the server; give it a url and sha256")
        elif not HEX64.match(str(source.get("sha256", ""))):
            problems.append(f"{label}: source '{sid}' has a url but no sha256")
    return problems


def check_cube(folder: Path, hosts: set[str] | None = None) -> tuple[list[str], dict]:
    """Problems of one official cube folder, and its [cube] table."""
    meta_path = folder / "cube.toml"
    if not meta_path.exists():
        return ["cube.toml is missing"], {}
    try:
        meta = tomllib.loads(meta_path.read_text(encoding="utf-8")).get("cube")
    except tomllib.TOMLDecodeError as exc:
        return [f"cube.toml does not parse: {exc}"], {}
    if not isinstance(meta, dict):
        return ["cube.toml has no [cube] table"], {}

    problems = [f"[cube].{key} is missing" for key in CUBE_REQUIRED if not meta.get(key)]
    if not CUBE_NAME.match(folder.name):
        problems.append(f"folder name '{folder.name}' must be lowercase letters, digits, '_' or '-'")
    if meta.get("name") and meta["name"] != folder.name:
        problems.append(f"[cube].name '{meta['name']}' differs from the folder name '{folder.name}'")
    vsha = meta.get("values_sha256")
    if vsha is not None and not HEX64.match(str(vsha)):
        problems.append("[cube].values_sha256 is not 64 lowercase hex digits")
    variables = meta.get("variables") or []
    if not isinstance(variables, list) or not all(isinstance(v, str) and v for v in variables):
        problems.append("[cube].variables must be a list of band names")

    for fname, required in (("pipeline.toml", True), ("sources.toml", False)):
        path = folder / fname
        if not path.exists():
            if required:
                problems.append(f"{fname} is missing")
            continue
        raw = path.read_bytes()
        if b"\r" in raw:
            problems.append(f"{fname} has CR line endings; the cube id would differ between checkouts")
        try:
            text = raw.decode("utf-8")
            tomllib.loads(text)
        except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            problems.append(f"{fname} does not parse: {exc}")
            continue
        problems += _check_sources(fname, text, hosts)

    if not problems and variables:
        targets = [d.get("target") for d in tomllib.loads((folder / "pipeline.toml").read_text(encoding="utf-8"))
                   .get("derive", [])]
        missing = [v for v in variables if v not in targets]
        if missing:
            problems.append(f"[cube].variables {missing} are not derived by pipeline.toml")
    return problems, meta


def validate_cube(folder: Path) -> list[str]:
    """``disscube validate`` on the cube's files: checks them without downloading anything."""
    problems = []
    for fname in ("sources.toml", "pipeline.toml"):
        path = folder / fname
        if not path.exists():
            continue
        proc = subprocess.run([sys.executable, "-m", "disscube.cli", "validate", str(path)],
                              capture_output=True, text=True, check=False)
        if proc.returncode:
            tail = (proc.stdout + proc.stderr).strip().splitlines()[-1:]
            problems.append(f"disscube validate {fname}: {' '.join(tail)}")
    return problems


# ── Steps ─────────────────────────────────────────────────────────────────────

def check_step(folder: Path, hosts: set[str] | None = None, fetch: bool = False) -> tuple[list[str], dict]:
    path = folder / "step.toml"
    if not path.exists():
        return ["step.toml is missing"], {}
    try:
        step = tomllib.loads(path.read_text(encoding="utf-8")).get("step")
    except tomllib.TOMLDecodeError as exc:
        return [f"step.toml does not parse: {exc}"], {}
    if not isinstance(step, dict):
        return ["step.toml has no [step] table"], {}
    problems = [f"[step].{k} is missing" for k in STEP_REQUIRED if not step.get(k)]
    if step.get("name") and step["name"] != folder.name:
        problems.append(f"[step].name '{step['name']}' differs from the folder name '{folder.name}'")
    files = step.get("file") or []
    if not files:
        problems.append("no [[step.file]]")
    paths = []
    for f in files:
        fpath = str(f.get("path", ""))
        parts = Path(fpath).parts
        if not fpath or Path(fpath).is_absolute() or ".." in parts or "\\" in fpath:
            problems.append(f"file {fpath!r}: path must be relative and stay inside the run folder")
        paths.append(fpath)
        sha = str(f.get("sha256", ""))
        if not HEX64.match(sha):
            problems.append(f"file {fpath!r}: sha256 must be 64 lowercase hex digits")
            continue
        if f.get("url"):
            problems += _host_problem(f"file {fpath!r}", f["url"], hosts)
            if fetch and not problems:
                with urllib.request.urlopen(f["url"], timeout=120) as resp:  # nosec B310
                    got = hashlib.sha256(resp.read()).hexdigest()
                if got != sha:
                    problems.append(f"file {fpath!r}: downloaded sha256 {got[:12]}, pinned {sha[:12]}")
        else:
            local = folder / fpath
            if not local.is_file():
                problems.append(f"file {fpath!r}: no url and not in the step's folder")
            elif hashlib.sha256(local.read_bytes()).hexdigest() != sha:
                problems.append(f"file {fpath!r}: does not match its sha256")
    if step.get("entry") and step["entry"] not in paths:
        problems.append(f"[step].entry {step['entry']!r} is not one of the [[step.file]]")
    for kind, ref in PLACEHOLDER.findall(" ".join(map(str, step.get("args") or []))):
        table = step.get("inputs" if kind == "in" else "outputs") or {}
        if ref not in table:
            problems.append(f"args use {{{kind}:{ref}}}, which [step.{kind}puts] does not declare")
    if not step.get("origin"):
        problems.append("[step.origin] is missing: repository and tag (or package and version) the files come from")
    return problems, step


# ── Pipelines ─────────────────────────────────────────────────────────────────

def check_pipeline(folder: Path, cubes: dict[str, dict], steps: dict[str, dict], models: set[str]) -> list[str]:
    path = folder / "pipeline.toml"
    try:
        doc = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        return [f"pipeline.toml does not parse: {exc}"]
    problems: list[str] = []
    meta = doc.get("pipeline") or {}
    if meta.get("name") != folder.name:
        problems.append(f"[pipeline].name {meta.get('name')!r} differs from the folder name '{folder.name}'")
    if not meta.get("title"):
        problems.append("[pipeline].title is missing")
    problems += check_input(doc.get("input"), cubes)

    available = {"cube"}
    for raw in doc.get("step") or []:
        sid, use = raw.get("id"), raw.get("use")
        if not sid or not CUBE_NAME.match(str(sid)) or sid in ("cube", "model"):
            problems.append(f"step id {sid!r} is not valid")
            continue
        step = steps.get(str(use))
        if step is None:
            problems.append(f"step {sid}: '{use}' is not a folder of steps/")
            continue
        declared = set(step.get("inputs") or {})
        given = dict(raw.get("inputs") or {})
        if set(given) != declared:
            problems.append(f"step {sid}: inputs {sorted(given)}, '{use}' takes {sorted(declared)}")
        for k, ref in given.items():
            if ref not in available:
                problems.append(f"step {sid}: input {k} = {ref!r} is not the cube or an earlier output")
        available |= {f"{sid}.{o}" for o in step.get("outputs") or {}}

    model = doc.get("model") or {}
    if bool(model.get("name")) == bool(model.get("spec")):
        problems.append("[model] needs name (models/) or spec (a file beside the pipeline), one of them")
    elif model.get("name") and model["name"] not in models:
        problems.append(f"[model].name '{model['name']}' is not in models/")
    elif model.get("spec"):
        spec_path = folder / str(model["spec"])
        if spec_path.parent != folder or not spec_path.is_file():
            problems.append(f"[model].spec {model['spec']!r} is not a file beside pipeline.toml")
        else:
            problems += [f"{spec_path.name}: {p}" for p in check_spec(spec_path, cubes, check_file_name=False)]
    for key, ref in [("input", model.get("input", "cube"))] + list((model.get("files") or {}).items()):
        if ref not in available:
            problems.append(f"[model] {key} = {ref!r} is not the cube or a step's output")
    for key, value in (doc.get("expected") or {}).items():
        if key == "cube" or (key != "model" and key not in available):
            problems.append(f"[expected] {key!r} is not a step's output or model")
        if not HEX64.match(str(value)):
            problems.append(f"[expected] {key}: not a SHA-256")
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
    root = Path(__file__).resolve().parent.parent
    parser.add_argument("--models", type=Path, default=root / "models")
    parser.add_argument("--root", type=Path, default=root, help="registry root (cubes/, steps/, pipelines/)")
    parser.add_argument("--validate", action="store_true", help="run disscube validate on every cube")
    parser.add_argument("--fetch-steps", action="store_true", help="download every step file and check it")
    args = parser.parse_args(argv)
    if args.root != root and args.models == root / "models":
        args.models = args.root / "models"
    hosts = allowed_hosts(args.root)

    def folders(name: str) -> list[Path]:
        base = args.root / name
        return sorted(p for p in base.iterdir() if p.is_dir() and not p.name.startswith((".", "_"))) \
            if base.exists() else []

    failed = 0
    cubes: dict[str, dict] = {}
    for folder in folders("cubes"):
        problems, meta = check_cube(folder, hosts)
        if not problems and args.validate:
            problems = validate_cube(folder)
        cubes[folder.name] = meta
        status = "ok" if not problems else "FAIL"
        cid = cube_id(folder) if (folder / "pipeline.toml").exists() else "-"
        print(f"{status:4}  cubes/{folder.name}  (cube id {cid[:12]})")
        for p in problems:
            print(f"      - {p}")
        failed += bool(problems)

    steps: dict[str, dict] = {}
    for folder in folders("steps"):
        problems, step = check_step(folder, hosts, args.fetch_steps)
        steps[folder.name] = step
        print(f"{'ok' if not problems else 'FAIL':4}  steps/{folder.name}")
        for p in problems:
            print(f"      - {p}")
        failed += bool(problems)

    models = {p.stem for p in args.models.glob("*.toml")}
    for folder in folders("pipelines"):
        problems = check_pipeline(folder, cubes, steps, models)
        print(f"{'ok' if not problems else 'FAIL':4}  pipelines/{folder.name}")
        for p in problems:
            print(f"      - {p}")
        failed += bool(problems)

    for path in sorted(args.models.glob("*.toml")):
        problems = check_spec(path, cubes)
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
