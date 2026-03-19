# Copyright (C) 2020 Sebastian Pipping <sebastian@pipping.org>
# Licensed under GPL v3 or later

_NEED_ESCAPING_INSIDE_DOUBLE_QUOTES = set('!`"$\\')
_NEED_ESCAPING_WITHOUT_QUOTES = _NEED_ESCAPING_INSIDE_DOUBLE_QUOTES | set("' {}()?*&<>;#")


def _escape_for_double_quotes(text: str) -> str:
    escape = {c: f"\\{c}" for c in _NEED_ESCAPING_INSIDE_DOUBLE_QUOTES}
    escaped = "".join(escape.get(c, c) for c in text)
    return escaped


def escape_for_shell_display(text: str) ->str:
    """
    Format text for display as part of a shell command
    close to what a human would write and expect to read.

    In detail, the requirements are:
    1. Do not escape spaces but rather surround by quotes,
       single or double.
    2. Do not surround by any quotes if the string does not
       contain spaces and is not the empty string.
    3. Prefer single quotes over double quotes, i.e. use double
       quotes only when single quotes are already present.
    """
    if not text:
        return text

    if ' ' in text:
        # Text contains spaces, need to quote
        if "'" not in text:
            # Use single quotes (no escaping needed inside single quotes)
            return f"'{text}'"
        else:
            # Contains single quotes, use double quotes with escaping
            return f'"{_escape_for_double_quotes(text)}"'
    else:
        # No spaces, no quotes but may need escaping
        escape = {c: f"\\{c}" for c in _NEED_ESCAPING_WITHOUT_QUOTES}
        escaped = "".join(escape.get(c, c) for c in text)
        return escaped
