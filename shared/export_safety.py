"""Safety transforms for the text of exported files.

CSV and XLSX are active formats in practice: values beginning with formula
prefixes are evaluated by Excel and compatible clients.  User- and upstream-
controlled strings are therefore neutralised before any export writer sees
them.

XLSX, DOCX, Atom and iCalendar do not admit most control characters:
:func:`quitar_no_xml` drops them.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

#: Los cuatro prefijos de fórmula, también de ancho completo.
_FORMULA_PREFIXES = frozenset("=+-@\uff1d\uff0b\uff0d\uff20")
_LEADING_IGNORABLES = " \t\r\n\u00a0\u200b"

#: Lo que XML 1.0 no admite ni escapado, y U+007F, que tampoco admite iCalendar.
_NO_XML = re.compile("[^\t\n\r\x20-\x7e\x80-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def quitar_no_xml(texto: str) -> str:
    """*texto* sin los caracteres que XML no admite.

    Los saltos de línea y de página de Word (U+000B y U+000C) quedan en un salto de
    línea: quitarlos pegaría dos palabras.
    """
    return _NO_XML.sub("", re.sub("[\v\f]", "\n", texto))


def sanitize_spreadsheet_value(value: object) -> object:
    """Return *value* safe for CSV/XLSX without altering non-string values.

    A leading apostrophe is Excel's standard literal marker and is not shown to
    users in normal spreadsheet views.  We inspect after control characters and
    whitespace because several spreadsheet engines trim them before deciding
    whether a cell is a formula.
    """
    if not isinstance(value, str):
        return value
    value = quitar_no_xml(value)
    stripped = value.lstrip(_LEADING_IGNORABLES)
    if stripped and stripped[0] in _FORMULA_PREFIXES:
        return "'" + value
    return value


def sanitize_spreadsheet_record(record: Mapping[str, object]) -> dict[str, object]:
    """Copy a record while neutralising every potentially active string cell."""
    return {key: sanitize_spreadsheet_value(value) for key, value in record.items()}
