# The local gate

Before you push a change to a package, run the same checks CI's `lint` and `test`
jobs run for it, in a virtual environment that holds what CI installs. A venv that
is missing an optional extra does more than skip tests. Pyright cannot type-check
an import it cannot resolve. A venv without `pillow-heif` reported 0 errors on
code CI rejected.

## 1. Build the package's venv to match CI

```bash
python3 scripts/sync_dev_env.py pirn-core        # or several packages, or --all
```

This creates or updates `packages/<pkg>/.venv`. It installs what CI installs, read
from the same declaration (`scripts/workspace_packages.py`):

- the package as an editable install, with every extra the `pirn-ci-<pkg>` image
  bakes (all except the heavy ML extras `pytorch`, `tensorflow` and `tflite`);
- wheels built from this checkout for every other pirn package in that environment;
- the companion extras the `test` job adds, such as `pirn-core[http]` for pirn-agents;
- the pinned ruff and pyright;
- the pytest plugins.

The install is exact: anything else in the venv is removed. That includes tools
you installed by hand, such as mutmut, so install them again after a sync. The
venv uses Python 3.12 by default, the version the `lint` job type-checks on. Use
`--python 3.11` for another version, and `--recreate` to replace an existing venv
that runs a different version.

Run the sync again whenever a `pyproject.toml` changes, and after you change a
pirn package that this package depends on. Those packages are installed from
wheels, as CI installs them, so a sibling's edit reaches this venv only through a
new wheel.

## 2. Check the venv still matches

```bash
python3 scripts/check_dev_env.py pirn-core       # or --all
```

The check compares the distributions installed in `packages/<pkg>/.venv` with what
CI's install resolves to, including the dependencies of every extra. It fails and
names each gap with the extra that requires it, for example
`missing pirn-core[heic]: pillow-heif>=1.3.0`. It runs offline and takes under a
second. The `dev-env-parity` pre-commit hook runs it for every package a commit
touches.

## 3. Run the gate

From inside the package, as CI does:

```bash
cd packages/pirn-core
.venv/bin/ruff check pirn tests && .venv/bin/ruff format --check pirn tests
.venv/bin/pyright
.venv/bin/python -m pytest tests --timeout=60 -q
```

Each package's `[tool.pyright]` reads its imports from `packages/<pkg>/.venv`. For
other packages, replace `pirn` with the import package, for example `pirn_agents`.

## When an extra cannot be built here: run the gate in the CI image

Some extras need system libraries that the CI image has and your machine may not,
such as GDAL. When the sync cannot build an extra, it does not skip it quietly:

- It installs everything else.
- It names each extra that failed, with the error.
- It records the failures in `.venv/pirn-dev-env.json`.
- It exits 1. The parity check keeps failing for that package until the extra is
  installed.

To run that package's gate with every extra CI has, use its CI image. Each package
has its own image, and `:py3.11`, `:py3.13` and `:py3.14` tags exist next to
`:py3.12`. Run this from the repository root:

```bash
uv build -q packages/pirn-core -o /tmp/pirn-dist/   # and every pirn package it depends on
docker run --rm -v "$PWD":/src -v /src/packages/pirn-core/.venv -v /tmp/pirn-dist:/dist -w /src \
  ghcr.io/snoodleboot-io/pirn-ci-pirn-core:py3.12 bash -c '
    set -e
    extras=$(python3 scripts/workspace_packages.py test-extras pirn-core)
    uv pip install -q --system --find-links /dist -e "packages/pirn-core[$extras]" \
      $(python3 scripts/workspace_packages.py companion-requirements pirn-core) \
      $(python3 scripts/workspace_packages.py ci-requirements lint) \
      $(python3 scripts/workspace_packages.py ci-requirements test)
    cd packages/pirn-core
    ruff check pirn tests && ruff format --check pirn tests && pyright
    python -m pytest tests --timeout=60 -q -p no:cacheprovider
    ret=$?; chown -R '"$(id -u):$(id -g)"' /src; exit $ret'
```

For a package that depends on other pirn packages, also install their wheels from
`/dist` by path. For example, pirn-agents needs this before `-e`:

```bash
$(python3 scripts/workspace_packages.py closure-wheels pirn-agents --dist /dist --exclude-self)
```

Two parts of the command matter:

- The `chown` at the end. The container runs as root, so without it you are left
  with root-owned files in your checkout.
- The `-v /src/packages/pirn-core/.venv` mount. It hides your local venv from the
  container. Without it, pyright would read imports from your local venv through
  the mount, because `[tool.pyright]` points there, instead of from the image.
