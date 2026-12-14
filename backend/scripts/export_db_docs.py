"""Write docs/DATABASE_SCHEMA.md (tables, columns, keys, constraints, ER diagram) from the SQLAlchemy models.

    .venv/bin/python -m scripts.export_db_docs [--check]
"""
import sys
from pathlib import Path

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, UniqueConstraint

import app.models  # noqa: F401  (registers every table)
from app.core.database import Base

OUT = Path(__file__).resolve().parents[2] / "docs" / "DATABASE_SCHEMA.md"


def col_type(c) -> str:
    t = c.type
    name = getattr(t, "name", None) if t.__class__.__name__ == "Enum" else None
    return f"enum `{name}`" if name else str(t).lower()


def render() -> str:
    tables = sorted(Base.metadata.tables.values(), key=lambda t: t.name)
    enums = {}
    for t in tables:
        for c in t.columns:
            if c.type.__class__.__name__ == "Enum":
                enums[c.type.name] = list(c.type.enums)
    lines = ["# Database schema", "",
             f"*{len(tables)} tables, generated from the SQLAlchemy models by `python -m scripts.export_db_docs`; "
             "do not edit by hand. Setup and backup instructions are in [DATABASE.md](DATABASE.md).*", "",
             "## Relationships", "", "```mermaid", "erDiagram"]
    lines += sorted({f"    {fk.column.table.name} ||--o{{ {t.name} : \"{fk.parent.name}\""
                     for t in tables for fk in t.foreign_keys})
    lines += ["```", "", "## Enumerated types", "", "| Type | Values |", "|---|---|"]
    lines += [f"| `{n}` | {', '.join(v)} |" for n, v in sorted(enums.items())]
    for t in tables:
        lines += ["", f"## `{t.name}`", "", "| Column | Type | Null | Default | Notes |", "|---|---|---|---|---|"]
        for c in t.columns:
            notes = []
            if c.primary_key:
                notes.append("primary key")
            for fk in c.foreign_keys:
                notes.append(f"→ `{fk.column.table.name}.{fk.column.name}`" + (f" (on delete {fk.ondelete.lower()})" if fk.ondelete else ""))
            if c.unique:
                notes.append("unique")
            if c.index and not c.unique:
                notes.append("indexed")
            default = ""
            if c.server_default is not None:
                default = f"`{getattr(c.server_default.arg, 'text', c.server_default.arg)}`"
            elif c.default is not None and getattr(c.default, "is_scalar", False):
                default = f"`{c.default.arg}`"
            lines.append(f"| `{c.name}` | {col_type(c)} | {'yes' if c.nullable else 'no'} | {default} | {', '.join(notes)} |")
        extra = []
        for k in sorted(t.constraints, key=lambda k: k.name or ""):
            if isinstance(k, UniqueConstraint) and len(k.columns) > 1:
                extra.append(f"- unique `{k.name}` on ({', '.join(c.name for c in k.columns)})")
            elif isinstance(k, CheckConstraint) and k.name:
                extra.append(f"- check `{k.name}`: `{k.sqltext}`")
        extra += [f"- index `{i.name}` on ({', '.join(c.name for c in i.columns)})" for i in sorted(t.indexes, key=lambda i: i.name or "")
                  if len(i.columns) > 1 or not any(c.index for c in i.columns)]
        if t.name == "audit_logs":
            extra.append("- **append-only**: triggers reject UPDATE, DELETE and TRUNCATE (installed by `create_all` and by migration `c7e4a9d21f10`)")
        if extra:
            lines += ["", *extra]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    text = render()
    if "--check" in sys.argv:
        ok = OUT.exists() and OUT.read_text() == text
        print("schema docs are current" if ok else "schema docs are stale")
        sys.exit(0 if ok else 1)
    OUT.write_text(text)
    print(f"wrote {OUT.name}")
