"""Local development-environment parity with CI (PIR-847).

``scripts/sync_dev_env.py`` builds ``packages/<pkg>/.venv`` from the same declaration
CI installs from (``scripts/workspace_packages.py``); ``scripts/check_dev_env.py``
fails when a venv is missing anything that declaration resolves to.
"""
