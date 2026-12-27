// Set the theme before the page paints (a file, not inline, for the CSP: ADR 0053).
document.documentElement.setAttribute('data-theme', localStorage.getItem('gst_theme') || 'light');
