/* Local presentation functions; do not mutate row data or convert percent scale. */
(function () {
    "use strict";
    const f = window.dashAgGridFunctions = window.dashAgGridFunctions || {};
    const missing = '—';
    function numeric(value, digits, suffix, signed) {
        if (typeof value !== 'number' || !Number.isFinite(value)) return missing;
        let rounded = Number(value.toFixed(digits));
        if (Object.is(rounded, -0)) rounded = 0;
        const rendered = rounded.toLocaleString('en-US', {
            minimumFractionDigits: digits, maximumFractionDigits: digits
        });
        return (signed && rounded > 0 ? '+' : '') + rendered + suffix;
    }
    f.bdaText = function (v) { return v == null ? missing : String(v); };
    f.bdaInteger = function (v) { return numeric(v, 0, '', false); };
    f.bdaDecimal = function (v) { return numeric(v, 1, '', false); };
    f.bdaThreeDecimals = function (v) { return numeric(v, 3, '', false); };
    f.bdaPercent = function (v) { return numeric(v, 1, '%', false); };
    f.bdaSignedInteger = function (v) { return numeric(v, 0, '', true); };
    f.bdaSignedDecimal = function (v) { return numeric(v, 1, '', true); };
})();
window.dashAgGridFunctions.bdaProfileLabel = function (params) {
    return params.data?._labels?.[params.colDef.field] ?? '—';
};
