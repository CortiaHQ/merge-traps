from dataclasses import dataclass

__version__ = "0.1.0"


@dataclass(frozen=True)
class Finding:
    rule: str
    line: int
    column: int
    message: str
