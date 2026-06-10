// CSRF token management for HTMX requests
(function() {
    function getCookie(name) {
        const value = '; ' + document.cookie;
        const parts = value.split('; ' + name + '=');
        if (parts.length === 2) return parts.pop().split(';').shift();
        return '';
    }

    const csrfToken = getCookie('csrf_token');

    // Inject CSRF token into all HTMX requests
    document.body.addEventListener('htmx:configRequest', function(evt) {
        if (csrfToken) {
            evt.detail.headers['HX-CSRF-Token'] = csrfToken;
        }
        // Also inject into form data for non-GET requests
        if (evt.detail.verb !== 'get') {
            var params = evt.detail.parameters || {};
            params.csrf_token = csrfToken;
            evt.detail.parameters = params;
        }
    });
})();
