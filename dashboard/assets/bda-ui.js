/* Progressive enhancement only: nothing here is required to read data.
   - Glossary: filter terms, close with Escape or an outside click.
   - "/" focuses the global search (unless the person is already typing in a field).
   No network access, no HTML injection, no data mutation. */
(function () {
    'use strict';

    function glossary() { return document.querySelector('details.glossary'); }

    function filterGlossary(input) {
        const root = glossary();
        if (!root) return;
        const needle = (input.value || '').trim().toLowerCase();
        let visibleTotal = 0;
        root.querySelectorAll('.glossary-group').forEach(function (group) {
            let visible = 0;
            group.querySelectorAll('[data-glossary-text]').forEach(function (item) {
                const match = !needle || (item.getAttribute('data-glossary-text') || '').indexOf(needle) !== -1;
                item.hidden = !match;
                if (match) visible += 1;
            });
            group.hidden = visible === 0;
            visibleTotal += visible;
        });
        const empty = root.querySelector('.glossary-empty');
        if (empty) empty.hidden = visibleTotal !== 0;
    }

    document.addEventListener('input', function (event) {
        const target = event.target;
        if (target && target.matches && target.matches('#glossary-filter')) filterGlossary(target);
    });

    document.addEventListener('toggle', function (event) {
        const root = event.target;
        if (root && root.matches && root.matches('details.glossary') && root.open) {
            const input = root.querySelector('#glossary-filter');
            if (input) input.focus();
        }
    }, true);

    document.addEventListener('keydown', function (event) {
        const root = glossary();
        if (event.key === 'Escape' && root && root.open) {
            root.open = false;
            const summary = root.querySelector('summary');
            if (summary) summary.focus();
            return;
        }
        if (event.key === '/' && !event.ctrlKey && !event.metaKey && !event.altKey) {
            const active = document.activeElement;
            const typing = active && (active.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(active.tagName));
            if (typing) return;
            const search = document.getElementById('header-search-query');
            if (search) { event.preventDefault(); search.focus(); search.select(); }
        }
    });

    document.addEventListener('click', function (event) {
        const root = glossary();
        if (root && root.open && !root.contains(event.target)) root.open = false;
    });
})();
