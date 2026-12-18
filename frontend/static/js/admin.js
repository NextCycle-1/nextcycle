document.addEventListener("DOMContentLoaded", () => {
    const api = window.NextCycleAPI;
    const $ = (selector, root = document) => root.querySelector(selector);
    const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[c]);
    const state = { reports: [], bins: [], workers: [], assignments: [], categories: [], charts: {}, maps: {}, mapLayers: {}, recyclingPerformance: null, recyclingTrendMode: "daily", routePreview: null, classifying: new Set() };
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
    if ($("#reportsTable")) $("#reportsTable").innerHTML = '<tr><td colspan="8">Loading reports…</td></tr>';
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
            const classification = report.classification;
            let ai = '<span class="badge">Not analysed</span>';
            if (classification) {
                const confidence = Number(classification.confidence);
                const predicted = Number(classification.category_id);
                const confidenceText = Number.isFinite(confidence) ? (confidence * 100).toFixed(1) + "% confidence" : "Confidence unavailable";
                const comparison = report.category_id == null ? "" : Number(report.category_id) === predicted
                    ? '<span class="badge success">Match</span>' : '<span class="badge danger">Category mismatch</span>';
                const review = Number.isFinite(confidence) && confidence < 0.60
                    ? '<span class="badge danger">Manual review required</span>'
                    : Number.isFinite(confidence) && confidence < 0.80
                        ? '<span class="badge warning">Tentative</span>'
                        : Number.isFinite(confidence) ? '<span class="badge success">Higher confidence</span>' : "";
                ai = '<div class="ai-analysis"><strong>' + esc(categoryName(predicted)) + '</strong><span>' + confidenceText + '</span>' + comparison + review + '<small>Prediction only; not verified truth.</small></div>';
            } else if (report.image_url) {
                const busy = state.classifying.has(Number(report.id));
                ai = '<span class="badge">Not analysed</span><button class="btn small secondary" data-report-action="classify" data-id="' + Number(report.id) + '" ' + (busy ? "disabled" : "") + '>' + (busy ? "Analysing�" : "Run AI analysis") + '</button>';
            }
            const action = report.status === "pending"
                ? `<button class="btn small" data-report-action="verify" data-id="${report.id}">Verify</button> <button class="btn small secondary" data-report-action="reject" data-id="${report.id}">Reject</button>`
                : report.status === "verified" && !assignment
                    ? `<button class="btn small" data-report-action="assign" data-id="${report.id}">Assign worker</button>`
                    : assignment ? `Assignment #${assignment.id} · ${esc(displayStatus(assignment.status))}` : esc(displayStatus(report.status));
            return `<tr><td>#${Number(report.id)}</td><td>${esc(report.location)}</td><td>${esc(categoryName(report.category_id))}</td><td>${esc(displayStatus(report.status))}</td><td>${esc(assignment?.worker_name || "Unassigned")}</td><td>${report.image_url ? `<a href="${esc(report.image_url)}" target="_blank" rel="noopener">View image</a>` : "—"}</td><td>${ai}</td><td>${action}</td></tr>`;
        };
        if (tbody) tbody.innerHTML = rows.length ? rows.map(rowHTML).join("") : '<tr><td colspan="8">No reports match this filter.</td></tr>';
        if (overview) overview.innerHTML = state.reports.slice(0, 5).map(rowHTML).join("") || '<tr><td colspan="8">No reports yet.</td></tr>';
    }
    window.renderReports = renderReports;

    function validCoords(item) {
        if (!item || item.latitude == null || item.longitude == null || item.latitude === "" || item.longitude === "") return null;
        const lat = Number(item.latitude);
        const lon = Number(item.longitude);
        if (!Number.isFinite(lat) || !Number.isFinite(lon) || lat < -90 || lat > 90 || lon < -180 || lon > 180) return null;
        return [lat, lon];
    }

    function binFillColor(fillLevel) {
        const fill = Number(fillLevel);
        if (fill >= 90) return "#e94f67";
        if (fill >= 75) return "#e99a28";
        return "#0eaa91";
    }

    function renderBins() {
        const node = $("#binList");
        if (!node) return;
        if (!state.bins.length) { node.innerHTML = '<div class="empty-state">No smart bins are registered.</div>'; return; }
        node.innerHTML = state.bins.map(bin => {
            const coords = validCoords(bin);
            const coordText = coords
                ? `${coords[0].toFixed(4)}, ${coords[1].toFixed(4)}`
                : (bin.latitude == null && bin.longitude == null ? "Coordinates not set" : "Invalid coordinates");
            return `<div class="binitem"><div><strong>Bin #${Number(bin.id)} · ${esc(bin.location)}</strong><p>${coordText} · ${bin.reading_source === "simulated" ? "Simulated reading" : esc(bin.reading_source || "source unknown")}</p></div><div class="filllevel"><strong>${Number(bin.fill_level)}% full</strong><div class="bar ${bin.fill_level >= 70 ? "orange" : ""}"><span style="width:${Math.max(0, Math.min(100, Number(bin.fill_level)))}%"></span></div></div><button class="btn small secondary" data-bin-reading="${bin.id}">Record reading</button></div>`;
        }).join("");
    }

    function renderMaps(hotspots = []) {
        const validBins = state.bins
            .map(item => ({ item, coords: validCoords(item) }))
            .filter(entry => entry.coords !== null);
        const validReports = state.reports
            .map(item => ({ item, coords: validCoords(item) }))
            .filter(entry => entry.coords !== null);
        const validHotspots = (Array.isArray(hotspots) ? hotspots : [])
            .map(item => ({ item, coords: validCoords(item) }))
            .filter(entry => entry.coords !== null);
        const missingBins = state.bins.length - validBins.length;
        const missingReports = state.reports.length - validReports.length;

        const overviewMeta = $("#adminBinMapMeta");
        if (overviewMeta) {
            overviewMeta.textContent = `Mapped: ${validBins.length} bin(s), ${validReports.length} report(s) · Without valid coordinates: ${missingBins} bin(s), ${missingReports} report(s).`;
        }
        const binsMeta = $("#adminBinsMapMeta");
        if (binsMeta) {
            binsMeta.textContent = `Mapped: ${validBins.length} bin(s) · Without valid coordinates: ${missingBins} bin(s).`;
        }
        const hotspotMeta = $("#adminHotspotMapMeta");
        if (hotspotMeta) {
            hotspotMeta.textContent = `Mapped: ${validHotspots.length} hotspot(s), ${validReports.length} report(s) · Reports without valid coordinates: ${missingReports}.`;
        }

        if (!window.L) return;

        function ensureMap(id, initialCoords, layerDefs) {
            const node = document.getElementById(id);
            if (!node) return null;
            if (!node.dataset.mapReady) {
                if (!initialCoords) return null;
                node.textContent = "";
                const map = L.map(node).setView(initialCoords, 12);
                L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap contributors" }).addTo(map);
                const layers = {};
                const overlays = {};
                layerDefs.forEach(def => {
                    const group = L.layerGroup().addTo(map);
                    layers[def.key] = group;
                    overlays[def.label] = group;
                });
                if (layerDefs.length > 1) {
                    L.control.layers(null, overlays, { collapsed: true }).addTo(map);
                }
                state.maps[id] = map;
                state.mapLayers[id] = layers;
                node.dataset.mapReady = "true";
                setTimeout(() => map.invalidateSize(), 50);
            }
            return { map: state.maps[id], layers: state.mapLayers[id] };
        }

        function addBinMarkers(layer, bounds) {
            validBins.forEach(({ item: bin, coords }) => {
                bounds.push(coords);
                const fill = Number(bin.fill_level);
                const color = binFillColor(fill);
                const sourceLabel = bin.reading_source === "simulated" ? "Simulated reading" : (bin.reading_source || "source unknown");
                const popup = `<strong>Bin #${Number(bin.id)} · ${esc(bin.location)}</strong><br>Fill level: ${Number.isFinite(fill) ? `${fill}%` : "Unavailable"}<br>Status: ${esc(displayStatus(bin.status))}<br>Source: ${esc(sourceLabel)}${bin.reading_at ? `<br>Updated: ${esc(bin.reading_at)}` : ""}`;
                L.circleMarker(coords, {
                    radius: 8, color: "#ffffff", fillColor: color, fillOpacity: 0.9, weight: 2
                }).addTo(layer).bindPopup(popup);
            });
        }

        function addReportMarkers(layer, bounds) {
            validReports.forEach(({ item: report, coords }) => {
                bounds.push(coords);
                const popup = `<strong>Report #${Number(report.id)} · ${esc(categoryName(report.category_id))}</strong><br>${esc(report.location)}<br>Status: ${esc(displayStatus(report.status))}${report.created_at ? `<br>Reported: ${esc(report.created_at)}` : ""}`;
                L.circleMarker(coords, {
                    radius: 5, color: "#1d4ed8", fillColor: "#4385ed", fillOpacity: 0.85, weight: 1.5
                }).addTo(layer).bindPopup(popup);
            });
        }

        function addHotspotMarkers(layer, bounds) {
            const colors = { critical: "#ff5b6e", high: "#ff9e45", medium: "#f3d45c", low: "#42d3ac" };
            validHotspots.forEach(({ item: point, coords }) => {
                bounds.push(coords);
                const color = colors[point.severity] || colors.low;
                const categories = (point.waste_categories || []).map(item => esc(item.name)).join(", ") || "Not recorded";
                const popup = `<strong>${esc(point.severity)} severity · ${Number(point.report_count)} reports</strong><br>${esc(point.location)}<br>Categories: ${categories}<br>Oldest: ${esc(point.oldest_report_at)}<br>Newest: ${esc(point.most_recent_report_at)}<br>${esc(point.explanation)}`;
                L.circleMarker(coords, {
                    radius: Math.min(15, 7 + Math.floor(Number(point.report_count) / 3)),
                    color, fillColor: color, fillOpacity: 0.78, weight: 2
                }).addTo(layer).bindPopup(popup);
            });
        }

        function fitMap(map, bounds) {
            if (bounds.length > 1) map.fitBounds(bounds, { padding: [20, 20] });
            else if (bounds.length === 1) map.setView(bounds[0], 14);
        }

        const overviewEntry = ensureMap(
            "adminBinMap",
            validBins[0]?.coords || validReports[0]?.coords || null,
            [{ key: "bins", label: "Smart bins" }, { key: "reports", label: "Waste reports" }, { key: "route", label: "Route preview" }]
        );
        if (overviewEntry) {
            overviewEntry.layers.bins.clearLayers();
            overviewEntry.layers.reports.clearLayers();
            const bounds = [];
            addBinMarkers(overviewEntry.layers.bins, bounds);
            addReportMarkers(overviewEntry.layers.reports, bounds);
            if (state.routePreview && overviewEntry.layers.route) {
                populateRouteLayer(overviewEntry.layers.route, state.routePreview, bounds);
            }
            fitMap(overviewEntry.map, bounds);
        }

        const binsEntry = ensureMap(
            "adminBinsMap",
            validBins[0]?.coords || null,
            [{ key: "bins", label: "Smart bins" }]
        );
        if (binsEntry) {
            binsEntry.layers.bins.clearLayers();
            const bounds = [];
            addBinMarkers(binsEntry.layers.bins, bounds);
            fitMap(binsEntry.map, bounds);
        }

        const hotspotEntry = ensureMap(
            "adminHotspotMap",
            validHotspots[0]?.coords || validReports[0]?.coords || null,
            [{ key: "hotspots", label: "Hotspots" }, { key: "reports", label: "Waste reports" }]
        );
        if (hotspotEntry) {
            hotspotEntry.layers.hotspots.clearLayers();
            hotspotEntry.layers.reports.clearLayers();
            const bounds = [];
            addReportMarkers(hotspotEntry.layers.reports, bounds);
            addHotspotMarkers(hotspotEntry.layers.hotspots, bounds);
            fitMap(hotspotEntry.map, bounds);
        }
    }

    function priorityColor(level) {
        if (level === "urgent") return "#e94f67";
        if (level === "high") return "#e99a28";
        if (level === "normal") return "#4385ed";
        return "#0eaa91";
    }

    function populateRouteLayer(layer, plan, bounds) {
        layer.clearLayers();
        const startCoords = plan?.start ? validCoords(plan.start) : null;
        const lineCoords = [];
        if (startCoords) {
            bounds.push(startCoords);
            lineCoords.push(startCoords);
            L.circleMarker(startCoords, {
                radius: 8, color: "#ffffff", fillColor: "#111827", fillOpacity: 1, weight: 2
            }).addTo(layer).bindPopup(`<strong>Start point</strong><br>${startCoords[0].toFixed(5)}, ${startCoords[1].toFixed(5)}`);
        }
        (plan?.items || []).forEach(stop => {
            const coords = validCoords(stop);
            if (!coords) return;
            bounds.push(coords);
            lineCoords.push(coords);
            const color = priorityColor(stop.priority_level);
            const icon = L.divIcon({
                className: "route-stop-marker",
                html: `<span class="route-stop-pin" style="background:${color}">${Number(stop.route_order)}</span>`,
                iconSize: [28, 28],
                iconAnchor: [14, 14]
            });
            const popup = `<strong>Stop ${Number(stop.route_order)} · Bin #${Number(stop.id)} · ${esc(stop.location)}</strong>`
                + `<br>Fill level: ${Number(stop.fill_level)}%`
                + `<br>EcoPriority: ${Number(stop.priority_score)} (${esc(stop.priority_level || "low")})`
                + `<br>Leg distance: ${Number(stop.distance_from_previous_km).toFixed(2)} km (straight-line)`
                + `<br>Cumulative: ${Number(stop.cumulative_distance_km).toFixed(2)} km`
                + `<br><em>Estimated straight-line route — not road navigation.</em>`;
            L.marker(coords, { icon }).addTo(layer).bindPopup(popup);
        });
        if (lineCoords.length > 1) {
            L.polyline(lineCoords, {
                color: "#0eaa91", weight: 3, dashArray: "6, 8", opacity: 0.9
            }).addTo(layer);
        }
    }

    function renderRoutePreview(plan) {
        state.routePreview = plan;
        const summary = $("#routePreviewSummary");
        const stopsNode = $("#routePreviewStops");
        const counts = plan.excluded_counts || {};
        const excludedText = `Excluded — missing coords: ${Number(counts.missing_coordinates || 0)}, invalid coords: ${Number(counts.invalid_coordinates || 0)}, below min fill: ${Number(counts.below_minimum_fill || 0)}, unavailable: ${Number(counts.unavailable_status || 0)}, over limit: ${Number(counts.over_limit || 0)}.`;
        const items = Array.isArray(plan.items) ? plan.items : [];
        if (summary) {
            summary.textContent = items.length
                ? `${items.length} stop(s) · Total: ${Number(plan.total_straight_line_km || 0).toFixed(2)} km · Estimated straight-line route — not road navigation. ${excludedText}`
                : `No eligible geolocated bins found (${displayStatus(plan.status)}). Estimated straight-line route — not road navigation. ${excludedText}`;
        }
        if (stopsNode) {
            stopsNode.innerHTML = items.length
                ? items.map(stop => {
                    const color = priorityColor(stop.priority_level);
                    return `<article class="binitem"><div class="priority"><span class="rank" style="background:${color};color:#fff">${Number(stop.route_order)}</span><div class="prioritytext"><strong>Bin #${Number(stop.id)} · ${esc(stop.location)}</strong><p>${Number(stop.latitude).toFixed(4)}, ${Number(stop.longitude).toFixed(4)} · ${Number(stop.fill_level)}% full · +${Number(stop.distance_from_previous_km).toFixed(2)} km (${Number(stop.cumulative_distance_km).toFixed(2)} km total)</p></div></div><span class="status" style="background:${color}22;color:${color}">Priority ${Number(stop.priority_score)} (${esc(stop.priority_level || "low")})</span></article>`;
                }).join("")
                : `<div class="empty-state">No eligible bins with valid coordinates met the minimum fill threshold (${Number(plan.minimum_fill)}%). ${esc(excludedText)}</div>`;
        }
        if (window.L) {
            const mapNode = document.getElementById("adminRoutePreviewMap");
            const initial = (items[0] && validCoords(items[0])) || (plan.start && validCoords(plan.start)) || null;
            if (mapNode && initial) {
                if (!mapNode.dataset.mapReady) {
                    mapNode.textContent = "";
                    const map = L.map(mapNode).setView(initial, 12);
                    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap contributors" }).addTo(map);
                    state.maps.adminRoutePreviewMap = map;
                    state.mapLayers.adminRoutePreviewMap = L.layerGroup().addTo(map);
                    mapNode.dataset.mapReady = "true";
                }
                const bounds = [];
                populateRouteLayer(state.mapLayers.adminRoutePreviewMap, plan, bounds);
                if (bounds.length > 1) state.maps.adminRoutePreviewMap.fitBounds(bounds, { padding: [24, 24] });
                else if (bounds.length === 1) state.maps.adminRoutePreviewMap.setView(bounds[0], 14);
                setTimeout(() => state.maps.adminRoutePreviewMap.invalidateSize(), 50);
            }
            if (state.maps.adminBinMap && state.mapLayers.adminBinMap?.route) {
                const bounds = [];
                populateRouteLayer(state.mapLayers.adminBinMap.route, plan, bounds);
            }
        }
    }

    async function previewCollectionRoute() {
        const latRaw = $("#routeStartLat")?.value?.trim();
        const lonRaw = $("#routeStartLon")?.value?.trim();
        const minFillRaw = $("#routeMinFill")?.value?.trim();
        const limitRaw = $("#routeLimit")?.value?.trim();
        const summary = $("#routePreviewSummary");
        const startCoords = validCoords({ latitude: latRaw, longitude: lonRaw });
        if (!startCoords) {
            if (summary) summary.textContent = "Enter valid numeric start latitude (-90 to 90) and longitude (-180 to 180) first, or click Use my location.";
            return;
        }
        const minimumFill = minFillRaw === "" ? 70 : Number(minFillRaw);
        const limit = limitRaw === "" ? 30 : Number(limitRaw);
        if (!Number.isFinite(minimumFill) || minimumFill < 0 || minimumFill > 100 || !Number.isInteger(limit) || limit < 1 || limit > 100) {
            if (summary) summary.textContent = "Minimum fill must be 0–100 and max stops must be an integer between 1 and 100.";
            return;
        }
        const btn = $("#previewRouteBtn");
        if (btn) btn.disabled = true;
        if (summary) summary.textContent = "Calculating estimated straight-line route…";
        try {
            const params = new URLSearchParams({
                latitude: String(startCoords[0]),
                longitude: String(startCoords[1]),
                minimum_fill: String(minimumFill),
                limit: String(limit)
            });
            const plan = await api.request(`/admin/route-plan?${params}`);
            renderRoutePreview(plan);
        } catch (error) {
            if (summary) summary.textContent = `Route preview unavailable: ${error.message}`;
        } finally {
            if (btn) btn.disabled = false;
        }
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

    function renderRecyclingPerformance(perf) {
        if (!perf) return;
        state.recyclingPerformance = perf;
        const summary = perf.summary || {};
        const statusBadge = $("#recyclingPerfStatus");
        if (statusBadge) {
            statusBadge.textContent = displayStatus(perf.status || "insufficient_data");
            statusBadge.className = perf.status === "available" ? "status" : (perf.status === "insufficient_data" ? "status neutral" : "status pending");
        }
        const warningBox = $("#recyclingWarnings");
        const warnings = Array.isArray(perf.data_quality_warnings) ? perf.data_quality_warnings : [];
        if (warningBox) {
            if (warnings.length) {
                warningBox.style.display = "block";
                warningBox.textContent = warnings.join(" ");
            } else {
                warningBox.style.display = "none";
                warningBox.textContent = "";
            }
        }
        if ($("#rpCollectedKg")) $("#rpCollectedKg").textContent = `${Number(summary.total_collected_mass_kg || 0).toFixed(2)} kg`;
        if ($("#rpCollectionCount")) $("#rpCollectionCount").textContent = `${Number(summary.collection_records || 0)} collection record(s)`;
        if ($("#rpProcessedKg")) $("#rpProcessedKg").textContent = `${Number(summary.total_processed_recycled_mass_kg || 0).toFixed(2)} kg`;
        if ($("#rpUnprocessedKg")) $("#rpUnprocessedKg").textContent = `Unprocessed (excluded): ${Number(summary.total_unprocessed_quantity_kg || 0).toFixed(2)} kg`;
        if ($("#rpRate")) {
            $("#rpRate").textContent = summary.recycling_rate == null ? "Unavailable" : `${Number(summary.recycling_rate).toFixed(2)}%`;
        }
        if ($("#rpRateNote")) {
            $("#rpRateNote").textContent = summary.recycling_rate == null
                ? `Status: ${displayStatus(summary.recycling_rate_status || "insufficient_data")}`
                : "Processed kg ÷ collected kg × 100";
        }
        if ($("#rpRecordCounts")) {
            $("#rpRecordCounts").textContent = `${Number(summary.processed_records || 0)} / ${Number(summary.unprocessed_records || 0)}`;
        }
        if ($("#rpUnknownUnits")) {
            $("#rpUnknownUnits").textContent = `Unknown units: ${Number(summary.unknown_unit_records || 0)} (${Number(summary.unknown_unit_collection_records || 0)} collection, ${Number(summary.unknown_unit_recycling_records || 0)} recycling)`;
        }

        const catRows = (perf.category_performance || []).filter(item => Number(item.total_quantity_kg) > 0 || Number(item.processed_records) > 0 || Number(item.unprocessed_records) > 0);
        const catWrap = $("#rpCategoryChartWrap");
        const catEmpty = $("#rpCategoryEmpty");
        if (state.charts.recyclingCategoryPerfChart) {
            state.charts.recyclingCategoryPerfChart.destroy();
            delete state.charts.recyclingCategoryPerfChart;
        }
        if (!catRows.length) {
            if (catWrap) catWrap.style.display = "none";
            if (catEmpty) catEmpty.style.display = "block";
        } else {
            if (catWrap) catWrap.style.display = "block";
            if (catEmpty) catEmpty.style.display = "none";
            const catCanvas = document.getElementById("recyclingCategoryPerfChart");
            if (window.Chart && catCanvas) {
                state.charts.recyclingCategoryPerfChart = new Chart(catCanvas, {
                    type: "bar",
                    data: {
                        labels: catRows.map(x => x.name),
                        datasets: [
                            { label: "Processed (kg)", data: catRows.map(x => Number(x.processed_quantity_kg || 0)), backgroundColor: "#0eaa91" },
                            { label: "Unprocessed (kg)", data: catRows.map(x => Number(x.unprocessed_quantity_kg || 0)), backgroundColor: "#e99a28" }
                        ]
                    },
                    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: "bottom" } } }
                });
            }
        }
        renderRecyclingTrendChart();
    }

    function renderRecyclingTrendChart() {
        const perf = state.recyclingPerformance;
        if (!perf) return;
        const mode = state.recyclingTrendMode === "weekly" ? "weekly" : "daily";
        const dailyBtn = $("#rpTrendDailyBtn");
        const weeklyBtn = $("#rpTrendWeeklyBtn");
        if (dailyBtn) dailyBtn.className = mode === "daily" ? "btn small" : "btn small secondary";
        if (weeklyBtn) weeklyBtn.className = mode === "weekly" ? "btn small" : "btn small secondary";
        const rows = mode === "weekly" ? (perf.weekly_trends || []) : (perf.daily_trends || []);
        const wrap = $("#rpTrendChartWrap");
        const empty = $("#rpTrendEmpty");
        if (state.charts.recyclingTrendChart) {
            state.charts.recyclingTrendChart.destroy();
            delete state.charts.recyclingTrendChart;
        }
        if (!rows.length) {
            if (wrap) wrap.style.display = "none";
            if (empty) empty.style.display = "block";
            return;
        }
        if (wrap) wrap.style.display = "block";
        if (empty) empty.style.display = "none";
        const canvas = document.getElementById("recyclingTrendChart");
        if (window.Chart && canvas) {
            const labels = mode === "weekly" ? rows.map(r => r.iso_week || r.week_start) : rows.map(r => r.date);
            state.charts.recyclingTrendChart = new Chart(canvas, {
                type: "line",
                data: {
                    labels,
                    datasets: [
                        { label: "Collected (kg)", data: rows.map(r => Number(r.collected_weight_kg || 0)), borderColor: "#4385ed", backgroundColor: "#4385ed", tension: 0.25 },
                        { label: "Processed recycled (kg)", data: rows.map(r => Number(r.processed_recycled_mass_kg || 0)), borderColor: "#0eaa91", backgroundColor: "#0eaa91", tension: 0.25 }
                    ]
                },
                options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: "bottom" } } }
            });
        }
    }

    async function renderAnalytics() {
        const [data, circularity, recyclingPerf, priority, hotspots, forecast] = await Promise.all([
            safeLoad("/admin/analytics", null), safeLoad("/admin/circularity", null),
            safeLoad("/admin/recycling-performance", null),
            safeLoad("/admin/ecopriority", { items: [] }), safeLoad("/admin/hotspots", { items: [] }),
            safeLoad("/admin/waste-forecast", { status: "unavailable" })
        ]);
        if (circularity) {
            const node = $("#circularitySummary");
            if (node) node.textContent = circularity.score == null ? `Score unavailable: ${circularity.status}` : `${circularity.score}% · ${circularity.collected_weight_kg} kg collected / ${circularity.recycled_quantity_kg} kg recycled`;
        }
        renderRecyclingPerformance(recyclingPerf);
        const pNode = $("#priorityList");
        if (pNode) pNode.innerHTML = priority.items.length ? priority.items.slice(0, 12).map((item, i) => `<div class="binitem"><div class="priority"><span class="rank">${i + 1}</span><div class="prioritytext"><strong>Bin #${Number(item.id)} · ${esc(item.location)}</strong><p>Score ${item.score} · ${Number(item.fill_level)}% full · ${Number(item.pending_reports)} pending reports · ${item.reading_source === "simulated" ? "simulated reading" : esc(item.reading_source)}</p></div></div><span class="status ${item.level === "urgent" ? "urgent" : "pending"}">${esc(item.level)}</span></div>`).join("") : '<p class="empty-state">No priority results are available.</p>';
        const hotspotItems = Array.isArray(hotspots.items) ? hotspots.items : [];
        const hNode = $("#hotspotList");
        if (hNode) hNode.innerHTML = hotspotItems.length ? hotspotItems.map(h => {
            const severity = ["low", "medium", "high", "critical"].includes(h.severity) ? h.severity : "low";
            const categories = (h.waste_categories || []).map(item => `${esc(item.name)} (${Number(item.report_count)})`).join(", ") || "No category recorded";
            return `<article class="binitem"><div><strong>${esc(h.location)}</strong><p>${Number(h.report_count)} reports · ${Number(h.pending_count)} pending · Categories: ${categories}</p><p>Oldest: ${esc(h.oldest_report_at)} · Newest: ${esc(h.most_recent_report_at)}</p><p>${esc(h.explanation)}</p></div><span class="status severity-${severity}">${severity} · ${Number(h.severity_score)}/100</span></article>`;
        }).join("") : `<p class="empty-state">${hotspots.status === "insufficient_data" ? "Insufficient recent geocoded reports to form a hotspot." : "No hotspots are available."}</p>`;
        const hotspotMeta = $("#hotspotMetadata");
        if (hotspotMeta) hotspotMeta.textContent = `${Number(hotspots.lookback_days || 30)} day window · ${Number(hotspots.clustering_radius_meters || 250)} m clustering radius · ${esc(hotspots.method || "geospatial clustering")}`;
        const hotspotStats = document.querySelectorAll("#hotspots .grid.stats .statnum");
        if (hotspotStats[0]) hotspotStats[0].textContent = hotspotItems.length;
        if (hotspotStats[1]) hotspotStats[1].textContent = hotspotItems.reduce((n, h) => n + Number(h.report_count), 0);
        if (hotspotStats[2]) hotspotStats[2].textContent = "—";
        if (hotspotStats[3]) hotspotStats[3].textContent = "—";
        renderMaps(hotspotItems);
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
            if (button.dataset.reportAction === "classify") {
                const reportId = Number(button.dataset.id);
                state.classifying.add(reportId);
                renderReports();
                try {
                    await api.request("/reports/" + reportId + "/classify-image", { method: "POST", body: {} });
                    toast("AI analysis completed for report " + reportId + ".");
                    await reloadOperationalData();
                } finally {
                    state.classifying.delete(reportId);
                    renderReports();
                }
            } else if (button.dataset.reportAction === "verify" || button.dataset.reportAction === "reject") {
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
    const rpDailyBtn = $("#rpTrendDailyBtn");
    const rpWeeklyBtn = $("#rpTrendWeeklyBtn");
    if (rpDailyBtn) rpDailyBtn.addEventListener("click", () => { state.recyclingTrendMode = "daily"; renderRecyclingTrendChart(); });
    if (rpWeeklyBtn) rpWeeklyBtn.addEventListener("click", () => { state.recyclingTrendMode = "weekly"; renderRecyclingTrendChart(); });
    const previewRouteBtn = $("#previewRouteBtn");
    if (previewRouteBtn) previewRouteBtn.addEventListener("click", previewCollectionRoute);
    const routeUseLocationBtn = $("#routeUseLocationBtn");
    if (routeUseLocationBtn) {
        routeUseLocationBtn.addEventListener("click", () => {
            const summary = $("#routePreviewSummary");
            if (!navigator.geolocation) {
                if (summary) summary.textContent = "Location is unavailable in this browser. Enter start coordinates manually.";
                return;
            }
            routeUseLocationBtn.disabled = true;
            if (summary) summary.textContent = "Retrieving your current location once…";
            navigator.geolocation.getCurrentPosition(position => {
                routeUseLocationBtn.disabled = false;
                const coords = validCoords({ latitude: position.coords.latitude, longitude: position.coords.longitude });
                if (!coords) {
                    if (summary) summary.textContent = "Received invalid coordinates from your browser.";
                    return;
                }
                $("#routeStartLat").value = String(coords[0]);
                $("#routeStartLon").value = String(coords[1]);
                if (summary) summary.textContent = `Start coordinates set to ${coords[0].toFixed(5)}, ${coords[1].toFixed(5)}. Click Preview Collection Route.`;
            }, error => {
                routeUseLocationBtn.disabled = false;
                const msg = error?.code === 1
                    ? "Location permission denied. Enter start coordinates manually."
                    : error?.code === 2
                        ? "Current location unavailable. Enter start coordinates manually."
                        : "Location request timed out. Enter start coordinates manually.";
                if (summary) summary.textContent = msg;
            }, { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 });
        });
    }
    reloadOperationalData();
    if (location.hash && titles[location.hash.slice(1)]) window.showSection(location.hash.slice(1));
});
