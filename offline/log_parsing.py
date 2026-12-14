"""Log template extraction for the offline evaluation.

Drain3 (the parser named in the design) is used when it is installed. A fast regex
"masking" parser is the fallback: it replaces block IDs, IP addresses, hex values and
numbers with placeholders, so lines from the same print statement get the same template.
"""
from __future__ import annotations

import re

HDFS_LINE = re.compile(r"^(?P<date>\d{6}) (?P<time>\d{6}) (?P<pid>\d+) (?P<level>[A-Z]+) (?P<component>[^:]+): (?P<content>.*)$")
BLOCK_ID = re.compile(r"blk_-?\d+")

_MASKS = [
    (re.compile(r"blk_-?\d+"), "<BLK>"),
    (re.compile(r"/?\d{1,3}(?:\.\d{1,3}){3}(?::\d+)?"), "<IP>"),
    (re.compile(r"\b0x[0-9a-fA-F]+\b"), "<HEX>"),
    (re.compile(r"(?<![A-Za-z])-?\d+(?:\.\d+)?(?![A-Za-z])"), "<NUM>"),
]


def mask(content: str) -> str:
    for rx, repl in _MASKS:
        content = rx.sub(repl, content)
    return " ".join(content.split())


class TemplateParser:
    """Gives every log message a template id."""

    def __init__(self, use_drain3: bool = True):
        self.templates: dict[str, int] = {}
        self.miner = None
        if use_drain3:
            try:
                from drain3 import TemplateMiner
                from drain3.template_miner_config import TemplateMinerConfig

                cfg = TemplateMinerConfig()
                cfg.profiling_enabled = False
                cfg.drain_sim_th = 0.5
                cfg.drain_depth = 4
                self.miner = TemplateMiner(config=cfg)
            except ImportError:
                print("[parser] drain3 is not installed; using the regex masking parser.")

    @property
    def name(self) -> str:
        return "Drain3" if self.miner else "regex masking"

    def template_id(self, component: str, content: str) -> int:
        masked = mask(content)
        if self.miner is not None:
            result = self.miner.add_log_message(f"{component}: {masked}")
            return int(result["cluster_id"])
        key = f"{component}: {masked}"
        if key not in self.templates:
            self.templates[key] = len(self.templates) + 1
        return self.templates[key]

    def template_texts(self) -> dict[int, str]:
        if self.miner is not None:
            return {c.cluster_id: c.get_template() for c in self.miner.drain.clusters}
        return {v: k for k, v in self.templates.items()}


def parse_hdfs_line(line: str):
    m = HDFS_LINE.match(line.rstrip("\n"))
    if not m:
        return None
    return m.group("level"), m.group("component"), m.group("content")
