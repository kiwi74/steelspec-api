"""Explicit reviewed hole-state vocabulary.

`NO_HOLES` is a REVIEWED STATEMENT, never a default. An absent hole list, a missing
extraction, a null value or an incomplete review is missing evidence and must never be
read as this state. The reviewed answer carries the state explicitly:

    holes = {"state": "NO_HOLES"}

This module is deliberately dependency-free so the CAD engine adapters, the reviewed
specification, the drawing generator and verification can share the one literal without
importing geometry libraries.
"""
from __future__ import annotations

__all__ = ["HOLE_STATE_NO_HOLES"]

HOLE_STATE_NO_HOLES = "NO_HOLES"
