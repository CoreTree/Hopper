"""Keeps secrets found in the export out of the generated files."""
from __future__ import annotations

import re

from azure2tf.report import Report
from azure2tf.resource import Resource
from azure2tf.tokens import has_token, pure
from azure2tf.variables import Variables

SECRET_KEY = re.compile(r"(password|passwd|secret|secretvalue|connectionstring|accesskey|accountkey|"
                        r"sharedkey|primarykey|secondarykey|apikey|sastoken|privatekey|"
                        r"protectedsettings|customdata|userdata)$", re.I)


SECRET_VALUE = re.compile(r"(AccountKey|SharedAccessKey|Password|Pwd)\s*=\s*[^;\s]|[?&]sig=[^&\s]|"
                          r"-----BEGIN [A-Z ]*PRIVATE KEY", re.I)


def scrub(r: Resource, variables: Variables, report: Report):
    """Replace literal secrets with sensitive variables."""
    stem = "_".join(r.label_names)

    def walk(v, path):
        if isinstance(v, dict):
            return {k: walk(x, path + [str(k)]) for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x, path + [str(i)]) for i, x in enumerate(v)]
        if isinstance(v, str) and v and not has_token(v):
            keyed = any(SECRET_KEY.search(k) for k in path) or (
                r.kind.endswith("/config") and r.name.lower() in ("appsettings", "connectionstrings")
                and path[0] == "properties")
            if (keyed and not v.startswith("/subscriptions/") and path[0] != "tags") or SECRET_VALUE.search(v):
                t = variables.add(f"{stem}_{path[-1]}", "string",
                                  f"Secret found in the export at {r.type} {r.name}: {'.'.join(path)}", True)
                report.warn(f"{r.type} `{r.name}`: `{'.'.join(path)}` held what looks like a secret. "
                                 f"It was replaced by `{pure(t)}`.")
                return t
        return v
    r.raw = {k: walk(v, [k]) for k, v in r.raw.items()}
