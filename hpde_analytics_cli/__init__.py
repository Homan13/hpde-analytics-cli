"""HPDE Analytics CLI: Event Registration API integration for HPDE and Time Trials programs."""

import logging
from importlib.metadata import PackageNotFoundError, version

__app_name__ = "hpde-analytics-cli"

try:
    __version__ = version(__app_name__)
except PackageNotFoundError:  # pragma: no cover - source tree without an install
    __version__ = "0.0.0+unknown"

# Library convention: the package logs but never configures output. Applications (the CLI's
# main.py, the GUI) attach their own handlers; without one, nothing is printed.
logging.getLogger(__name__).addHandler(logging.NullHandler())
