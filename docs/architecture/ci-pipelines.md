# CI pipelines

The split workspace is driven by three GitHub Actions workflows. The triggers
frozen during the migration are back on:

- [`workspace.yml`](../../.github/workflows/workspace.yml) — per-package lint / type / test / isolation / gates (SCD-24, 25, 26, 27). Runs on every PR to `main`, every push to `main`, after a CI-image rebuild, weekly, and on demand.
- [`mutation.yml`](../../.github/workflows/mutation.yml) — per-package mutation testing (SCD-26). Runs on PRs, nightly, and on demand.
- [`publish.yml`](../../.github/workflows/publish.yml) — lockstep build + publish + verify (SCD-28). Runs on PRs (build, plus TestPyPI when the PR has the `testpypi` label), pushes to `main` (build only), and on demand from `main` (the PyPI release); see below.

## `workspace.yml` — per-package matrix

Every job hangs off `changes` with `if: any == 'true'`, so an untouched package
spawns zero jobs.

```mermaid
flowchart TD
    PR([PR / main push]):::trig --> CH

    CH["changes<br/>dependency-aware closure<br/>→ affected packages (JSON)"]:::gate
    WR["workspace-resolve<br/>single uv.lock"]:::ind

    CH -->|"any == true"| LINT["lint · matrix: affected pkgs<br/>ruff + pyright + install isolation (py3.12)<br/>clean venv → dep-tree closure + no-backend import"]:::job
    LINT --> TEST["test · matrix: pkg × py3.11, 3.14 on PRs<br/>(all of 3.11–3.14 on main)<br/>pytest (xdist: core, agents) + coverage → Codecov"]:::job
    LINT --> SLOW["slow-tests · matrix: affected pkgs<br/>pytest -m slow (py3.12), fails on any skip"]:::job
    CH --> EXT["agents-extras-install · matrix: extras<br/>clean venv → each extra pulls its backends"]:::job
    CH --> UNI["unified<br/>all pkgs installed → -m cross_domain<br/>registry parity / extras isolation"]:::job
    CH --> IG["import-graph<br/>C1 acyclic · C2 sink · C3 sole edge"]:::job
    CH --> VL["version-lockstep<br/>C4 floor + equal versions"]:::job

    classDef trig fill:#1f2937,color:#fff,stroke:#111;
    classDef gate fill:#b45309,color:#fff,stroke:#7c2d12;
    classDef job fill:#1e3a8a,color:#fff,stroke:#1e293b;
    classDef ind fill:#374151,color:#fff,stroke:#111;
```

### Dependency-aware change detection

Change detection selects which **per-package** jobs fan out — `lint` (which
carries install isolation), `test`, `slow-tests`, `agents-extras-install`, `unified`. A package runs if
its own files, an **upstream `pirn` dependency**, or shared CI tooling (`.github/`,
`scripts/`) changed. `scripts/workspace_packages.py affected` computes the set from the
full diff against the PR's merge base, reads the edges from the pyprojects, and fails if
a package the diff touches is missing from the result. Every job then installs this
build's pirn wheels by path (`workspace_packages.py closure-wheels`), never by name, and
install isolation asserts the installed versions equal the build under test before it
walks the package.

The **workspace-wide gates never depend on change detection** (PIR-873):
`workspace-gates`, `import-forwarding`, `version-lockstep`, `import-graph` and the
`build-wheelhouse` they need run on every pull request. Until PIR-873 they were gated on
`needs.changes.outputs.any == 'true'`, so a pull request that touched only `examples/`,
`docs/`, `Dockerfile.ci` or `.pre-commit-config.yaml` produced `affected: []`, skipped
**every** job, and went green through `ci-status` — a skipped job is not a failure. Two
changes close that: `affected` now reports a third scope, `workspace-only`, instead of an
empty list that reads as "nothing to do"; and `ci-status` fails when an always-run gate's
result is anything but `success`, `skipped` included, while still allowing a legitimately
empty per-package matrix. `workspace_packages.py affected` also exits non-zero if an
empty package set ever appears outside the `workspace-only` scope.

`workspace-gates` is where the shared trees are checked: the documentation
import/code-block gate (`scripts/check_doc_imports.py`) and `ruff check` +
`ruff format --check` over `scripts/` and `examples/`, each run from inside its own
directory against its own `ruff.toml`. Neither had ever run in CI.

### What each package's environment holds, and the local copy

`scripts/workspace_packages.py` is the one declaration of what CI installs for a
package (PIR-847). `Dockerfile.ci` bakes `image-extras` (every extra but the heavy ML
ones) into `pirn-ci-<pkg>`. The `lint` job adds `ci-requirements lint` (the pinned
ruff and pyright). The `test` and `slow-tests` jobs add `test-extras`,
`companion-requirements` and `ci-requirements test` (the pytest plugins).
`scripts/sync_dev_env.py <pkg>` builds `packages/<pkg>/.venv` from the same
declaration, and `scripts/check_dev_env.py <pkg>` fails when a venv has drifted from
it. Each package's `[tool.pyright]` reads that venv, so a local pyright run resolves
the same imports CI's does. See [The local gate](../contributing/local-gate.md).

