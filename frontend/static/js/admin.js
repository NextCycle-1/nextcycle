document.addEventListener("DOMContentLoaded", () => {
    const api = window.NextCycleAPI;
    const $ = (selector, root = document) => root.querySelector(selector);
    const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[c]);
    const state = { reports: [], bins: [], workers: [], assignments: [], categories: [], charts: {}, maps: {} };
    const toast = message => {
        const box = $("#toastBox");
        if (box) { box.textContent = message; box.classList.add("show"); setTimeout(() => box.classList.remove("show"), 3200); }
    };
    window.toast = toast;
    const titles = { overview: "City Overview", reports: "Reports Management", bins: "Smart Bin Monitoring", workers: "Worker Management", collection: "Collection Management", priority: "EcoPriority", hotspots: "Hotspot Detection", analytics: "Analytics & Performance", settings: "Admin Settings" };
    window.showSection = id => {
        document.querySelectorAll(".section").forEach(section => section.classList.toggle("active", section.id === id));
        document.querySelectorAll("#nav a[data-target]").forEach(link => link.classList.toggle("active", link.dataset.target === id));
        $("#pageTitle").textContent = titles[id] || "Admin Dashboard";
        history.replaceState(null, "", `#${id}`);
        window.scrollTo({ top: 0, behavior: "smooth" });
        setTimeout(() => Object.values(state.maps).forEach(map => map.invalidateSize()), 100);
    };
    document.querySelectorAll("#nav a[data-target]").forEach(link => link.addEventListener("click", () => window.showSection(link.dataset.target)));
    document.querySelectorAll(".logout-btn").forEach(link => { link.href = "#"; link.dataset.logout = "true"; });
    [$("#overview .topactions .btn"), $("#overview .sectionhead button"), $("#reports .sectionhead button")].filter(Boolean).forEach(button => button.remove());
    $("#today").textContent = new Date().toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" });
    if ($("#reportsTable")) $("#reportsTable").innerHTML = '<tr><td colspan="7">Loading reports…</td></tr>';
    if ($("#binList")) $("#binList").innerHTML = '<p class="muted">Loading smart bins…</p>';
    if ($("#workerList")) $("#workerList").innerHTML = '<p class="muted">Loading workers…</p>';
    if ($("#routesTable")) $("#routesTable").innerHTML = '<tr><td colspan="7">Loading assignments…</td></tr>';
    if (window.lucide) window.lucide.createIcons();

    async function safeLoad(path, fallback) {
        try { return await api.request(path); }
        catch (error) { toast(`${path}: ${error.message}`); return fallback; }
    }
    function categoryName(id) { return state.categories.find(c => Number(c.id) === Number(id))?.name || "Uncategorized"; }
    function displayStatus(status) { return String(status || "unknown").replaceAll("_", " "); }

    function setMetric(section, index, value) {
        const node = document.querySelectorAll(`${section} .grid.stats .statnum`)[index];
        if (node) node.textContent = value;
    }
    function renderReports() {
        const q = ($("#reportSearch")?.value || "").toLowerCase();
        const filter = ($("#reportStatus")?.value || "").toLowerCase().replaceAll(" ", "_");
        const rows = state.reports.filter(r => `${r.id} ${r.location} ${categoryName(r.category_id)}`.toLowerCase().includes(q) && (!filter || r.status === filter));
        const tbody = $("#reportsTable");
        const overview = $("#overviewReports");
        const rowHTML = report => {
            const assignment = state.assignments.find(a => Number(a.waste_record_id) === Number(report.id));
            const action = report.status === "pending"
                ? `<button class="btn small" data-report-action="verify" data-id="${report.id}">Verify</button> <button class="btn small secondary" data-report-action="reject" data-id="${report.id}">Reject</button>`
                : report.status === "verified" && !assignment
                    ? `<button class="btn small" data-report-action="assign" data-id="${report.id}">Assign worker</button>`
                    : assignment ? `Assignment #${assignment.id} · ${esc(displayStatus(assignment.status))}` : esc(displayStatus(report.status));
            return `<tr><td>#${Number(report.id)}</td><td>${esc(report.location)}</td><td>${esc(categoryName(report.category_id))}</td><td>${esc(displayStatus(report.status))}</td><td>${esc(assignment?.worker_name || "Unassigned")}</td><td>${report.image_url ? `<a href="${esc(report.image_url)}" target="_blank" rel="noopener">View image</a>` : "—"}</td><td>${action}</td></tr>`;
        };
        if (tbody) tbody.innerHTML = rows.length ? rows.map(rowHTML).join("") : '<tr><td colspan="7">No reports match this filter.</td></tr>';
        if (overview) overview.innerHTML = state.reports.slice(0, 5).map(rowHTML).join("") || '<tr><td colspan="7">No reports yet.</td></tr>';
    }
    window.renderReports = renderReports;

    function renderBins() {
        const node = $("#binList");
        if (!node) return;
        if (!state.bins.length) { node.innerHTML = '<div class="empty-state">No smart bins are registered.</div>'; return; }
        node.innerHTML = state.bins.map(bin => `<div class="binitem"><div><strong>Bin #${Number(bin.id)} · ${esc(bin.location)}</strong><p>${bin.latitude == null ? "Coordinates not set" : `${Number(bin.latitude).toFixed(4)}, ${Number(bin.longitude).toFixed(4)}`} · ${bin.reading_source === "simulated" ? "Simulated reading" : esc(bin.reading_source || "source unknown")}</p></div><div class="filllevel"><strong>${Number(bin.fill_level)}% full</strong><div class="bar ${bin.fill_level >= 70 ? "orange" : ""}"><span style="width:${Math.max(0, Math.min(100, Number(bin.fill_level)))}%"></span></div></div><button class="btn small secondary" data-bin-reading="${bin.id}">Record reading</button></div>`).join("");
    }

    function renderMaps(hotspots = []) {
        if (!window.L) return;
        [["adminBinMap", state.bins.filter(b => b.latitude != null && b.longitude != null), "location", "fill_level"],
         ["adminBinsMap", state.bins.filter(b => b.latitude != null && b.longitude != null), "location", "fill_level"],
         ["adminHotspotMap", hotspots.filter(h => h.latitude != null && h.longitude != null), "location", "report_count"]].forEach(([id, points, labelKey, valueKey]) => {
            const node = document.getElementById(id);
            if (!node || !points.length || node.dataset.mapReady) return;
            node.textContent = "";
            const map = L.map(node).setView([Number(points[0].latitude), Number(points[0].longitude)], 12);
            L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap contributors" }).addTo(map);
            const bounds = [];
            points.forEach(point => {
                const location = [Number(point.latitude), Number(point.longitude)];
                bounds.push(location);
                L.marker(location).addTo(map).bindPopup(`${esc(point[labelKey])}<br>${valueKey === "fill_level" ? `${Number(point[valueKey])}% full` : `${Number(point[valueKey])} reports`}`);
            });
            if (bounds.length > 1) map.fitBounds(bounds, { padding: [20, 20] });
            state.maps[id] = map;
            node.dataset.mapReady = "true";
            setTimeout(() => map.invalidateSize(), 50);
        });
    }

    function renderWorkers() {
        const node = $("#workerList");
        if (!node) return;
        if (!state.workers.length) { node.innerHTML = '<div class="empty-state">No workers are registered.</div>'; return; }
        node.innerHTML = state.workers.map(worker => {
            const active = worker.active === 1 || worker.active === true;
            const count = state.assignments.filter(a => Number(a.worker_id) === Number(worker.id) && !["completed", "cancelled"].includes(a.status)).length;
            return `<div class="workeritem"><div class="avatar">${esc(worker.full_name.split(/\s+/).map(x => x[0]).join("").slice(0, 2))}</div><div style="flex:1"><strong>${esc(worker.full_name)}</strong><p>${esc(worker.email)} · ${count} active assignments</p></div><span class="status">${active ? "Active" : "Inactive"}</span><button class="btn small secondary" data-worker-active="${worker.id}" data-active="${active ? "false" : "true"}">${active ? "Deactivate" : "Activate"}</button></div>`;
        }).join("");
        const count = $("#workerCount"); if (count) count.textContent = state.workers.length;
    }

    function renderAssignments() {
        const node = $("#routesTable");
        if (!node) return;
        if (!state.assignments.length) { node.innerHTML = '<tr><td colspan="8">No collection assignments yet.</td></tr>'; return; }
        node.innerHTML = state.assignments.map(item => `<tr><td>#${Number(item.id)}</td><td>${esc(item.bin_location || `Bin #${item.bin_id}`)}</td><td>${esc(item.worker_name || `Worker #${item.worker_id}`)}</td><td>${esc(item.scheduled_for)}</td><td>${item.waste_record_id ? `Report #${Number(item.waste_record_id)}` : "—"}</td><td>${esc(displayStatus(item.status))}</td><td>${item.status !== "completed" && item.status !== "cancelled" ? `<button class="btn small secondary" data-cancel-assignment="${item.id}">Cancel</button>` : "—"}</td></tr>`).join("");
        const total = state.assignments.length;
        setMetric("#collection", 0, total);
        setMetric("#collection", 1, state.assignments.filter(a => a.status === "completed").length);
        setMetric("#collection", 2, state.assignments.filter(a => a.status === "in_progress").length);
        setMetric("#collection", 3, state.assignments.filter(a => ["assigned", "cancelled"].includes(a.status)).length);
    }

    function assignmentPanel() {
        const host = $("#reports .card");
        if (!host || $("#assignmentPanel")) return;
        const panel = document.createElement("form");
        panel.id = "assignmentPanel";
        panel.className = "card";
        panel.style.marginTop = "16px";
        panel.innerHTML = `<h3>Assign a verified report</h3><p id="assignmentHint">Select Assign worker on a verified report.</p><input type="hidden" id="assignmentReportId"><div class="filters"><select id="assignmentWorker" required><option value="">Select active worker</option></select><select id="assignmentBin" required><option value="">Select bin</option></select><input id="assignmentSchedule" type="datetime-local" required><button class="btn" type="submit">Create assignment</button></div><p id="assignmentMessage" role="status"></p>`;
        host.after(panel);
        panel.addEventListener("submit", async event => {
            event.preventDefault();
            const report = state.reports.find(r => Number(r.id) === Number($("#assignmentReportId").value));
            if (!report || report.status !== "verified") { toast("Only verified reports can be assigned."); return; }
            const data = {
                waste_record_id: Number(report.id),
                worker_id: Number($("#assignmentWorker").value),
                bin_id: Number($("#assignmentBin").value),
                scheduled_for: new Date($("#assignmentSchedule").value).toISOString()
            };
            try {
                await api.request("/assignments", { method: "POST", body: data });
                $("#assignmentMessage").textContent = "Assignment created.";
                await reloadOperationalData();
            } catch (error) { $("#assignmentMessage").textContent = error.message; }
        });
    }

    function fillAssignmentPanel(reportId) {
        const report = state.reports.find(r => Number(r.id) === Number(reportId));
        if (!report || report.status !== "verified") { toast("Verify the report before assigning it."); return; }
        $("#assignmentReportId").value = report.id;
        $("#assignmentHint").textContent = `Report #${report.id} · ${report.location}`;
        $("#assignmentWorker").innerHTML = '<option value="">Select active worker</option>' + state.workers.filter(w => w.active === 1 || w.active === true).map(w => `<option value="${w.id}">${esc(w.full_name)}</option>`).join("");
        $("#assignmentBin").innerHTML = '<option value="">Select bin</option>' + state.bins.map(b => `<option value="${b.id}" ${Number(report.bin_id) === Number(b.id) ? "selected" : ""}>#${b.id} · ${esc(b.location)}</option>`).join("");
        const date = new Date(Date.now() + 60 * 60 * 1000); date.setMinutes(date.getMinutes() - date.getTimezoneOffset());
        $("#assignmentSchedule").value = date.toISOString().slice(0, 16);
        window.showSection("reports");
        $("#assignmentPanel").scrollIntoView({ behavior: "smooth" });
    }

    async function renderAnalytics() {
        const [data, circularity, priority, hotspots, forecast] = await Promise.all([
            safeLoad("/admin/analytics", null), safeLoad("/admin/circularity", null),
            safeLoad("/admin/ecopriority", { items: [] }), safeLoad("/admin/hotspots", { items: [] }),
            safeLoad("/admin/waste-forecast", { status: "unavailable" })
        ]);
        if (circularity) {
            const node = $("#circularitySummary");
            if (node) node.textContent = circularity.score == null ? `Score unavailable: ${circularity.status}` : `${circularity.score}% · ${circularity.collected_weight_kg} kg collected / ${circularity.recycled_quantity_kg} kg recycled`;
        }
        const pNode = $("#priorityList");
        if (pNode) pNode.innerHTML = priority.items.length ? priority.items.slice(0, 12).map((item, i) => `<div class="binitem"><div class="priority"><span class="rank">${i + 1}</span><div class="prioritytext"><strong>Bin #${Number(item.id)} · ${esc(item.location)}</strong><p>Score ${item.score} · ${Number(item.fill_level)}% full · ${Number(item.pending_reports)} pending reports · ${item.reading_source === "simulated" ? "simulated reading" : esc(item.reading_source)}</p></div></div><span class="status ${item.level === "urgent" ? "urgent" : "pending"}">${esc(item.level)}</span></div>`).join("") : '<p class="empty-state">No priority results are available.</p>';
        const hNode = $("#hotspotList");
        if (hNode) hNode.innerHTML = hotspots.items.length ? hotspots.items.map(h => `<div class="binitem"><div><strong>${esc(h.location)}</strong><p>${h.report_count} reports in the last 30 days · ${h.pending_count} pending</p></div><span class="status urgent">Intensity ${Math.round(h.intensity * 100)}%</span></div>`).join("") : '<p class="empty-state">No hotspot met the minimum report threshold.</p>';
        const hotspotStats = document.querySelectorAll("#hotspots .grid.stats .statnum");
        if (hotspotStats[0]) hotspotStats[0].textContent = hotspots.items.length;
        if (hotspotStats[1]) hotspotStats[1].textContent = hotspots.items.reduce((n, h) => n + Number(h.report_count), 0);
        if (hotspotStats[2]) hotspotStats[2].textContent = "—";
        if (hotspotStats[3]) hotspotStats[3].textContent = "—";
        renderMaps(hotspots.items || []);
        if (data) {
            drawCharts(data);
            const sums = data.collections_daily || [];
            const collected = sums.reduce((n, row) => n + Number(row.collected_weight_kg || 0), 0);
            const unknown = sums.reduce((n, row) => n + Number(row.unknown_unit_records || 0), 0);
            const analyticStats = document.querySelectorAll("#analytics .grid.stats .statnum");
            if (analyticStats[0]) analyticStats[0].textContent = `${collected.toFixed(1)} kg`;
            if (analyticStats[1]) analyticStats[1].textContent = circularity?.score == null ? (circularity?.status || "—") : `${circularity.score}%`;
            if (analyticStats[2]) analyticStats[2].textContent = (data.reports_by_status || []).reduce((n, row) => n + Number(row.count), 0);
            if (analyticStats[3]) analyticStats[3].textContent = unknown;
        }
        const forecastNode = $("#wasteForecastSummary");
        if (forecastNode) forecastNode.textContent = forecast.status === "available"
            ? `Report-count trend: ${forecast.forecast.map(x => `${x.week_start}: ${x.predicted_reports}`).join(" · ")}`
            : `Forecast unavailable: ${forecast.status || "insufficient data"}. This API forecasts report counts, not waste mass.`;
    }

    function drawCharts(data) {
        if (!window.Chart) return;
        const options = { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: "bottom" } } };
        const make = (id, type, labels, label, values, color) => {
            const canvas = document.getElementById(id); if (!canvas) return;
            if (state.charts[id]) state.charts[id].destroy();
            state.charts[id] = new Chart(canvas, { type, data: { labels, datasets: [{ label, data: values, backgroundColor: color, borderColor: color }] }, options });
        };
        const reportsByCategory = data.reports_by_category || [];
        const collections = data.collections_daily || [];
        make("categoryChart", "doughnut", reportsByCategory.map(x => x.name), "Reports", reportsByCategory.map(x => x.count), ["#35d0b0", "#6da8ff", "#ffb454", "#b49aff", "#ff6b7a"]);
        make("collectionChart", "bar", collections.map(x => x.date), "Collected kg", collections.map(x => x.collected_weight_kg), "#35d0b0");
        make("wasteChart", "line", collections.map(x => x.date), "Collected kg", collections.map(x => x.collected_weight_kg), "#35d0b0");
        const statuses = data.reports_by_status || [];
        make("performanceChart", "bar", statuses.map(x => displayStatus(x.status)), "Reports", statuses.map(x => x.count), "#6da8ff");
        const recycling = data.recycling_by_category || [];
        make("recyclingChart", "bar", recycling.map(x => x.name), "Processed recycled kg", recycling.map(x => x.processed_quantity_kg), "#35d0b0");
    }

    async function reloadOperationalData() {
        const results = await Promise.all([
            safeLoad("/admin/dashboard", {}), safeLoad("/reports", []), safeLoad("/bins", []),
            safeLoad("/admin/workers", []), safeLoad("/assignments", []), safeLoad("/categories", [])
        ]);
        const [dashboard, reports, bins, workers, assignments, categories] = results;
        state.reports = Array.isArray(reports) ? reports : [];
        state.bins = Array.isArray(bins) ? bins : [];
        state.workers = Array.isArray(workers) ? workers : [];
        state.assignments = Array.isArray(assignments) ? assignments : [];
        state.categories = Array.isArray(categories) ? categories : [];
        setMetric("#overview", 0, dashboard.reports?.total ?? state.reports.length);
        setMetric("#overview", 1, dashboard.reports?.pending ?? state.reports.filter(r => r.status === "pending").length);
        setMetric("#overview", 2, dashboard.bins?.total ?? state.bins.length);
        setMetric("#overview", 3, dashboard.active_assignments ?? state.assignments.filter(a => ["assigned", "in_progress"].includes(a.status)).length);
        const critical = dashboard.bins?.critical ?? state.bins.filter(b => Number(b.fill_level) >= 90).length;
        if ($("#criticalBinCount")) $("#criticalBinCount").textContent = `${critical} critical bins`;
        const prioritiesPanel = document.querySelectorAll("#overview .grid.two")[1]?.children[1];
        if (prioritiesPanel) {
            const rows = prioritiesPanel.querySelectorAll(".progressrow");
            const values = [dashboard.reports?.pending ?? 0, state.bins.filter(b => Number(b.fill_level) >= 80).length, dashboard.active_assignments ?? 0];
            rows.forEach((row, i) => { const strong = row.querySelector("strong"); if (strong) strong.textContent = values[i] ?? 0; const bar = row.querySelector(".bar span"); if (bar) bar.style.width = `${Math.min(100, Number(values[i] || 0) * 10)}%`; });
        }
        const workerMetric = $("#workers .grid.stats .statnum"); if (workerMetric) workerMetric.textContent = state.workers.length;
        const workerStats = document.querySelectorAll("#workers .grid.stats .statnum");
        if (workerStats[1]) workerStats[1].textContent = state.workers.filter(w => w.active === 1 || w.active === true).length;
        if (workerStats[2]) workerStats[2].textContent = state.assignments.filter(a => a.status === "assigned").length;
        if (workerStats[3]) workerStats[3].textContent = state.assignments.filter(a => a.status === "completed").length;
        setMetric("#bins", 0, state.bins.length);
        setMetric("#bins", 1, state.bins.filter(b => Number(b.fill_level) < 75).length);
        setMetric("#bins", 2, state.bins.filter(b => Number(b.fill_level) >= 75 && Number(b.fill_level) < 90).length);
        setMetric("#bins", 3, state.bins.filter(b => Number(b.fill_level) >= 90).length);
        renderReports(); renderBins(); renderWorkers(); renderAssignments(); assignmentPanel();
        await renderAnalytics();
    }

    document.addEventListener("input", event => { if (event.target.id === "reportSearch") renderReports(); });
    document.addEventListener("change", event => { if (event.target.id === "reportStatus") renderReports(); });
    document.addEventListener("click", async event => {
        const button = event.target.closest("[data-report-action], [data-bin-reading], [data-worker-active], [data-cancel-assignment]");
        if (!button) return;
        try {
            if (button.dataset.reportAction === "verify" || button.dataset.reportAction === "reject") {
                const status = button.dataset.reportAction === "verify" ? "verified" : "rejected";
                await api.request(`/reports/${button.dataset.id}/status`, { method: "PATCH", body: { status } });
                toast(`Report ${button.dataset.id} ${status}.`);
                await reloadOperationalData();
            } else if (button.dataset.reportAction === "assign") fillAssignmentPanel(button.dataset.id);
            else if (button.dataset.binReading) {
                const raw = window.prompt("Enter current fill level (0–100). Mark source as simulated only if this is a simulated reading.");
                if (raw === null) return;
                const source = window.prompt("Reading source: manual, device, or simulated", "manual");
                await api.request(`/bins/${button.dataset.binReading}/readings`, { method: "POST", body: { fill_level: Number(raw), source: source || "manual" } });
                await reloadOperationalData();
            } else if (button.dataset.workerActive) {
                await api.request(`/admin/workers/${button.dataset.workerActive}/active`, { method: "PATCH", body: { active: button.dataset.active === "true" } });
                await reloadOperationalData();
            } else if (button.dataset.cancelAssignment) {
                await api.request(`/assignments/${button.dataset.cancelAssignment}/status`, { method: "PATCH", body: { status: "cancelled" } });
                await reloadOperationalData();
            }
        } catch (error) { toast(error.message); }
    });

    const workerForm = document.createElement("form");
    workerForm.id = "createWorkerForm"; workerForm.className = "card"; workerForm.style.marginTop = "14px";
    workerForm.innerHTML = '<h3>Create worker account</h3><div class="filters"><input name="full_name" placeholder="Full name" required maxlength="100"><input name="email" type="email" placeholder="Email" required maxlength="254"><input name="password" type="password" placeholder="Initial password (10+ characters)" required minlength="10" maxlength="256"><button class="btn" type="submit">Create worker</button></div><p role="status"></p>';
    $("#workers .sectionhead").after(workerForm);
    workerForm.addEventListener("submit", async event => {
        event.preventDefault(); const form = new FormData(workerForm);
        try { await api.request("/admin/workers", { method: "POST", body: Object.fromEntries(form.entries()) }); workerForm.querySelector("p").textContent = "Worker account created."; workerForm.reset(); await reloadOperationalData(); }
        catch (error) { workerForm.querySelector("p").textContent = error.message; }
    });
    const addWorkerButton = $("#workers .sectionhead button");
    if (addWorkerButton) { addWorkerButton.removeAttribute("onclick"); addWorkerButton.addEventListener("click", () => workerForm.scrollIntoView({ behavior: "smooth" })); }
    const oldWorkerForm = $("#workerForm"); if (oldWorkerForm) oldWorkerForm.remove();
    const oldHotspotList = $("#hotspots .grid.two .binlist"); if (oldHotspotList) oldHotspotList.remove();
    const statusSelect = $("#reportStatus");
    if (statusSelect) statusSelect.innerHTML = '<option value="">All statuses</option><option value="pending">Pending</option><option value="verified">Verified</option><option value="rejected">Rejected</option><option value="assigned">Assigned</option><option value="in_progress">In progress</option><option value="collected">Collected</option>';
    const prioritySelect = $("#reportPriority"); if (prioritySelect) prioritySelect.remove();

    const binForm = document.createElement("form");
    binForm.id = "createBinForm"; binForm.className = "card"; binForm.style.marginTop = "14px";
    binForm.innerHTML = '<h3>Register smart bin</h3><div class="filters"><input name="location" placeholder="Location" required maxlength="250"><input name="capacity" type="number" min="0.1" step="0.1" placeholder="Capacity" required><input name="latitude" type="number" step="any" placeholder="Latitude (optional)"><input name="longitude" type="number" step="any" placeholder="Longitude (optional)"><button class="btn" type="submit">Register bin</button></div><p role="status">New bin readings are marked simulated until a device is connected.</p>';
    $("#bins .sectionhead").after(binForm);
    binForm.addEventListener("submit", async event => {
        event.preventDefault(); const fields = Object.fromEntries(new FormData(binForm).entries());
        ["capacity", "latitude", "longitude"].forEach(key => { if (fields[key] === "") delete fields[key]; else if (fields[key] !== undefined) fields[key] = Number(fields[key]); });
        try { await api.request("/admin/bins", { method: "POST", body: fields }); binForm.querySelector("p").textContent = "Bin registered."; binForm.reset(); await reloadOperationalData(); }
        catch (error) { binForm.querySelector("p").textContent = error.message; }
    });
    const registerBinButton = $("#bins .sectionhead button");
    if (registerBinButton) { registerBinButton.removeAttribute("onclick"); registerBinButton.addEventListener("click", () => binForm.scrollIntoView({ behavior: "smooth" })); }

    document.querySelectorAll('[onclick*="toast("]').forEach(node => { node.removeAttribute("onclick"); node.disabled = true; node.title = "This action is not available through the current API."; });
    const routeButton = $("#collection .sectionhead button");
    if (routeButton) { routeButton.removeAttribute("onclick"); routeButton.textContent = "Assign verified reports"; routeButton.addEventListener("click", () => { window.showSection("reports"); $("#assignmentPanel").scrollIntoView({ behavior: "smooth" }); }); }
    const recalcButton = $("#hotspots .sectionhead button");
    if (recalcButton) { recalcButton.removeAttribute("onclick"); recalcButton.addEventListener("click", renderAnalytics); }
    document.querySelectorAll("#analytics .grid.stats .trend").forEach(node => { node.textContent = "Database aggregate"; });
    const settingsSection = $("#settings");
    if (settingsSection) {
        settingsSection.innerHTML = '<div class="sectionhead"><div><h2>Admin Settings</h2><p>Account and operational settings are not exposed by the current API.</p></div></div><div class="card">No settings are stored from this page.</div>';
    }
    const circularityPanel = document.createElement("p"); circularityPanel.id = "circularitySummary"; circularityPanel.className = "muted";
    const analyticsSection = $("#analytics .sectionhead"); if (analyticsSection) analyticsSection.after(circularityPanel);
    const analyticsGrid = $("#analytics .grid.two");
    if (analyticsGrid) {
        const card = document.createElement("div"); card.className = "card"; card.innerHTML = '<div class="cardtitle"><h3>Processed recycling by category</h3><span>Kilograms</span></div><div class="chartbox"><canvas id="recyclingChart"></canvas></div>';
        analyticsGrid.after(card);
        const forecastCard = document.createElement("div"); forecastCard.id = "wasteForecastSummary"; forecastCard.className = "card muted"; forecastCard.style.marginTop = "16px"; forecastCard.textContent = "Loading report trend forecast…";
        card.after(forecastCard);
    }
    reloadOperationalData();
    if (location.hash && titles[location.hash.slice(1)]) window.showSection(location.hash.slice(1));
});
