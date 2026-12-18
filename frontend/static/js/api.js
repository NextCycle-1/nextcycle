(() => {
    const base = "/api/v1";
    let csrfToken = null;

    async function refreshCsrf() {
        const response = await fetch(`${base}/auth/csrf`, {
            method: "GET",
            credentials: "same-origin",
            headers: { Accept: "application/json" }
        });
        const payload = await response.json();
        if (!response.ok || !payload.csrf_token) {
            throw new Error(payload?.error?.message || "Could not start a secure session.");
        }
        csrfToken = payload.csrf_token;
        return csrfToken;
    }

    async function request(path, options = {}) {
        const method = (options.method || "GET").toUpperCase();
        const headers = new Headers(options.headers || {});
        headers.set("Accept", "application/json");
        let body = options.body;
        if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
            if (!csrfToken) await refreshCsrf();
            headers.set("X-CSRF-Token", csrfToken);
        }
        if (body && !(body instanceof FormData) && typeof body !== "string") {
            headers.set("Content-Type", "application/json");
            body = JSON.stringify(body);
        }
        const response = await fetch(`${base}${path}`, {
            ...options,
            method,
            body,
            headers,
            credentials: "same-origin"
        });
        const contentType = response.headers.get("content-type") || "";
        const payload = contentType.includes("application/json") ? await response.json() : null;
        if (!response.ok) {
            if (response.status === 401 && !window.location.pathname.startsWith("/login")) {
                window.location.assign(`/login?next=${encodeURIComponent(window.location.pathname)}`);
            }
            throw new Error(payload?.error?.message || `Request failed (${response.status}).`);
        }
        return payload;
    }

    async function login(email, password) {
        await request("/auth/login", { method: "POST", body: { email, password } });
        csrfToken = null;
        await refreshCsrf();
        return request("/auth/me");
    }

    async function register(fullName, email, password) {
        await request("/auth/register", {
            method: "POST",
            body: { full_name: fullName, email, password }
        });
        return login(email, password);
    }

    function dashboardForRole(role) {
        return ({ citizen: "/citizen", admin: "/admin", worker: "/worker" })[role] || "/login";
    }

    async function logout() {
        await request("/auth/logout", { method: "POST", body: {} });
        csrfToken = null;
        window.location.assign("/");
    }

    window.NextCycleAPI = {
        request,
        refreshCsrf,
        login,
        register,
        dashboardForRole,
        logout
    };

    document.addEventListener("click", event => {
        const link = event.target.closest("[data-logout]");
        if (!link) return;
        event.preventDefault();
        logout().catch(error => window.alert(error.message));
    });
})();
