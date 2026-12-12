"""F5 gate: generate the foundation OpenAPI spec and enforce its allowlist.

The published foundation slice may expose exactly four operations and only the
Profile, Account and error component schemas. Anything else fails CI.

Usage (from apps/api):
    python scripts/check_openapi_contract.py            # check allowlist and committed snapshot
    python scripts/check_openapi_contract.py --write    # regenerate the committed snapshot
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

API_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(API_ROOT))

from app.main import api  # noqa: E402

SNAPSHOT = API_ROOT / "openapi" / "foundation-v1.json"

HTTP_METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}

ALLOWED_OPERATIONS = {
    ("GET", "/health"),
    ("GET", "/api/v1/me/profile"),
    ("PATCH", "/api/v1/me/profile"),
    ("GET", "/api/v1/me/accounts"),
}

ALLOWED_SCHEMAS = {
    "Profile",
    "ProfilePatch",
    "Account",
    "AccountCapability",
    "AccountPage",
    "ErrorEnvelope",
    "ErrorDetail",
    "ErrorField",
}

ALLOWED_COMPONENT_SECTIONS = {"schemas", "securitySchemes"}
ALLOWED_SECURITY_SCHEMES = {"appSession"}


def render(schema: dict) -> str:
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def contract_violations(schema: dict) -> list[str]:
    problems: list[str] = []

    operations = set()
    for path, item in schema.get("paths", {}).items():
        for key in item:
            if key in HTTP_METHODS:
                operations.add((key.upper(), path))
            else:
                problems.append(f"path item {path} has unexpected key '{key}'")
    for method, path in sorted(operations - ALLOWED_OPERATIONS):
        problems.append(f"route not in foundation allowlist: {method} {path}")
    for method, path in sorted(ALLOWED_OPERATIONS - operations):
        problems.append(f"allowlisted route missing from generated spec: {method} {path}")

    if schema.get("webhooks"):
        problems.append("spec declares webhooks; none are allowed in the foundation slice")

    components = schema.get("components", {})
    for section in sorted(set(components) - ALLOWED_COMPONENT_SECTIONS):
        problems.append(f"component section not allowed: {section}")
    for name in sorted(set(components.get("schemas", {})) - ALLOWED_SCHEMAS):
        problems.append(f"component schema not in foundation allowlist: {name}")
    for name in sorted(set(components.get("securitySchemes", {})) - ALLOWED_SECURITY_SCHEMES):
        problems.append(f"security scheme not in foundation allowlist: {name}")

    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write", action="store_true", help="rewrite the committed snapshot after the allowlist passes")
    parser.add_argument("--output", type=Path, help="also write the generated spec to this path (CI artifact)")
    args = parser.parse_args()

    schema = api.openapi()
    generated = render(schema)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(generated, encoding="utf-8")

    problems = contract_violations(schema)
    if problems:
        print("OpenAPI foundation contract FAILED:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1

    if args.write:
        SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        SNAPSHOT.write_text(generated, encoding="utf-8", newline="\n")
        print(f"Wrote {SNAPSHOT.relative_to(API_ROOT)}")
        return 0

    committed = SNAPSHOT.read_text(encoding="utf-8") if SNAPSHOT.exists() else None
    if committed != generated:
        print(
            f"Generated OpenAPI differs from committed {SNAPSHOT.relative_to(API_ROOT)}.\n"
            "Run `python scripts/check_openapi_contract.py --write` and commit the result.",
            file=sys.stderr,
        )
        if committed is not None:
            import difflib

            sys.stderr.writelines(
                difflib.unified_diff(
                    committed.splitlines(keepends=True),
                    generated.splitlines(keepends=True),
                    "committed",
                    "generated",
                )
            )
        return 1

    print(f"OpenAPI foundation contract OK: {len(ALLOWED_OPERATIONS)} operations, "
          f"{len(schema.get('components', {}).get('schemas', {}))} schemas, snapshot matches.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
