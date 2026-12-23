"""Terraform expressions carried inside ordinary Python strings.

  \\x01expr\\x02      a finished HCL expression, e.g. var.location
  \\x03attr|id\\x04   attribute `attr` of the resource with this Azure ID,
                    resolved once every resource has an address

A string that is exactly one token renders bare; otherwise as "${...}".
"""
from __future__ import annotations

import re
from typing import Any, Optional

TOKEN = re.compile("\x01([^\x02]*)\x02")
LATE = re.compile("\x03([^|]*)\\|([^\x04]*)\x04")


def tok(expr: str) -> str:
    return f"\x01{expr}\x02"


def pure(v: Any) -> Optional[str]:
    """The expression if v is exactly one token, else None."""
    m = TOKEN.fullmatch(v) if isinstance(v, str) else None
    return m[1] if m else None


def has_token(v: Any) -> bool:
    if isinstance(v, str):
        return "\x01" in v or "\x03" in v
    if isinstance(v, dict):
        return any(has_token(k) or has_token(x) for k, x in v.items())
    if isinstance(v, list):
        return any(has_token(x) for x in v)
    return False


def sanitize(s: str, lower: bool = True) -> str:
    s = TOKEN.sub(lambda m: m[1].split(".")[-1], s)
    s = re.sub(r"[^A-Za-z0-9_]+", "_", s).strip("_") or "main"
    s = s.lower() if lower else s
    return f"r_{s}" if s[0].isdigit() else s
