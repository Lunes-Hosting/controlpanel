"""
Announcements Module
===================

This module handles the user side of announcements: the popup data every page
needs, the Announcements page and marking announcements as read.

Templates Used:
-------------
- announcements.html: Every announcement, newest first
- partials/announcement_popup.html: Popup shown on every page

Database Tables Used:
------------------
- panel_announcements: Announcement text and end time
- panel_announcement_reads: Which account has read which announcement

Session Requirements:
------------------
- email: User's email address
- account_id: User's ID
"""

import logging

from flask import Blueprint, g, jsonify, render_template, request, session

from managers.authentication import login_required
from managers.announcement_manager import (announcement_history, mark_announcements_read,
                                           unread_announcements)

announcements = Blueprint('announcements', __name__)

# The most IDs recorded per request, which keeps a crafted request small.
# static/js/announcements.js sends longer lists in batches of this size.
READ_LIMIT = 500


@announcements.app_context_processor
def inject_announcements():
    """Make the signed-in user's unread announcements available to all templates."""
    return {'announcement_state': announcement_state}


def announcement_state():
    """Unread announcements for the signed-in account, loaded once per request.

    Returns None when nobody is signed in. A database problem also returns None,
    so announcements can never stop a page from rendering.
    """
    if 'announcement_state' not in g:
        g.announcement_state = None
        # Set by session_is_valid() once this request's session has been checked.
        if g.get('authenticated_account'):
            try:
                g.announcement_state = unread_announcements(session['account_id'])
            except Exception:
                logging.getLogger(__name__).exception("Announcements could not be loaded")
    return g.announcement_state


@announcements.route('/')
@login_required
def announcements_index():
    """Display every announcement.

    Loading the page changes nothing. The page reports the missed announcements
    as read once it is actually on screen, through mark_read below.
    """
    history = announcement_history(session['account_id'])
    return render_template('announcements.html', announcements=history,
                           missed_count=sum(item['missed'] for item in history))


@announcements.route('/read', methods=['POST'])
@login_required
def mark_read():
    """
    Record that the signed-in account has seen announcements.

    Form Data:
        - ids: Announcement IDs separated by commas
    """
    # The page sends the account it was shown to. A mismatch means the page is
    # stale, and the header keeps other sites from posting on a user's behalf.
    if request.headers.get('X-Dashboard-Account') != str(session['account_id']):
        return jsonify(error='Account changed. Reload the page.'), 409
    values = request.form.get('ids', '').split(',', READ_LIMIT)[:READ_LIMIT]
    ids = [int(value) for value in values if value.isascii() and value.isdigit() and len(value) <= 10]
    mark_announcements_read(session['account_id'], ids)
    return '', 204
