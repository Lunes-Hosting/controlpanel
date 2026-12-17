// Announcement popups, read receipts, and announcement times in the viewer's own time zone.
(() => {
    const settings = document.currentScript.dataset;
    // Time left is counted from when this page was requested, which is just before the
    // server worked it out, so a slow page load cannot keep an announcement up past its
    // end. Two clocks are compared and the longer wait counts: the steady one cannot be
    // set back, and the wall clock keeps running while the device sleeps.
    const requestedAt = performance.getEntriesByType('navigation')[0]?.requestStart ?? 0;
    const requestedOn = Date.now() - (performance.now() - requestedAt);
    const elapsed = () => Math.max(performance.now() - requestedAt, Date.now() - requestedOn);
    // The most IDs the server records per request (READ_LIMIT in Routes/Announcements.py).
    const batch = 500;
    const formatter = new Intl.DateTimeFormat(undefined, {dateStyle: 'medium', timeStyle: 'short'});

    function localizeTimes(root) {
        root.querySelectorAll('time[data-local-time]').forEach(element => {
            const time = new Date(element.dateTime);
            if (!Number.isNaN(time.getTime())) element.textContent = formatter.format(time);
        });
    }

    function markRead(ids) {
        return fetch(settings.readUrl, {
            method: 'POST', credentials: 'same-origin', keepalive: true,
            headers: {'X-Dashboard-Account': settings.account},
            body: new URLSearchParams({ids: ids.join(',')})
        });
    }

    // The Announcements page flags what the account missed. The flags are cleared
    // only once the page has really been in front of the account: its tab on screen,
    // with no popup covering it. If the request fails they simply stay.
    function reportMissed() {
        const ids = [...document.querySelectorAll('[data-missed-announcement]')]
            .map(card => card.dataset.missedAnnouncement);
        if (!ids.length) return;
        const report = () => {
            if (document.hidden) return;
            document.removeEventListener('visibilitychange', report);
            const requests = [];
            for (let start = 0; start < ids.length; start += batch) {
                requests.push(markRead(ids.slice(start, start + batch)));
            }
            // The count in the nav only changes once every request was really recorded;
            // an expired session answers with a redirect to the login page instead.
            Promise.all(requests).then(responses => {
                if (!responses.every(response => response.status === 204 && !response.redirected)) return;
                const badge = document.querySelector('.announcement-nav__badge');
                if (!badge) return;
                // Usually this empties the count. One that ended a moment after this page
                // listed its announcements is still unread and stays on it.
                const left = parseInt(badge.textContent, 10) - ids.length;
                if (left > 0) badge.firstChild.textContent = left;
                else badge.remove();
            }).catch(() => {});
        };
        document.addEventListener('visibilitychange', report);
        report();
    }

    function showPopups(done) {
        const source = document.getElementById('announcement-popups');
        if (!source || typeof HTMLDialogElement !== 'function') { done(); return; }
        const dialog = source.content.querySelector('dialog');
        source.remove();

        const root = document.documentElement;
        const count = dialog.querySelector('[data-announcement-count]');
        const body = dialog.querySelector('.announcement-dialog__body');
        let waiting = [...dialog.querySelectorAll('[data-announcement]')];
        let current = null;
        let seen = 0;
        let shownAt = 0;
        let locked = false;
        let removed = false;

        const ended = item => elapsed() >= Number(item.dataset.msLeft);

        // A content blocker may hide the dialog, at once or a moment after it opens.
        // A modal nobody can see would leave the page unusable, so it is taken away
        // and whatever was not shown stays unread.
        const hidden = () => dialog.open && !dialog.getClientRects().length;
        const watcher = new ResizeObserver(() => { if (hidden()) remove(); });
        watcher.observe(dialog);

        function remove() {
            if (removed) return;
            removed = true;
            current = null;
            waiting = [];
            watcher.disconnect();
            document.removeEventListener('visibilitychange', dropEnded);
            dialog.close();
            dialog.remove();
            root.style.paddingRight = '';
            root.style.overflow = '';
            // Flash messages wait for this before they start to fade.
            document.dispatchEvent(new Event('announcements:closed'));
            done();
        }

        function open() {
            dialog.showModal();
            if (hidden()) {
                remove();
                return false;
            }
            if (!locked) {
                // Keep the page behind from scrolling, without the jump a vanishing scrollbar causes.
                root.style.paddingRight = `${Math.max(0, window.innerWidth - root.clientWidth)}px`;
                root.style.overflow = 'hidden';
                locked = true;
            }
            return true;
        }

        function finish() {
            current = null;
            const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
            dialog.classList.add('is-closing');
            setTimeout(remove, still ? 0 : 180);
        }

        // Show the next announcement that is still running. One that ended while the
        // page was open is skipped unread, which makes it a missed announcement.
        function next() {
            const previous = current;
            waiting = waiting.filter(item => !ended(item));
            current = waiting.shift() || null;
            // With nothing left, the last one stays in place while the dialog fades out.
            if (!current) { finish(); return; }
            if (previous) previous.hidden = true;
            const title = current.querySelector('h2');
            const total = seen + 1 + waiting.length;
            current.hidden = false;
            dialog.setAttribute('aria-labelledby', title.id);
            count.hidden = total < 2;
            count.textContent = `${seen + 1} of ${total}`;
            if (!dialog.open && !open()) return;
            body.scrollTop = 0;
            // Focus goes to the title, so it is read out and a repeated Enter cannot
            // close an announcement that has only just appeared.
            title.focus();
            shownAt = performance.now();
        }

        // Coming back to a tab that was left open: drop what has ended meanwhile.
        function dropEnded() {
            if (!document.hidden && current && ended(current)) next();
        }

        // Closing an announcement is what marks it as read. If the request fails,
        // the announcement simply pops up again on the next page.
        function acknowledge() {
            if (!current) return;
            if (performance.now() - shownAt < 500) {
                // Too soon to be deliberate: a double click or a repeated key press.
                if (!dialog.open && open()) current.querySelector('h2').focus();
                return;
            }
            markRead([current.dataset.announcement]).catch(() => {});
            seen += 1;
            next();
        }

        dialog.querySelectorAll('[data-announcement-close]').forEach(button => {
            button.addEventListener('click', acknowledge);
        });
        // Escape acknowledges one announcement. Browsers let a page keep a dialog
        // open on Escape only once in a row; after that it closes regardless, and
        // the close handler acknowledges instead and reopens for what is left.
        dialog.addEventListener('cancel', event => {
            if (!event.cancelable) return;
            event.preventDefault();
            acknowledge();
        });
        dialog.addEventListener('close', acknowledge);
        document.addEventListener('visibilitychange', dropEnded);

        document.body.appendChild(dialog);
        localizeTimes(dialog);
        next();
    }

    localizeTimes(document);
    showPopups(reportMissed);
})();
