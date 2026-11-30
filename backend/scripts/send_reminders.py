"""Send interview and placement-drive reminders. Run from cron, e.g. every hour:

    0 * * * *  cd /path/to/backend && .venv/bin/python -m scripts.send_reminders

Safe to run repeatedly: a reminder is never sent twice to the same user. Optional argument: hours ahead (default 24).
"""
import sys

from app.core.database import SessionLocal
from app.notifications import deliver_pending_emails, send_reminders


def main(hours: int | None = None) -> None:
    with SessionLocal() as db:
        result = send_reminders(db, hours)
        db.commit()
    print(f"Reminders created: {result['interviews']} interview, {result['drives']} drive")
    sent = deliver_pending_emails()
    if sent["sent"] or sent["failed"]:
        print(f"Emails sent: {sent['sent']}, failed: {sent['failed']}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else None)