```mermaid
flowchart LR
    subgraph diff["a changed file..."]
        F1["packages/pirn-signal/**"]
        F2["packages/pirn-data/**"]
        F3["packages/pirn-core/**"]
        F4[".github/ or scripts/ (shared CI tooling)"]
    end

    F1 --> Rsig[signal]
    F2 --> Rdata[data] --> Rml[ml]
    F3 --> CORE[core]
    CORE --> Rsig & Rdata & Rml & Ra[agents] & Rh[health] & Ro[oilgas]
    F4 --> ALL["ALL 7 packages"]

    classDef d fill:#0f766e,color:#fff,stroke:#134e4a;
    class Rsig,Rdata,Rml,Ra,Rh,Ro,CORE,ALL d;
```

### What a pull request runs, and what only `main` runs

To keep pull requests quick, a few checks run in full only after a merge:

- **Python versions.** A pull request tests 3.11 and 3.14, the oldest and newest
  supported versions. Pushes to `main`, the weekly re-verify and manual runs test all
  four. A break that shows only on 3.12 or 3.13 turns `main` red on the next merge.
- **Parallel tests.** `pirn-core` and `pirn-agents` run under `pytest-xdist` with one
  worker per CPU. The other suites run serially. `pirn-signal` is excluded because its
  workers crashed inside librosa's numba code when run in parallel.
- **TestPyPI.** The TestPyPI dry-run is opt-in. Add the `testpypi` label to a pull
  request that changes packaging, metadata or the publish workflow.

Worked examples: `signal/**` → `[signal]` · `data/**` → `[data, ml]` ·
`core/**`, `.github/` or `scripts/` → `[all 7]` · `docs/**`, `examples/**`,
`Dockerfile*`, `.pre-commit-config.yaml` or any other root file → `workspace-only`
(no package matrix, every workspace gate still runs).

## `publish.yml` — N-wheel build + publish (human-gated releases)

| Event | What runs |
|---|---|
| `pull_request` to `main` | build only. With the `testpypi` label: build → TestPyPI (one job per package) → verify each package from the index |
| `push` to `main` | build only — the run is green or red on whether `main` still stamps and builds |
| `workflow_dispatch` on `main` | build → PyPI (one job per package, each waiting on the `pypi` approval) |

A push used to request the `pypi` approval itself; nobody gave it, so the run
ended `cancelled` and never reported on the build (PIR-877).

### How to release

1. **Confirm `main` is green.** The commit you release is `main`'s HEAD when you
   press the button. Its *CI status (all green)* check must have passed; the
   build job checks this first and refuses the release if that check is
   missing, still running or red.
2. **Dispatch from `main`:** Actions → *Publish workspace (N wheels)* → *Run
   workflow* → branch `main`. The version is derived from pirn-core's PyPI
   history (`0.<latest minor + 1>.0`) and stamped on all seven packages. If PyPI
   cannot be reached after retries, the run fails rather than guess a version.
3. **Approve the `pypi` deployments.** Each job name and environment link shows
   the version, so check it is the one you expect before approving.
4. **If only some packages published, use *Re-run failed jobs* on that same
   run.** It re-uploads the same wheels at the same version. Do not start a new
   dispatch: it recomputes the version from PyPI, and once pirn-core (the
   anchor) is out at `0.N.0` it builds `0.<N+1>.0` — leaving the seven packages
   on different versions and breaking lockstep.

```mermaid
flowchart TD
    PR([pull_request]):::trig --> B
    P([push to main]):::trig --> B
    D([workflow_dispatch on main]):::trig --> B

    B["build<br/>calculate_version (anchor: pirn-core)<br/>→ stamp all packages (SCD-27)<br/>→ uv build per package → wheels → artifact"]:::job

    B -->|"PR → testpypi"| TP["publish-testpypi<br/>env: testpypi · OIDC trusted publishing"]:::job
    B -->|"dispatch on main → pypi"| PP["publish-pypi<br/>env: pypi · required reviewer (P5-B)"]:::stop
    TP --> V["verify · matrix: 7 pkgs<br/>install FROM INDEX → closure<br/>+ import + tapestry-check"]:::job

    classDef trig fill:#1f2937,color:#fff,stroke:#111;
    classDef job fill:#1e3a8a,color:#fff,stroke:#1e293b;
    classDef stop fill:#991b1b,color:#fff,stroke:#7f1d1d;
```

## `mutation.yml` — per-package mutation

```mermaid
flowchart TD
    T([PR / nightly / dispatch]):::trig --> M["matrix<br/>resolve pkg list (all 7 or override)"]:::gate
    M -->|pull_request| MPR["mutation-pr · matrix: pkgs<br/>mutmut changed files<br/>runner: pytest packages/&lt;pkg&gt;/tests"]:::job
    M -->|schedule / dispatch| MN["mutation-nightly · matrix: pkgs<br/>mutmut full tree + kill-rate"]:::job

    classDef trig fill:#1f2937,color:#fff,stroke:#111;
    classDef job fill:#1e3a8a,color:#fff,stroke:#1e293b;
    classDef gate fill:#b45309,color:#fff,stroke:#7c2d12;
```

## pyright

Every package runs pyright strict.
