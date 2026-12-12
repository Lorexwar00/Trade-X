"""Parse and validate docs/openapi-v1-candidate.yaml.

Checks that the design candidate is well-formed YAML, a valid OpenAPI 3.1
document, and that no unquoted flow-mapping text was silently split into
stray keys (e.g. `description: a, b` becoming key `b: null`).
"""

from __future__ import annotations

import sys
from pathlib import Path

import yaml
from openapi_spec_validator import validate

DEFAULT = Path(__file__).resolve().parents[2] / "docs" / "openapi-v1-candidate.yaml"
HTTP_METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}


def stray_keys(node: object, path: str = "") -> list[str]:
    found: list[str] = []
    if isinstance(node, dict):
        for key, value in node.items():
            if value is None and isinstance(key, str) and " " in key.strip():
                found.append(f"{path or '/'}: {key!r}")
            found.extend(stray_keys(value, f"{path}/{key}"))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            found.extend(stray_keys(value, f"{path}[{index}]"))
    return found


def main() -> int:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    try:
        document = yaml.safe_load(target.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        print(f"{target.name}: YAML parse error\n{exc}", file=sys.stderr)
        return 1

    strays = stray_keys(document)
    if strays:
        print(f"{target.name}: text split into stray keys (quote the value):", file=sys.stderr)
        for stray in strays:
            print(f"  - {stray}", file=sys.stderr)
        return 1

    validate(document)

    operation_ids = [
        operation.get("operationId")
        for item in document.get("paths", {}).values()
        for method, operation in item.items()
        if method in HTTP_METHODS
    ]
    duplicates = sorted({op for op in operation_ids if op and operation_ids.count(op) > 1})
    if duplicates or None in operation_ids:
        print(f"{target.name}: missing or duplicate operationId: {duplicates}", file=sys.stderr)
        return 1

    print(
        f"{target.name}: OpenAPI {document.get('openapi')} valid, "
        f"{len(document.get('paths', {}))} paths, {len(operation_ids)} operations."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
