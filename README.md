# dissmodel-configs

Registry of what a [dissmodel-platform](https://github.com/DisSModel/dissmodel-platform)
server may run: model specs, official cubes, registered steps and
pipelines. A file merged here is available on the servers that follow
this repository; nothing enters a server except through a pull request.

| Folder | What it holds |
|---|---|
| `models/` | model specs, one TOML per executor |
| `cubes/<name>/` | official cubes: DisSCube recipes the server builds by itself |
| `steps/<name>/` | registered steps: scripts, pinned by SHA-256, that prepare files between cube and model |
| `pipelines/<name>/` | registered pipelines: cube, steps and model in one file |
| `allowed_domains.toml` | hosts that cube sources and step files may be downloaded from |

## One fork per institution

There is no single DisSModel server: each institution runs its own, and
each server follows its own registry. **This repository is the model to
start from**: the layout, the checker (`scripts/check_registry.py`), its CI
and a few examples. An institution forks it and points its server to the
fork in the platform's `.env`:

```bash
CONFIGS_REPO=https://github.com/<your organization>/dissmodel-configs.git
CONFIGS_BRANCH=main
```

A fork keeps receiving the changes of the layout and of the checker from
here, and a recipe or step that serves other institutions can come back
by pull request. A cube's id is the SHA-256 of its recipe, so the same
recipe gives the same cube on every server.

## Asking for something

Open a pull request to your institution's fork:

1. **Checks (CI).** `python3 scripts/check_registry.py --validate --fetch-steps`:
   structure and names; packages pinned to one version; `disscube validate`
   on every recipe (downloads nothing); a SHA-256 for every downloaded source
   and step file; every host in `allowed_domains.toml`; step files that
   match their SHA-256; pipelines whose connections point to earlier outputs.
2. **Review.** Whoever runs the server looks at size, sources and use, and merges.
3. **Effect.** The server's `configs-sync` pulls the merge. Models, steps and
   pipelines apply to the next request; the cube worker builds new official
   cubes by itself.

The merge is the authorization, and the pull request stays as the record
of who asked for what and why.

---

## Purpose

`dissmodel-configs` decouples model parameterization from both the
executor packages and the platform itself. The platform reads each TOML
at experiment submission time, resolves the executor class from the
registered Python package, and injects the spec into the experiment
record.

---

## TOML structure

Every entry follows this structure (see `models/lucc_continuous.toml`):

```toml
[model]
# ── Registry metadata ────────────────────────────────────────────────
executor_module = "<python.module.path>"   # module that exports the executor
name            = "<executor_name>"        # must match ModelExecutor.name exactly
class           = "<executor_name>"        # same value as name (platform convention)
description     = "..."
package         = "<dist>==<version>"      # or git+https://...@<40-hex commit>
dissmodel       = ">=0.6.0,<0.8.0"         # dissmodel versions the model was written for

# ── Model-level config (record.resolved_spec["model"]) ───────────────
# land_use_types, cell_area, transition_matrix, [[model.potential_data]], …

[model.parameters]
# Runtime parameters (record.parameters): n_steps, resolution, …
```

The platform merges every key of `[model]` that is not registry metadata,
then `[model.parameters]`, then the job's own parameters, into
`record.parameters` (in that order of precedence).

### `package` must name one version

`package` must be either an exact PyPI release (`disslucc==0.6.0`) or a
git URL pinned to a full 40-character commit
(`git+https://github.com/<org>/<repo>@<commit>`). A branch (`@main`), a
tag-less URL or a version range is refused by `scripts/check_registry.py`
and by CI: the experiment record has to say which code ran, and a branch
can move or disappear (`paused/brmangue_raster.toml` points to a branch
that was deleted, and its install fails).

---

## File naming convention

```
<model_name>.toml
```

The file name (without `.toml`) is the `model_name` that clients send to
`POST /submit_job`, and it is the executor's `name`. The executors of
DisSLUCC 0.6.0 read vector and raster inputs alike, so the old
`_raster` / `_vector` suffix is no longer used for them.

---

## `name` / `class` convention

The `name` field **must match the `name` class attribute** of the
`ModelExecutor` subclass — not the Python class name.

```python
# disslucc_continuous/executors/clue_like_raster_executor.py
class LUCCRasterExecutor(ModelExecutor):
    name = "lucc_raster"          # ← this goes in the TOML
```

```toml
# lucc_continuous_raster.toml
[model]
name  = "lucc_raster"            # ← must match exactly
class = "lucc_raster"
```

The executor registry in each package (`EXECUTOR_REGISTRY` or
`[project.entry-points."dissmodel.executors"]` in `pyproject.toml`)
is the authoritative source. Always confirm the name from the source
code, never from documentation.

---

## Version compatibility

`dissmodel` 0.6.0 made `end_time` inclusive (TerraME-style), so every
entry declares a lower bound of 0.6.0. The platform runs `dissmodel`
0.7.0, which keeps that behaviour; entries declare `<0.8.0` as the upper
bound. A job whose spec does not accept the installed `dissmodel` still
runs, with a warning in its record.

---

## How to add an executor

1. Implement `ModelExecutor` in your package, set a unique `name`
   attribute, and register it via `[project.entry-points."dissmodel.executors"]`
   in `pyproject.toml`.
2. Fork this repository and create `models/<model>_<substrate>.toml`
   following the structure above.
3. Confirm the `name` value from the source code (`executor/__init__.py`
   or the class attribute directly).
4. Pin `package` to one version (see above) and declare the `dissmodel`
   range the executor was written for.
5. Run `python3 scripts/check_registry.py` (CI runs it too).
6. Open a PR. Merge = available on the platform.

---

## Current registry state

| File (`model_name`) | Executor `name` | Input | Source package |
|---|---|---|---|
| `lucc_continuous.toml` | `lucc_continuous` | Vector or GeoTIFF | `disslucc==0.6.0` (LuccME Lab 1, csAC) |
| `lucc_discrete.toml` | `lucc_discrete` | Vector or GeoTIFF | `disslucc==0.6.0` (cs_moju) |
| `lucc_continuous_saturation.toml` | `lucc_continuous_saturation` | GeoTIFF with named bands | `disslucc==0.6.0` (LuccME lab03) |

The three LUCC specs are copies of `examples/dissmodel-configs/` in
DisSLUCC v0.6.0 with `package` pinned. They replace the entries for
`disslucc-continuous` and `disslucc-discrete` (`lucc_raster`,
`lucc_vector`, `clue_s_vector`), packages that DisSLUCC superseded.

### Paused

`paused/brmangue_raster.toml` is kept as it was but out of `models/`, so
the platform does not list it: its `package` points to a branch of
brmangue-dissmodel that no longer exists, and the BR-MANGUE work is
paused while the BR-MANGUE Studio is developed. To bring it back, pin
`package` to a commit, check the parameter names against the package
and move the file back to `models/`.

## Official cubes

```
cubes/<name>/
    cube.toml       [cube]: name (= folder), title, description, variables,
                    values_sha256, disscube, license, [cube.origin]
    pipeline.toml   the DisSCube pipeline file
    sources.toml    the file that only catalogs sources (optional)
```

`values_sha256` is the content the recipe must give (grid, band names and
pixel values, as the platform computes it). Build the cube once, read the
value from `GET /cubes/<id>` or the cube's `manifest.json`, and put it here:
a build with other content is then refused. Every `type = "file"` source
must have `url` and `sha256`: an official cube never depends on a file of
one server. Keep the two DisSCube files byte-for-byte as their origin has
them (`.gitattributes` marks them `-text`): any change makes a new cube.

| Cube | Origin | values_sha256 |
|---|---|---|
| `br_10km` | LambdaGeo/open-lucc-workflow v1.2.0 (`render_pipeline.py --name br_10km`, `pipeline/grid/sources.toml`) | `e7025a9a…` |

## Registered steps

```toml
[step]
name     = "<folder name>"
title    = "..."
entry    = "scripts/x.py"                 # run as: python -E -s <entry> <args>
args     = ["{in:raw}", "{out:result}"]   # {in:<name>} and {out:<name>} become paths
requires = ["numpy", "rasterio"]          # must import in the worker image
timeout_minutes = 30

[step.inputs]
raw = "what the file must be"

[step.outputs]
result = "result.tif"                     # file name the step writes

[[step.file]]                             # every file the step needs, at its path
path   = "scripts/x.py"
url    = "https://raw.githubusercontent.com/<org>/<repo>/<40-hex commit>/scripts/x.py"
sha256 = "<64 hex>"                       # or no url: the file is in this folder

[step.origin]
repository = "..."
tag        = "..."
commit     = "..."
```

Point `url` at a commit, never at a branch. A step runs with the packages
of the platform's worker image.

| Step | Origin |
|---|---|
| `olucc_complete_input` | `scripts/complete_input.py` and `_common.py` of open-lucc-workflow v1.2.0 |
| `olucc_make_demand` | `scripts/make_demand.py`, `_common.py` and `model/scenario.toml` of v1.2.0 |

## Pipelines

`pipelines/<name>/pipeline.toml` chains `[input] cube`, `[[step]]` (each
with `id`, `use` and `[step.inputs]` pointing to `cube` or `<step id>.<output>`),
`[model]` (`name` of `models/` or `spec`, a file beside the pipeline, and
`input`, `[model.parameters]`, `[model.files]`) and optional `[expected]`
SHA-256 checks. See the platform's docs, *Official cubes, steps and pipelines*.

| Pipeline | What it runs | Expected |
|---|---|---|
| `open_lucc_br_10km` | cube `br_10km` → `olucc_complete_input` → `olucc_make_demand` → the verification model (`model.toml`: the workflow's spec with `disslucc==0.6.0`) | input `6cf3e522…`, demand `cc1ecdcc…`, output `f060cc08…` |

### Executors intentionally not registered

| Executor `name` | Package | Reason |
|---|---|---|
| `lucc_benchmark`, `lucc_validation` | `disslucc-continuous`, `disslucc-discrete` (superseded) | Internal validation only; hardcoded Lab1 and Lab6 constants |

These are used for CI validation and TerraME reference comparison. They
are not general-purpose simulation executors and should not be exposed
on the platform.
