"""
Admin Announcement Routes
=================

This module handles the admin announcement routes for the control panel.

Templates Used:
-------------
- admin/announcements.html: Post and delete announcements

Database Tables Used:
------------------
- panel_announcements: Announcement text and end time
- panel_announcement_reads: Which account has read which announcement

Session Requirements:
------------------
All routes require:
- email: User's email address
- Admin status verification

Access Control:
-------------
All routes are protected by admin_required verification
"""

import hmac
import secrets
from datetime import datetime, timezone

from flask import render_template, request, session, redirect, url_for, flash, abort
from managers.authentication import admin_required
from managers.logging import webhook_log
from managers.announcement_manager import (TITLE_LIMIT, MESSAGE_LIMIT, create_announcement,
                                           delete_announcement, list_announcements)
from Routes.admin import admin


def _announcements_page(form=None, error=None):
    return render_template(
        'admin/announcements.html',
        announcements=list_announcements(),
        form=form or {},
        error=error,
        form_token=session.setdefault('announcement_token', secrets.token_urlsafe(32)),
        title_limit=TITLE_LIMIT,
        message_limit=MESSAGE_LIMIT,
    )


def _require_form_token():
    """Reject posts that did not come from the announcements page of this session."""
    token = request.form.get('form_token', '')
    expected = session.get('announcement_token')
    if not expected or len(token) > 128 or not token.isascii() or not hmac.compare_digest(token, expected):
        abort(403)


@admin.route('/announcements')
@admin_required
def admin_announcements():
    """Display the form for a new announcement and every announcement posted so far."""
    return _announcements_page()


@admin.route('/announcements/create', methods=['POST'])
@admin_required
def admin_announcements_create():
    """
    Post an announcement to every account.

    Form Data:
        - title: Short heading
        - message: Announcement text
        - expires_at: End time as Unix seconds, filled in from the date picker
    """
    _require_form_token()
    try:
        expires_at = datetime.fromtimestamp(int(request.form.get('expires_at', '')), timezone.utc).replace(tzinfo=None)
    except (ValueError, OverflowError, OSError):
        expires_at = None
    try:
        title = create_announcement(request.form.get('title'), request.form.get('message'), expires_at)
    except ValueError as exc:
        return _announcements_page(form=request.form, error=str(exc)), 400

    webhook_log(
        f"Admin {session['email']} posted announcement \"{title}\" (ends {expires_at} UTC)",
        0, database_log=True
    )
    flash("Announcement posted.", "success")
    return redirect(url_for('admin.admin_announcements'))


@admin.route('/announcements/<int:announcement_id>/delete', methods=['POST'])
@admin_required
def admin_announcements_delete(announcement_id):
    """Delete an announcement from the popup and from everyone's Announcements page."""
    _require_form_token()
    title = delete_announcement(announcement_id)
    if title is None:
        flash("That announcement no longer exists.", "error")
    else:
        webhook_log(f"Admin {session['email']} deleted announcement \"{title}\"", 0, database_log=True)
        flash("Announcement deleted.", "success")
    return redirect(url_for('admin.admin_announcements'))
