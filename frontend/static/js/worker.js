document.addEventListener("DOMContentLoaded", () => {
    const api = window.NextCycleAPI;
    const $ = id => document.getElementById(id);
    const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
    const state = { tasks: [], records: [], selected: null };
    const toast = message => { const node = $("toast"); node.textContent = message; node.classList.remove("hidden"); setTimeout(() => node.classList.add("hidden"), 3000); };
    const statusText = s => String(s || "unknown").replaceAll("_", " ");
    if (window.lucide) window.lucide.createIcons();
    document.querySelectorAll(".logout-btn").forEach(link => { link.href = "#"; link.dataset.logout = "true"; });
    $("today").textContent = new Date().toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });

    async function loadTasks() {
        $("taskList").innerHTML = '<div class="loading">Loading assignments…</div>';
        try {
            const [tasks, summary] = await Promise.all([api.request("/assignments"), api.request("/worker/dashboard")]);
            state.tasks = tasks;
            $("assignedCount").textContent = summary.assignments?.assigned ?? 0;
            $("completedCount").textContent = state.tasks.filter(t => t.status === "completed").length;
            $("pendingCount").textContent = summary.assignments?.in_progress ?? 0;
            $("inProgressCount").textContent = summary.assignments?.in_progress ?? 0;
            $("routeStops").textContent = state.tasks.length;
            const completed = state.tasks.filter(t => t.status === "completed").length;
            $("routeCompleted").textContent = completed;
            const percent = state.tasks.length ? Math.round(completed * 100 / state.tasks.length) : 0;
            $("routePercent").textContent = `${percent}%`;
            $("routeProgressLabel").textContent = `${completed} of ${state.tasks.length} assignments completed`;
            $("routeProgressBar").style.width = `${percent}%`;
            $("pickupPercent").textContent = `${percent}%`;
            $("pickupBar").style.width = `${percent}%`;
            $("dataLabel").textContent = "Live assignments from your account";
            renderTasks();
        } catch (error) {
            $("taskList").innerHTML = `<div class="empty-state">Could not load assignments: ${esc(error.message)}</div>`;
            $("dataLabel").textContent = "Assignments unavailable";
        }
    }

    function renderTasks() {
        const search = $("taskSearch").value.toLowerCase();
        const filter = $("statusFilter").value.toLowerCase().replaceAll(" ", "_");
        const rows = state.tasks.filter(t => `${t.id} ${t.bin_location}`.toLowerCase().includes(search) && (!filter || filter === "all" || t.status === filter || (filter === "accepted" && t.status === "assigned" && t.accepted_at)));
        if (!rows.length) { $("taskList").innerHTML = '<div class="empty-state">No assignments match your search or filter.</div>'; return; }
        $("taskList").innerHTML = rows.map(task => {
            const action = task.status === "assigned" && task.accepted_at ? `<button class="btn btn-primary" data-task-action="start" data-id="${task.id}">Start collection</button>`
                : task.status === "assigned" ? `<button class="btn btn-primary" data-task-action="accept" data-id="${task.id}">Accept assignment</button>`
                : task.status === "in_progress" ? `<button class="btn btn-primary" data-task-action="complete" data-id="${task.id}">Complete collection</button>`
                    : `<button class="btn btn-secondary" data-task-action="details" data-id="${task.id}">View details</button>`;
            const label = task.status === "assigned" && task.accepted_at ? "accepted" : statusText(task.status);
            return `<article class="pickup"><div class="pickup-top"><div class="pickup-info"><strong>Assignment #${Number(task.id)}</strong><small>${esc(task.bin_location || `Bin #${task.bin_id}`)}</small><small>Scheduled: ${esc(task.scheduled_for || "Not scheduled")}</small></div><span class="${task.status === "completed" ? "status done" : task.status === "in_progress" ? "status progress" : "status"}">${esc(label)}</span></div><div class="pickup-actions">${action}<button class="btn btn-secondary" data-task-action="details" data-id="${task.id}">Collection details</button></div></article>`;
        }).join("");
        if (window.lucide) window.lucide.createIcons();
    }

    async function showDetails(id) {
        try {
            const task = await api.request(`/assignments/${id}`);
            state.selected = task;
            const status = task.status === "assigned" && task.accepted_at ? "accepted" : statusText(task.status);
            $("collectionDetails").innerHTML = `<h3>Assignment #${Number(task.id)}</h3><p><strong>Location:</strong> ${esc(task.bin_location || "Location unavailable")}</p><p><strong>Status:</strong> ${esc(status)}</p><p><strong>Scheduled:</strong> ${esc(task.scheduled_for || "Not scheduled")}</p><p><strong>Report:</strong> ${task.waste_record_id ? `#${Number(task.waste_record_id)} · ${esc(statusText(task.report_status))}` : "No linked report"}</p><p>${esc(task.report_description || "No additional collection instructions.")}</p>${task.latitude != null && task.longitude != null ? `<a target="_blank" rel="noopener" href="https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(`${task.latitude},${task.longitude}`)}">Open location in Maps</a>` : "Coordinates are not available for this bin."}${task.status === "assigned" && task.accepted_at ? `<button class="btn btn-primary" data-start-assignment="${task.id}">Start collection</button>` : ""}`;
            if (task.status === "in_progress") renderCollectionForm();
            else $("recordFormArea").innerHTML = '<p class="muted">Accept and start an assignment before recording its collection.</p>';
        } catch (error) { toast(error.message); }
    }

    function renderCollectionForm() {
        $("recordFormArea").innerHTML = `<form id="collectionForm" class="form-grid"><label for="recordWeight">Collected weight (kg)</label><input id="recordWeight" type="number" min="0.01" max="100000" step="0.01" required><button class="btn btn-primary" type="submit">Complete collection</button><p id="collectionMessage" role="status"></p></form>`;
        $("collectionForm").addEventListener("submit", async event => {
            event.preventDefault();
            const weight = Number($("recordWeight").value);
            try {
                const result = await api.request(`/assignments/${state.selected.id}/complete`, { method: "POST", body: { collected_weight: weight } });
                $("collectionMessage").textContent = `Collection completed. Record #${result.collection_record_id}.`;
                await loadTasks(); await loadRecords(); await showDetails(state.selected.id);
            } catch (error) { $("collectionMessage").textContent = error.message; }
        });
    }

    async function loadRecords() {
        $("recordHistory").innerHTML = '<p>Loading collection history…</p>';
        try {
            state.records = await api.request("/assignments/collections");
            $("recordHistory").innerHTML = state.records.length ? `<div class="tablewrap"><table><thead><tr><th>Assignment</th><th>Location</th><th>Weight</th><th>Collected</th></tr></thead><tbody>${state.records.map(r => `<tr><td>#${Number(r.assignment_id || "")}</td><td>${esc(r.bin_location || "Unknown location")}</td><td>${Number(r.collected_weight).toLocaleString()} ${esc(r.collected_weight_unit || "kg")}</td><td>${esc(r.collection_time || "")}</td></tr>`).join("")}</tbody></table></div>` : '<div class="empty-state">No collection records yet.</div>';
        } catch (error) { $("recordHistory").textContent = `Collection history unavailable: ${error.message}`; }
    }

    window.loadTasks = loadTasks;
    window.loadRecords = loadRecords;
    window.showDetails = showDetails;
    window.openRoute = () => {
        const destinations = state.tasks.filter(t => !["completed", "cancelled"].includes(t.status)).map(t => t.bin_location).filter(Boolean);
        if (!destinations.length) { toast("There are no active assignment locations."); return; }
        window.open(`https://www.google.com/maps/dir/?api=1&destination=${encodeURIComponent(destinations.at(-1))}&waypoints=${encodeURIComponent(destinations.slice(0, -1).join("|"))}`, "_blank", "noopener");
    };
    window.renderTasks = renderTasks;
    $("taskSearch").addEventListener("input", renderTasks);
    $("statusFilter").addEventListener("change", renderTasks);
    document.addEventListener("click", async event => {
        const button = event.target.closest("[data-task-action], [data-start-assignment]"); if (!button) return;
        if (button.dataset.startAssignment) {
            try { await api.request(`/assignments/${button.dataset.startAssignment}/start`, { method: "POST", body: {} }); toast("Collection started."); await loadTasks(); await showDetails(Number(button.dataset.startAssignment)); }
            catch (error) { toast(error.message); }
            return;
        }
        const id = Number(button.dataset.id);
        try {
            if (button.dataset.taskAction === "details") { await showDetails(id); return; }
            if (button.dataset.taskAction === "complete") { await showDetails(id); $("recordFormArea").scrollIntoView({ behavior: "smooth" }); return; }
            if (button.dataset.taskAction === "start") {
                await api.request(`/assignments/${id}/start`, { method: "POST", body: {} });
                toast(`Collection for assignment #${id} started.`);
                await loadTasks(); await showDetails(id); return;
            }
            await api.request(`/assignments/${id}/accept`, { method: "POST", body: {} });
            toast(`Assignment #${id} accepted.`);
            await loadTasks(); await showDetails(id);
        } catch (error) { toast(error.message); }
    });

    const themeButton = $("themeToggle");
    if (themeButton) themeButton.addEventListener("click", () => {
        const dark = document.body.classList.toggle("dark-theme");
        localStorage.setItem("nextcycle-worker-theme", dark ? "dark" : "light");
    });
    if (localStorage.getItem("nextcycle-worker-theme") === "dark") document.body.classList.add("dark-theme");

    api.request("/auth/me").then(user => {
        document.querySelectorAll(".driver-profile strong").forEach(node => node.textContent = user.full_name);
        const profileName = document.querySelector("#profile .profile-item strong"); if (profileName) profileName.textContent = user.full_name;
    }).catch(() => {});
    loadTasks(); loadRecords();
});
