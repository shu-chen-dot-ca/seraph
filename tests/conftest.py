"""What every test runs with, set before any test file imports the app's modules.

- SERAPH_TESTS=1: secret_vault.py never reads the vault (AWS Secrets Manager) or the tokens in data/, so the tests run on
  this computer the way they run in CI, where there are none.
- DATA_DIR=data: the repo's own data/ folder, never your real one (~/seraph/data).
"""

import os

os.environ["SERAPH_TESTS"] = "1"
os.environ["DATA_DIR"] = "data"
