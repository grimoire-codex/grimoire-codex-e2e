"""Resolve the app's UI strings by i18n key, for use in selectors.

Most of Grimoire's controls carry no test id — their stable handle is an
`aria-label`, `title` or button text produced by `t('some.key')`. Matching on
the English text directly would break on every copy edit, and on any locale but
English. So the suite does two things instead:

* pins the browser to `en-US` (`session.authenticate` writes the app's
  `grimoire:language` key, and the driver sets `--lang`), and
* names controls by their i18n key, resolved here against the app's own
  `en-US.json`. A reworded label then still matches, and a renamed key fails
  loudly with the key in the message rather than as a mystery timeout.

The locale file comes from the Grimoire checkout beside this repo
(`GRIMOIRE_REPO`, default `../grimoire`), or `GRIMOIRE_LOCALE_FILE` directly.
Keep that checkout on the version the target server runs.
"""
from __future__ import annotations

import functools
import json
import os
import pathlib
import re
from typing import Any

#: The language the suite pins the app to.
LANGUAGE = "en-US"

_REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent


def locale_file() -> pathlib.Path:
    explicit = os.environ.get("GRIMOIRE_LOCALE_FILE")
    if explicit:
        return pathlib.Path(explicit)
    repo = pathlib.Path(os.environ.get("GRIMOIRE_REPO", _REPO_ROOT.parent / "grimoire"))
    return repo / "frontend" / "src" / "locales" / f"{LANGUAGE}.json"


@functools.lru_cache(maxsize=1)
def _strings() -> dict[str, Any]:
    path = locale_file()
    if not path.is_file():
        raise FileNotFoundError(
            f"UI strings not found at {path}. Point GRIMOIRE_REPO at a Grimoire checkout "
            "(or GRIMOIRE_LOCALE_FILE at its en-US.json)."
        )
    return json.loads(path.read_text(encoding="utf-8"))


def _lookup(key: str) -> Any:
    node: Any = _strings()
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def t(key: str, **values: Any) -> str:
    """The English string for `key`, pluralised and interpolated like i18next.

    `count` selects the `_one` / `_other` form when the key has them, exactly
    as i18next does for `en`.
    """
    template = None
    if "count" in values:
        suffix = "_one" if values["count"] == 1 else "_other"
        template = _lookup(key + suffix)
    if template is None:
        template = _lookup(key)
    if not isinstance(template, str):
        raise KeyError(f"no UI string for i18n key {key!r} in {locale_file()}")
    return re.sub(
        r"\{\{\s*(\w+)\s*\}\}",
        lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0),
        template,
    )


def pattern(key: str, **values: Any) -> "re.Pattern[str]":
    """A regex matching any rendering of `key`.

    Placeholders given in `values` are filled in literally; `{{count}}`
    otherwise matches digits and any other placeholder matches lazily. Both
    plural forms are accepted, so the count need not be known in advance —
    read it back with `.search(text)` and the first `\\d+` group.
    """
    forms = [_lookup(key + "_one"), _lookup(key + "_other"), _lookup(key)]
    forms = list(dict.fromkeys(f for f in forms if isinstance(f, str)))
    if not forms:
        raise KeyError(f"no UI string for i18n key {key!r} in {locale_file()}")

    def compile_form(template: str) -> str:
        out, last = [], 0
        for m in re.finditer(r"\{\{\s*(\w+)\s*\}\}", template):
            out.append(re.escape(template[last : m.start()]))
            name = m.group(1)
            if name in values:
                out.append(re.escape(str(values[name])))
            else:
                out.append(r"(\d+)" if name == "count" else r"(.*?)")
            last = m.end()
        out.append(re.escape(template[last:]))
        return "".join(out)

    return re.compile("|".join(f"(?:{compile_form(f)})" for f in forms))
