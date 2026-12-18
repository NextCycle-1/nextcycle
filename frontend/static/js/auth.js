document.addEventListener("DOMContentLoaded", () => {
    if (window.lucide) window.lucide.createIcons();
    const loginForm = document.getElementById("loginForm");
    const registerForm = document.getElementById("registerForm");
    const password = document.getElementById("password");
    const toggle = document.getElementById("togglePassword");
    const message = document.getElementById("formMessage");
    const submit = document.getElementById("submitButton");

    if (toggle && password) {
        toggle.addEventListener("click", () => {
            password.type = password.type === "password" ? "text" : "password";
            toggle.textContent = password.type === "password" ? "Show" : "Hide";
        });
    }

    async function run(form, action, pendingText) {
        message.textContent = "";
        submit.disabled = true;
        const original = submit.textContent;
        submit.textContent = pendingText;
        try {
            const user = await action();
            window.location.assign(window.NextCycleAPI.dashboardForRole(user.role));
        } catch (error) {
            message.textContent = error.message;
            submit.disabled = false;
            submit.textContent = original;
        }
    }

    if (loginForm) {
        loginForm.addEventListener("submit", event => {
            event.preventDefault();
            run(loginForm, () => window.NextCycleAPI.login(
                document.getElementById("email").value.trim(), password.value
            ), "Signing in…");
        });
    }

    if (registerForm) {
        registerForm.addEventListener("submit", event => {
            event.preventDefault();
            run(registerForm, () => window.NextCycleAPI.register(
                document.getElementById("fullName").value.trim(),
                document.getElementById("email").value.trim(),
                password.value
            ), "Creating account…");
        });
    }
});
