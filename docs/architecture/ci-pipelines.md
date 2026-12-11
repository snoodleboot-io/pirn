# CI pipelines

The split workspace is driven by three GitHub Actions workflows. All three are
currently `workflow_dispatch`-only (frozen during the migration); PR / main /
nightly triggers re-enable together at the end of the split.

- [`workspace.yml`](../../.github/workflows/workspace.yml) — per-package lint / type / test / isolation / gates (SCD-24, 25, 26, 27)
- [`mutation.yml`](../../.github/workflows/mutation.yml) — per-package mutation testing (SCD-26)
- [`publish.yml`](../../.github/workflows/publish.yml) — lockstep build + publish + verify (SCD-28)

## `workspace.yml` — per-package matrix

Every job hangs off `changes` with `if: any == 'true'`, so an untouched package
spawns zero jobs.

```mermaid
flowchart TD
    PR([PR / main push]):::trig --> CH

    CH["changes<br/>dependency-aware closure<br/>→ affected packages (JSON)"]:::gate
    WR["workspace-resolve<br/>single uv.lock"]:::ind

    CH -->|"any == true"| LINT["lint · matrix: affected pkgs<br/>ruff + pyright (py3.12)"]:::job
    LINT --> TEST["test · matrix: pkg × py3.11–3.14<br/>pytest + per-pkg coverage → Codecov"]:::job
    LINT --> SLOW["slow-tests · matrix: affected pkgs<br/>pytest -m slow (py3.12), fails on any skip"]:::job
    CH --> ISO["install-isolation · matrix: affected<br/>clean venv → dep-tree closure<br/>+ no-backend + extras import"]:::job
    CH --> UNI["unified<br/>all pkgs installed → -m cross_domain<br/>registry parity / extras isolation"]:::job
    CH --> IG["import-graph<br/>C1 acyclic · C2 sink · C3 sole edge"]:::job
    CH --> VL["version-lockstep<br/>C4 floor + equal versions"]:::job

    classDef trig fill:#1f2937,color:#fff,stroke:#111;
    classDef gate fill:#b45309,color:#fff,stroke:#7c2d12;
    classDef job fill:#1e3a8a,color:#fff,stroke:#1e293b;
    classDef ind fill:#374151,color:#fff,stroke:#111;
```

### Dependency-aware change detection

Change detection selects which **per-package** jobs fan out — `lint`, `test`,
`slow-tests`, `install-isolation`, `agents-extras-install`, `unified`. A package runs if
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

Worked examples: `signal/**` → `[signal]` · `data/**` → `[data, ml]` ·
`core/**`, `.github/` or `scripts/` → `[all 7]` · `docs/**`, `examples/**`,
`Dockerfile*`, `.pre-commit-config.yaml` or any other root file → `workspace-only`
(no package matrix, every workspace gate still runs).

## `publish.yml` — N-wheel build + publish (human-gated releases)

| Event | What runs |
|---|---|
| `pull_request` to `main` | build → TestPyPI (one job per package) → verify each package from the index |
| `push` to `main` | build only — the run is green or red on whether `main` still stamps and builds |
| `workflow_dispatch` on `main` | build → PyPI (one job per package, each waiting on the `pypi` approval) |

To release, run the workflow from `main` (Actions → *Publish workspace* → *Run
workflow*) and approve the seven `pypi` deployments. A push used to request
that approval itself; nobody gave it, so the run ended `cancelled` and never
reported on the build (PIR-877).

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
