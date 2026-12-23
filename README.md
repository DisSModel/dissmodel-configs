# dissmodel-configs

External registry of executor configurations for the
[DisSModel](https://github.com/DisSModel) ecosystem, consumed by
**dissmodel-platform**.

A TOML file merged here means the executor is available on the platform.
New executors enter the platform only through a PR to this repository.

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

### Executors intentionally not registered

| Executor `name` | Package | Reason |
|---|---|---|
| `lucc_benchmark`, `lucc_validation` | `disslucc-continuous`, `disslucc-discrete` (superseded) | Internal validation only; hardcoded Lab1 and Lab6 constants |

These are used for CI validation and TerraME reference comparison. They
are not general-purpose simulation executors and should not be exposed
on the platform.
