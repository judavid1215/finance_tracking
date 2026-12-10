import re
from pathlib import Path

from finanzas.version import VERSION


def test_version_coincide_con_pyproject():
    texto = (Path(__file__).resolve().parent.parent / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(rf'^version = "{re.escape(VERSION)}"$', texto, re.M)
