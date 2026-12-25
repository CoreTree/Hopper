"""An Azure resource, and a reader for its settings that remembers what was read."""
from __future__ import annotations

from typing import Any, Optional

from azure2tf.errors import Unsupported
from azure2tf.ids import parse_id

MISSING = object()


def ci_get(d: dict, key: str, default: Any = None) -> Any:
    """Dictionary lookup ignoring case, as ARM does."""
    if key in d:
        return d[key]
    low = key.lower()
    for k in d:
        if isinstance(k, str) and k.lower() == low:
            return d[k]
    return default


class Resource:
    def __init__(self, rid: str, raw: dict, label_names: Optional[list] = None,
                 depends: Optional[list] = None, from_template: bool = True):
        self.id, self.raw = rid.rstrip("/"), raw
        p = parse_id(self.id)
        self.type, self.names, self.parent_id, self.rg = p["type"], p["names"], p["parent"], p["rg"]
        self.key, self.kind = self.id.lower(), self.type.lower()
        self.api = raw.get("apiVersion")
        self.label_names = label_names or self.names
        self.depends = depends or []
        self.from_template = from_template
        self.folded: list = []          # child resources written inside this one
        self.tf_type = self.label = ""
        self.address = ""
        self.mode = ""

    @property
    def name(self):
        return self.names[-1]


READONLY = {"provisioningstate", "resourceguid", "etag", "uniqueid", "creationtime", "createdat",
            "creationdate", "createddate", "modifieddate", "timecreated", "vmid", "lastmodifiedtimeutc",
            "statusofprimary", "statusofsecondary", "primaryendpoints", "secondaryendpoints",
            "primarylocation", "secondarylocation", "keycreationtime", "privateendpointconnections",
            "fullyqualifieddomainname", "instanceview", "provisioningerrors"}


class Props:
    """Reads a resource body and remembers what was read, so that
    everything a mapping ignored can be reported."""

    def __init__(self, data: Any, path: str = "", seen: Optional[set] = None):
        self.data = data if isinstance(data, dict) else {}
        self.path, self.seen = path, set() if seen is None else seen

    def _full(self, k: str) -> str:
        return (f"{self.path}.{k}" if self.path else k).lower()

    def get(self, dotted: str, default: Any = None) -> Any:
        cur: Any = self.data
        for part in dotted.split("."):
            cur = ci_get(cur, part) if isinstance(cur, dict) else None
        self.seen.add(self._full(dotted))
        return default if cur is None else cur

    def sub(self, dotted: str) -> "Props":
        cur: Any = self.data
        for part in dotted.split("."):
            cur = ci_get(cur, part) if isinstance(cur, dict) else None
        return Props(cur, self._full(dotted), self.seen)

    def items(self, dotted: str) -> list:
        """List entries; the nested `properties` object is merged upwards."""
        cur: Any = self.data
        for part in dotted.split("."):
            cur = ci_get(cur, part) if isinstance(cur, dict) else None
        if isinstance(cur, str):
            raise Unsupported(f"`{dotted}` is only known at deployment")
        out = []
        for i, x in enumerate(cur or []):
            flat = {**x, **x["properties"]} if isinstance(x.get("properties"), dict) else x
            flat = {k: v for k, v in flat.items() if k not in ("properties", "etag", "type")}
            out.append(Props(flat, f"{self._full(dotted)}[{i}]", self.seen))
        return out

    def ignore(self, *paths: str):
        self.seen.update(self._full(p) for p in paths)

    def __bool__(self):
        return bool(self.data)

    def leftovers(self) -> list:
        out = []

        def covered(p):
            return any(p == s or p.startswith((s + ".", s + "[")) for s in self.seen)

        def walk(v, shown):
            low = shown.lower()
            if covered(low) or v is None or v == {} or v == []:
                return
            if low.rsplit(".", 1)[-1] in READONLY or low.endswith("].type"):
                return
            if isinstance(v, dict):
                for k, x in v.items():
                    # Props.items() merges `properties`, so drop it from the path too
                    walk(x, shown if k == "properties" else f"{shown}.{k}" if shown else k)
            elif isinstance(v, list) and any(isinstance(x, dict) for x in v):
                for i, x in enumerate(v):
                    walk(x, f"{shown}[{i}]")
            else:
                out.append((shown, v))
        walk(self.data, self.path)
        return out
