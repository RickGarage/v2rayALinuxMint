"""Helpers for writing freedesktop.org desktop entries."""
from __future__ import annotations

import re


def desktop_exec_quote(argument: str) -> str:
    """Quote one Exec argument according to the Desktop Entry specification.

    Literal percent signs are escaped as ``%%`` (field codes), and the
    characters that are special inside double quotes are backslash-escaped.
    """
    text = str(argument)
    text = text.replace("%", "%%")
    if text and re.fullmatch(r"[A-Za-z0-9_@+=:,./-]+", text):
        return text
    text = (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("`", "\\`")
        .replace("$", "\\$")
    )
    return f'"{text}"'


def desktop_exec_line(arguments: list[str]) -> str:
    return " ".join(desktop_exec_quote(arg) for arg in arguments)
