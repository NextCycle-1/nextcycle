function selectPortal(role) {
    // Portal selection is a presentation hint only; auth redirects by the
    // role returned by the Flask session API.
    window.location.href = `/login?portal=${encodeURIComponent(role.toLowerCase())}`;
}
