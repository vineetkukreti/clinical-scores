"""Exercise the shipped page script with controllable network responses."""

import shutil
import subprocess
from pathlib import Path

import pytest


@pytest.mark.skipif(not shutil.which("node"), reason="Page tests require Node.js")
def test_result_lifetime():
    subprocess.run(["node", Path(__file__).with_name("result_lifetime.cjs")], check=True)
