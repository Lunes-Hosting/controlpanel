"""Announcements from staff that pop up for every signed-in account.

An announcement pops up until its end time. An account has read an announcement
once it closed the popup or saw it on the Announcements page. One that ended
unread is a missed announcement, shown as such on that page.

All times in these tables are UTC.
"""

import logging
from datetime import datetime, timezone

import mysql.connector

from .database_manager import DatabaseManager

TITLE_LIMIT = 120
MESSAGE_LIMIT = 2000

# users.created_at is a TIMESTAMP in the database server's time zone, while
# announcement times are UTC. Comparing both as Unix seconds avoids mixing them.
_ENDED_AFTER_SIGNUP = ("(u.created_at IS NULL OR TIMESTAMPDIFF(SECOND, '1970-01-01 00:00:00', a.expires_at) "
                       "> UNIX_TIMESTAMP(u.created_at))")

# Deleting an announcement or an account removes its read records with it.
_READS_TABLE = """
    CREATE TABLE IF NOT EXISTS announcement_reads (
        announcement_id INT UNSIGNED NOT NULL,
        user_id BIGINT UNSIGNED NOT NULL,
        read_at DATETIME NOT NULL,
        PRIMARY KEY (announcement_id, user_id),
        KEY announcement_reads_user (user_id),
        CONSTRAINT announcement_reads_announcement FOREIGN KEY (announcement_id)
            REFERENCES announcements (id) ON DELETE CASCADE%s
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
"""
_ACCOUNT_LINK = """,
        CONSTRAINT announcement_reads_user FOREIGN KEY (user_id)
            REFERENCES users (id) ON DELETE CASCADE"""


def _link_refused(exc):
    """Whether a database error says a foreign key does not fit the table it points at."""
    # MariaDB reports that as its general "can't create table" error carrying InnoDB's errno 150.
    return exc.errno in (1215, 1822, 1824, 3780) or (exc.errno == 1005 and "errno: 150" in str(exc))


def ensure_announcement_schema():
    DatabaseManager.execute_query("""
        CREATE TABLE IF NOT EXISTS announcements (
            id INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
            title VARCHAR(120) NOT NULL,
            message TEXT NOT NULL,
            created_at DATETIME NOT NULL,
            expires_at DATETIME NOT NULL,
            KEY announcements_expires_at (expires_at)
        ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
    """)
    try:
        DatabaseManager.execute_query(_READS_TABLE % _ACCOUNT_LINK)
    except mysql.connector.Error as exc:
        if not _link_refused(exc):
            raise
        # The link to users needs users.id to be the BIGINT UNSIGNED InnoDB column of the
        # schema template. A database where it is not must still let the panel start, so
        # the table is made without that link and a deleted account's read records stay.
        DatabaseManager.execute_query(_READS_TABLE % "")
        logging.getLogger(__name__).warning(
            "announcement_reads was created without its link to users (database error %s).", exc.errno)


def utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)


def _announcement(row, now):
    return {"id": row[0], "title": row[1], "message": row[2], "created_at": row[3],
            "expires_at": row[4], "active": row[4] > now}


def create_announcement(title, message, expires_at):
    """Store an announcement that pops up until expires_at (a UTC datetime)."""
    title = " ".join(str(title or "").split())
    message = str(message or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not title or len(title) > TITLE_LIMIT:
        raise ValueError(f"Enter a title between 1 and {TITLE_LIMIT} characters.")
    if not message or len(message) > MESSAGE_LIMIT:
        raise ValueError(f"Enter a message between 1 and {MESSAGE_LIMIT} characters.")
    now = utc_now()
    if expires_at is None or expires_at <= now:
        raise ValueError("Choose an end date and time in the future.")
    DatabaseManager.execute_query(
        "INSERT INTO announcements (title, message, created_at, expires_at) VALUES (%s, %s, %s, %s)",
        (title, message, now, expires_at),
    )
    return title


def delete_announcement(announcement_id):
    """Remove an announcement everywhere. Returns its title, or None if it does not exist."""
    with DatabaseManager.transaction() as cursor:
        cursor.execute("SELECT title FROM announcements WHERE id = %s FOR UPDATE", (int(announcement_id),))
        row = cursor.fetchone()
        if row is None:
            return None
        cursor.execute("DELETE FROM announcements WHERE id = %s", (int(announcement_id),))
        return row[0]


def list_announcements():
    """Every announcement, newest first."""
    now = utc_now()
    rows = DatabaseManager.execute_query(
        "SELECT id, title, message, created_at, expires_at FROM announcements ORDER BY id DESC",
        fetch_all=True,
    )
    return [_announcement(row, now) for row in rows or []]


def unread_announcements(user_id):
    """What this account has not read: the announcements to pop up, and how many it missed.

    Runs on every page, so ended announcements are only counted, never loaded.
    Announcements that ended before the account was created are not counted as missed.
    """
    now = utc_now()
    rows = DatabaseManager.execute_query(
        "SELECT a.id, a.title, a.message, a.created_at, a.expires_at FROM announcements a "
        "LEFT JOIN announcement_reads r ON r.announcement_id = a.id AND r.user_id = %s "
        "WHERE a.expires_at > %s AND r.announcement_id IS NULL ORDER BY a.id",
        (int(user_id), now), fetch_all=True,
    )
    missed = DatabaseManager.execute_query(
        "SELECT COUNT(*) FROM announcements a JOIN users u ON u.id = %s "
        "LEFT JOIN announcement_reads r ON r.announcement_id = a.id AND r.user_id = u.id "
        "WHERE a.expires_at <= %s AND r.announcement_id IS NULL AND " + _ENDED_AFTER_SIGNUP,
        (int(user_id), now),
    )
    active = [_announcement(row, now) for row in rows or []]
    # Lets the page drop a popup that ends while the page is loading or left open.
    # Taken after the queries and to the millisecond, so that it is not too generous.
    precise = datetime.now(timezone.utc).replace(tzinfo=None)
    for item in active:
        item["ms_left"] = max(0, int((item["expires_at"] - precise).total_seconds() * 1000))
    return {"active": active, "missed": missed[0]}


def announcement_history(user_id):
    """Every announcement, newest first, with the ones this account missed flagged."""
    now = utc_now()
    rows = DatabaseManager.execute_query(
        "SELECT a.id, a.title, a.message, a.created_at, a.expires_at, "
        "r.announcement_id IS NULL AND " + _ENDED_AFTER_SIGNUP + " "
        "FROM announcements a JOIN users u ON u.id = %s "
        "LEFT JOIN announcement_reads r ON r.announcement_id = a.id AND r.user_id = u.id "
        "ORDER BY a.id DESC",
        (int(user_id),), fetch_all=True,
    )
    history = []
    for row in rows or []:
        item = _announcement(row, now)
        item["missed"] = bool(row[5]) and not item["active"]
        history.append(item)
    return history


def mark_announcements_read(user_id, announcement_ids):
    """Record that this account has seen these announcements. Unknown IDs are ignored."""
    ids = [int(announcement_id) for announcement_id in announcement_ids]
    if not ids:
        return
    DatabaseManager.execute_query(
        "INSERT IGNORE INTO announcement_reads (announcement_id, user_id, read_at) "
        "SELECT id, %s, %s FROM announcements WHERE id IN (" + ", ".join(["%s"] * len(ids)) + ")",
        (int(user_id), utc_now(), *ids),
    )


ensure_announcement_schema()
