"""Command line interface."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Optional

from azure2tf.converter import Converter


def read_json(path: str) -> Any:
    data = sys.stdin.buffer.read() if path == "-" else Path(path).read_bytes()
    # PowerShell's `>` writes UTF-16
    enc = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    try:
        return json.loads(data.decode(enc))
    except ValueError as e:
        raise ValueError(f"{path}: not valid JSON ({e})") from None


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(prog="azure2tf", description="Convert Azure JSON exports to Terraform.")
    ap.add_argument("input", nargs="+", help="ARM template or resource JSON; '-' reads stdin")
    ap.add_argument("-p", "--parameters", help="ARM parameters file")
    ap.add_argument("-o", "--output", default="terraform", help="output directory (default: terraform)")
    ap.add_argument("-g", "--resource-group", help="resource group the template belongs to")
    ap.add_argument("-s", "--subscription-id", help="subscription the template belongs to")
    ap.add_argument("--keep-parameters", action="store_true",
                    help="keep ARM parameters as Terraform variables instead of inlining their values")
    ap.add_argument("--manage-resource-group", action="store_true",
                    help="create/import the resource group instead of reading it as a data source")
    ap.add_argument("--location", help="region of the resource group, with --manage-resource-group")
    ap.add_argument("--azapi-only", action="store_true", help="use azapi for every resource")
    ap.add_argument("--api-version", action="append", default=[], metavar="TYPE=VERSION",
                    help="API version for a type whose export lacks one; repeatable")
    ap.add_argument("--no-imports", action="store_true", help="do not write imports.tf (for new deployments)")
    ap.add_argument("--split", action="store_true", help="one .tf file per Azure service")
    ap.add_argument("--force", action="store_true", help="overwrite files in the output directory")
    a = ap.parse_args(argv)
    try:
        if any("=" not in x for x in a.api_version):
            raise ValueError("--api-version expects TYPE=VERSION")
        c = Converter(a.subscription_id, a.resource_group, a.keep_parameters, a.manage_resource_group, a.location,
                      a.azapi_only, dict(x.split("=", 1) for x in a.api_version))
        params = read_json(a.parameters) if a.parameters else None
        for path in a.input:
            c.load(read_json(path), params, path)
        c.convert()
        files = c.render(not a.no_imports, a.split)
        out = Path(a.output)
        clash = [f for f in files if (out / f).exists()]
        if clash and not a.force:
            raise ValueError(f"{out} already contains {', '.join(clash)}; use --force to overwrite")
        out.mkdir(parents=True, exist_ok=True)
        for name, text in files.items():
            (out / name).write_text(text, encoding="utf-8")
    except (ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    n = sum(r.mode == "azurerm" for r in c.resources)
    print(f"{len(c.resources)} resources converted ({n} azurerm, {len(c.resources) - n} azapi), "
          f"{len(c.report.skipped)} skipped, {len(c.report.warnings)} warnings.")
    print(f"Wrote {len(files)} files to {out}/. Read {out}/CONVERSION_REPORT.md first.")
    return 0 if c.resources else 2
