"""Logs go to the console and to logs/backend.log.

The agent can watch logs/backend.log (--watch-log) so real backend errors are counted
as the 'error_count' metric of the Codespace host.
"""
import logging
import os
from logging.handlers import RotatingFileHandler

from . import config


def setup_logging() -> None:
    os.makedirs(config.LOG_DIR, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if not any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        fh = RotatingFileHandler(os.path.join(config.LOG_DIR, "backend.log"), maxBytes=5_000_000, backupCount=3)
        fh.setFormatter(fmt)
        root.addHandler(fh)
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(sh)
