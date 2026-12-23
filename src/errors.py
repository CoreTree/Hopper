"""Exceptions shared between modules."""
from __future__ import annotations


class ArmError(Exception):
    pass


class Unsupported(Exception):
    """This resource uses something the native mapping cannot express."""
