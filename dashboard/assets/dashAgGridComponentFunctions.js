/* React text/anchor nodes only; no HTML injection or arbitrary URLs. */
(function () {
    'use strict';
    const c = window.dashAgGridComponentFunctions = window.dashAgGridComponentFunctions || {};
    c.BdaProfileCell = function (props) {
        const field = props.colDef.field;
        const label = props.data?._labels?.[field] ?? '—';
        const href = props.data?._links?.[field];
        const safe = /^\/(?:competitions\/[1-9][0-9]*|teams\/[1-9][0-9]*\/[1-9][0-9]*|players\/[1-9][0-9]*\/[1-9][0-9]*\/[1-9][0-9]*|games\/[1-9][0-9]*\/[1-9][0-9]*)$/;
        return typeof href === 'string' && safe.test(href)
            ? React.createElement('a', {href: href, className: 'profile-grid-link'}, label)
            : React.createElement('span', null, label);
    };
})();
