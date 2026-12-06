"""Audit trail for administrative and security-relevant actions.

`audit()` adds a row inside the caller's transaction, so an action and its audit entry commit (or roll back)
together. The client IP comes from `client_ip`, which the security middleware sets for every request. Rows are
append-only: a database trigger rejects UPDATE, DELETE and TRUNCATE (see `AUDIT_GUARD_SQL`).
"""
from contextvars import ContextVar

from sqlalchemy import DDL, event
from sqlalchemy.orm import Session

from app.models import AuditLog, User

client_ip: ContextVar[str | None] = ContextVar("client_ip", default=None)


def audit(db: Session, admin: User, action: str, entity_type: str, entity_id: int | None = None, **details) -> None:
    db.add(AuditLog(admin_id=admin.id, action=action, entity_type=entity_type, entity_id=entity_id,
                    details=details or None, ip_address=client_ip.get()))


AUDIT_GUARD_SQL = """
CREATE OR REPLACE FUNCTION audit_logs_append_only() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION USING MESSAGE = 'audit_logs is append-only; ' || TG_OP || ' is not allowed',
                         ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;
"""
AUDIT_GUARD_TRIGGER = """
CREATE TRIGGER audit_logs_no_change BEFORE UPDATE OR DELETE ON audit_logs
FOR EACH ROW EXECUTE FUNCTION audit_logs_append_only();
"""

AUDIT_GUARD_TRUNCATE = """
CREATE TRIGGER audit_logs_no_truncate BEFORE TRUNCATE ON audit_logs
FOR EACH STATEMENT EXECUTE FUNCTION audit_logs_append_only();
"""

# Also installed by `Base.metadata.create_all`, so tests and fresh databases get the same protection as Alembic.
event.listen(AuditLog.__table__, "after_create", DDL(AUDIT_GUARD_SQL).execute_if(dialect="postgresql"))
event.listen(AuditLog.__table__, "after_create", DDL(AUDIT_GUARD_TRIGGER).execute_if(dialect="postgresql"))
event.listen(AuditLog.__table__, "after_create", DDL(AUDIT_GUARD_TRUNCATE).execute_if(dialect="postgresql"))
