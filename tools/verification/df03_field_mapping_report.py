"""Rapporto di copertura a livello di nome: campi degli schemi OpenAPI candidati vs colonne del DDL candidato.

Controllo statico e grezzo: converte camelCase in snake_case e cerca la colonna in qualsiasi tabella
del DDL. Non verifica tipi, nullable, FK, owner né semantica; serve a elencare i campi senza colonna
omonima, che vanno mappati o giustificati nel contratto.

Esegue con: python tools/verification/df03_field_mapping_report.py  (richiede pyyaml)
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
OPENAPI = ROOT / "docs" / "openapi-v1-candidate.yaml"
DDL = ROOT / "docs" / "schema-v1-candidate.sql"


def snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def ddl_columns() -> set[str]:
    text = DDL.read_text(encoding="utf-8")
    columns: set[str] = set()
    for match in re.finditer(r"CREATE TABLE\s+[\w.]+\s*\((.*?)\n\);", text, re.S):
        for line in match.group(1).splitlines():
            token = line.strip().split(" ", 1)[0].strip('"')
            if token and re.fullmatch(r"[a-z_][a-z0-9_]*", token) and token.upper() not in {
                "PRIMARY", "UNIQUE", "CONSTRAINT", "CHECK", "FOREIGN", "EXCLUDE",
            }:
                columns.add(token)
    return columns


def main() -> int:
    document = yaml.safe_load(OPENAPI.read_text(encoding="utf-8"))
    columns = ddl_columns()
    schemas = document.get("components", {}).get("schemas", {})
    total = matched = 0
    gaps: dict[str, list[str]] = {}
    for name, schema in schemas.items():
        props = (schema or {}).get("properties") or {}
        for prop in props:
            total += 1
            if snake(prop) in columns:
                matched += 1
            else:
                gaps.setdefault(name, []).append(prop)
    print(f"Campi con proprietà: {total}; con colonna omonima nel DDL: {matched}; senza colonna: {total - matched}")
    for name in sorted(gaps):
        print(f"  {name}: {', '.join(gaps[name])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
