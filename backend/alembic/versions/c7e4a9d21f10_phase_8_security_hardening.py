"""phase 8 security hardening: login lockout, audit ip + append-only trigger

Revision ID: c7e4a9d21f10
Revises: bc281ab34d03
Create Date: 2026-12-01 10:00:00
"""
import sqlalchemy as sa
from alembic import op

from app.audit import AUDIT_GUARD_SQL, AUDIT_GUARD_TRIGGER, AUDIT_GUARD_TRUNCATE

revision = "c7e4a9d21f10"
down_revision = "bc281ab34d03"
branch_labels = None
depends_on = None


CHECKS = [
    ("ck_students_cgpa", "students", "degree_cgpa >= 0 AND degree_cgpa <= 10"),
    ("ck_students_tenth", "students", "tenth_percent >= 0 AND tenth_percent <= 100"),
    ("ck_students_twelfth", "students", "twelfth_percent >= 0 AND twelfth_percent <= 100"),
    ("ck_jobs_min_cgpa", "jobs", "min_cgpa >= 0 AND min_cgpa <= 10"),
    ("ck_drives_min_cgpa", "placement_drives", "min_cgpa >= 0 AND min_cgpa <= 10"),
]


def upgrade() -> None:
    op.add_column("users", sa.Column("token_version", sa.Integer(), server_default="0", nullable=False))
    op.add_column("users", sa.Column("failed_logins", sa.Integer(), server_default="0", nullable=False))
    op.add_column("users", sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column("audit_logs", sa.Column("ip_address", sa.String(length=45), nullable=True))
    op.create_index(op.f("ix_audit_logs_created_at"), "audit_logs", ["created_at"])
    for name, table, rule in CHECKS:
        op.create_check_constraint(name, table, rule)
    op.execute(AUDIT_GUARD_SQL)
    op.execute(AUDIT_GUARD_TRIGGER)
    op.execute(AUDIT_GUARD_TRUNCATE)


def downgrade() -> None:
    for name, table, _ in CHECKS:
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")
    op.execute("DROP TRIGGER IF EXISTS audit_logs_no_truncate ON audit_logs")
    op.execute("DROP TRIGGER IF EXISTS audit_logs_no_change ON audit_logs")
    op.execute("DROP FUNCTION IF EXISTS audit_logs_append_only()")
    op.drop_index(op.f("ix_audit_logs_created_at"), table_name="audit_logs")
    op.drop_column("audit_logs", "ip_address")
    op.drop_column("users", "locked_until")
    op.drop_column("users", "failed_logins")
    op.drop_column("users", "token_version")
