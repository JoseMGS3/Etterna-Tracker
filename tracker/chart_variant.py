"""Stable source identity independent of native ChartKey and folder path.

A variant identifies file bytes and a difficulty selector, not a play.
It is not proof of historical source, nor a new rating aggregation key.
"""
import re


def variant_key(file_sha256, chart_index):
    """Return a versioned, lossless identifier for one source difficulty."""
    if not isinstance(file_sha256, str) or not re.fullmatch(
            r"[0-9a-fA-F]{64}", file_sha256):
        raise ValueError("invalid variant file SHA-256")
    if chart_index is not None and (
            type(chart_index) is not int or chart_index < 0):
        raise ValueError("invalid variant chart index")
    selector = "single" if chart_index is None else str(chart_index)
    return f"V1:{file_sha256.lower()}:{selector}"
