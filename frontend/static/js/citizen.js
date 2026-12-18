document.addEventListener("DOMContentLoaded", async () => {
    const api = window.NextCycleAPI;
    const byId = id => document.getElementById(id);
    const escapeHTML = value => String(value ?? "").replace(/[&<>"']/g, char => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    })[char]);
    let categories = [];
    let reports = [];
    let binMap = null;
    let binMarkers = null;
    let reportsMap = null;
    let reportMarkers = null;
    let reportCoords = null;

    function validCoords(item) {
        if (!item || item.latitude == null || item.longitude == null || item.latitude === "" || item.longitude === "") return null;
        const lat = Number(item.latitude);
        const lon = Number(item.longitude);
        if (!Number.isFinite(lat) || !Number.isFinite(lon) || lat < -90 || lat > 90 || lon < -180 || lon > 180) return null;
        return [lat, lon];
    }

    function geolocationErrorMessage(error, fallback) {
        if (!error) return fallback;
        if (error.code === 1) return "Location permission was denied. You can continue using manual location entry.";
        if (error.code === 2) return "Your current location is unavailable. Please try again or enter the location manually.";
        if (error.code === 3) return "Location request timed out. Please try again or enter the location manually.";
        return fallback;
    }

    function binFillColor(fillLevel) {
        const fill = Number(fillLevel);
        if (fill >= 90) return "#e94f67";
        if (fill >= 75) return "#e99a28";
        return "#0eaa91";
    }

    function binStatusLabel(bin) {
        if (bin.status) return statusLabel(bin.status);
        const fill = Number(bin.fill_level);
        if (fill >= 90) return "critical";
        if (fill >= 75) return "high";
        return "normal";
    }

    function reportStatusColor(status) {
        const colors = {
            pending: "#e99a28",
            verified: "#4385ed",
            assigned: "#6d5bd0",
            in_progress: "#2c69c5",
            collected: "#0eaa91",
            rejected: "#e94f67"
        };
        return colors[status] || "#64748b";
    }

    function formatTimestamp(value) {
        if (!value) return "Not recorded";
        const parsed = new Date(value);
        return Number.isNaN(parsed.getTime()) ? String(value) : parsed.toLocaleString();
    }

    function clearReportCoords(message = "Optional: attach GPS coordinates. Manual location entry is always preserved.") {
        reportCoords = null;
        const latInput = byId("reportLatitude");
        const lonInput = byId("reportLongitude");
        const clearBtn = byId("clearReportLocationBtn");
        const status = byId("reportLocationStatus");
        if (latInput) latInput.value = "";
        if (lonInput) lonInput.value = "";
        if (clearBtn) clearBtn.style.display = "none";
        if (status) status.textContent = message;
    }

    function renderReportsMap() {
        const mapNode = byId("citizenReportsMap");
        const note = byId("citizenReportsMapNote");
        if (!mapNode) return;
        const mapped = reports
            .map(report => ({ report, coords: validCoords(report) }))
            .filter(entry => entry.coords !== null);
        const missingCount = reports.length - mapped.length;
        if (!window.L) {
            if (note) note.textContent = "Map library unavailable. Complaint list is shown below.";
            return;
        }
        if (!mapped.length) {
            if (reportMarkers) reportMarkers.clearLayers();
            if (note) {
                note.textContent = reports.length
                    ? `No saved reports have valid GPS coordinates (${missingCount} without valid coordinates).`
                    : "Submit a report with GPS coordinates to see it on this map.";
            }
            return;
        }
        if (!reportsMap) {
            reportsMap = L.map(mapNode).setView(mapped[0].coords, 13);
            L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
                maxZoom: 19,
                attribution: "© OpenStreetMap contributors"
            }).addTo(reportsMap);
            reportMarkers = L.layerGroup().addTo(reportsMap);
        }
        reportMarkers.clearLayers();
        const bounds = [];
        mapped.forEach(({ report, coords }) => {
            bounds.push(coords);
            const color = reportStatusColor(report.status);
            const popup = `<strong>Report #${Number(report.id)} · ${escapeHTML(categoryName(report.category_id))}</strong>`
                + `<br>${escapeHTML(report.location)}`
                + `<br>Status: ${escapeHTML(statusLabel(report.status))}`
                + `<br>Reported: ${escapeHTML(formatTimestamp(report.created_at))}`;
            L.circleMarker(coords, {
                radius: 8,
                color: "#ffffff",
                weight: 2,
                fillColor: color,
                fillOpacity: 0.9
            }).addTo(reportMarkers).bindPopup(popup);
        });
        if (bounds.length > 1) reportsMap.fitBounds(bounds, { padding: [24, 24] });
        else reportsMap.setView(bounds[0], 14);
        setTimeout(() => reportsMap.invalidateSize(), 50);
        if (note) {
            note.textContent = `Showing ${mapped.length} saved report(s) with valid coordinates`
                + (missingCount ? ` · ${missingCount} without valid coordinates.` : ".");
        }
    }

    if (window.lucide) window.lucide.createIcons();
    document.querySelectorAll(".logout-link").forEach(link => {
        link.href = "#";
        link.dataset.logout = "true";
        link.textContent = "Sign out";
    });
    try {
        const user = await api.request("/auth/me");
        const greeting = document.querySelector(".welcome-banner h1");
        const welcome = document.querySelector(".welcome-banner p");
        if (greeting) greeting.textContent = `Good day, ${user.full_name}`;
        if (welcome) welcome.textContent = `Welcome, ${user.full_name}.`;
    } catch (error) {
        // The server already protects this page; show an actionable message if the session expires.
    }

    async function loadCategories() {
        const select = byId("wasteCategory");
        try {
            categories = await api.request("/categories");
            select.innerHTML = '<option value="">Select waste type</option>' + categories.map(item =>
                `<option value="${Number(item.id)}">${escapeHTML(item.name)}</option>`
            ).join("");
        } catch (error) {
            select.innerHTML = '<option value="">Categories unavailable</option>';
            select.disabled = true;
        }
    }

    function categoryName(id) {
        return categories.find(item => Number(item.id) === Number(id))?.name || "Uncategorized";
    }

    function statusLabel(status) {
        return String(status || "unknown").replaceAll("_", " ");
    }

    async function loadReports() {
        const list = byId("reportList");
        list.innerHTML = '<div class="empty-state">Loading your reports…</div>';
        try {
            reports = await api.request("/reports");
            if (!reports.length) {
                list.innerHTML = '<div class="empty-state">You have not submitted any reports yet.</div>';
            } else {
                list.innerHTML = reports.map(report => `
                    <article class="citizen-report-item">
                        <div><strong>#${Number(report.id)} · ${escapeHTML(categoryName(report.category_id))}</strong>
                        <p>${escapeHTML(report.location)} · ${escapeHTML(new Date(report.created_at).toLocaleString())}</p>
                        <p>Status: <b>${escapeHTML(statusLabel(report.status))}</b></p></div>
                        ${report.image_url ? `<img src="${escapeHTML(report.image_url)}" alt="Uploaded report" loading="lazy" width="72">` : ""}
                    </article>`).join("");
            }
            byId("citizenReportCount").textContent = reports.length;
            byId("citizenPendingCount").textContent = reports.filter(r => r.status === "pending").length;
            byId("citizenCollectedCount").textContent = reports.filter(r => r.status === "collected").length;
            renderReportsMap();
        } catch (error) {
            list.innerHTML = `<div class="empty-state">Could not load reports: ${escapeHTML(error.message)}</div>`;
        }
    }

    async function loadCollectionUpdates() {
        const container = byId("collectionUpdates");
        container.innerHTML = '<p>Loading collection updates…</p>';
        try {
            const [updates] = await Promise.all([
                api.request("/citizen/collection-updates")
            ]);
            const active = reports.filter(report => ["assigned", "in_progress"].includes(report.status));
            if (!active.length && !updates.length) {
                container.innerHTML = '<p>No collection updates yet. Your report status will appear here.</p>';
                return;
            }
            container.innerHTML = [
                ...active.map(report => `<p>Report #${Number(report.id)}: ${escapeHTML(statusLabel(report.status))} · ${escapeHTML(report.location)}</p>`),
                ...updates.map(item => `<p>Report #${Number(item.report_id)}: ${escapeHTML(statusLabel(item.report_status))} · ${escapeHTML(item.bin_location || "Collection completed")} · ${Number(item.collected_weight).toLocaleString()} ${escapeHTML(item.collected_weight_unit || "kg")}</p>`)
            ].join("");
        } catch (error) {
            container.innerHTML = `<p>Collection updates are unavailable: ${escapeHTML(error.message)}</p>`;
        }
    }

    const useReportLocationBtn = byId("useReportLocationBtn");
    const clearReportLocationBtn = byId("clearReportLocationBtn");
    if (useReportLocationBtn) {
        useReportLocationBtn.addEventListener("click", () => {
            const status = byId("reportLocationStatus");
            if (!navigator.geolocation) {
                clearReportCoords("Location is unavailable in this browser. Enter the location manually.");
                return;
            }
            useReportLocationBtn.disabled = true;
            if (status) status.textContent = "Retrieving your current location…";
            navigator.geolocation.getCurrentPosition(position => {
                const coords = validCoords({
                    latitude: position.coords.latitude,
                    longitude: position.coords.longitude
                });
                useReportLocationBtn.disabled = false;
                if (!coords) {
                    clearReportCoords("Received invalid coordinates. Enter the location manually.");
                    return;
                }
                reportCoords = { latitude: coords[0], longitude: coords[1] };
                byId("reportLatitude").value = String(coords[0]);
                byId("reportLongitude").value = String(coords[1]);
                if (clearReportLocationBtn) clearReportLocationBtn.style.display = "inline-block";
                if (status) status.textContent = `GPS coordinates attached: ${coords[0].toFixed(5)}, ${coords[1].toFixed(5)}. Manual location text is preserved.`;
            }, error => {
                useReportLocationBtn.disabled = false;
                clearReportCoords(geolocationErrorMessage(error, "Could not retrieve your location. Enter the location manually."));
            }, { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 });
        });
    }
    if (clearReportLocationBtn) {
        clearReportLocationBtn.addEventListener("click", () => {
            clearReportCoords("GPS coordinates cleared. Manual location entry will be submitted.");
        });
    }

    const form = byId("wasteReportForm");
    form.addEventListener("submit", async event => {
        event.preventDefault();
        const button = form.querySelector('button[type="submit"]');
        button.disabled = true;
        const original = button.textContent;
        button.textContent = "Submitting…";
        let notice = byId("reportFormMessage");
        if (!notice) {
            notice = document.createElement("p");
            notice.id = "reportFormMessage";
            notice.setAttribute("role", "status");
            form.append(notice);
        }
        notice.textContent = "";
        try {
            const file = byId("wasteImage").files[0];
            if (file && file.size > 5 * 1024 * 1024) throw new Error("Image must be no larger than 5 MB.");
            const data = new FormData();
            data.append("category_id", byId("wasteCategory").value);
            data.append("location", byId("wasteLocation").value.trim());
            data.append("description", byId("wasteDescription").value.trim());
            const latRaw = byId("reportLatitude")?.value;
            const lonRaw = byId("reportLongitude")?.value;
            const coords = validCoords({ latitude: latRaw, longitude: lonRaw })
                || (reportCoords ? validCoords(reportCoords) : null);
            if (coords) {
                data.append("latitude", String(coords[0]));
                data.append("longitude", String(coords[1]));
            }
            if (file) data.append("image", file, file.name);
            const result = await api.request("/reports", { method: "POST", body: data });
            notice.textContent = `Report #${result.id} submitted. Status: ${result.status}.`;
            form.reset();
            clearReportCoords();
            await loadReports();
            await loadCollectionUpdates();
        } catch (error) {
            notice.textContent = error.message;
        } finally {
            button.disabled = false;
            button.textContent = original;
        }
    });

    byId("findNearbyBinsButton").addEventListener("click", () => {
        const results = byId("nearbyResults");
        if (!navigator.geolocation) {
            results.textContent = "Location is unavailable in this browser.";
            return;
        }
        results.textContent = "Finding nearby bins…";
        navigator.geolocation.getCurrentPosition(async position => {
            try {
                const userCoords = validCoords({
                    latitude: position.coords.latitude,
                    longitude: position.coords.longitude
                });
                if (!userCoords) {
                    results.textContent = "Received invalid location coordinates from your browser.";
                    return;
                }
                const params = new URLSearchParams({
                    latitude: userCoords[0],
                    longitude: userCoords[1],
                    radius_km: 10
                });
                const result = await api.request(`/bins/nearby?${params}`);
                const validBins = (result.items || [])
                    .map(bin => ({ bin, coords: validCoords(bin) }))
                    .filter(entry => entry.coords !== null);
                if (window.L) {
                    const mapNode = byId("citizenBinMap");
                    if (!binMap) {
                        binMap = L.map(mapNode).setView(userCoords, 13);
                        L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap contributors" }).addTo(binMap);
                        binMarkers = L.layerGroup().addTo(binMap);
                    }
                    binMarkers.clearLayers();
                    L.circleMarker(userCoords, {
                        radius: 8,
                        color: "#ffffff",
                        weight: 2,
                        fillColor: "#4385ed",
                        fillOpacity: 1
                    }).addTo(binMarkers).bindPopup("Your location");
                    const bounds = [userCoords];
                    validBins.forEach(({ bin, coords }) => {
                        bounds.push(coords);
                        const fill = Number(bin.fill_level);
                        const color = binFillColor(fill);
                        const sourceLabel = bin.reading_source === "simulated" ? "Simulated reading" : (bin.reading_source || "Unknown");
                        const popup = `<strong>${escapeHTML(bin.location)}</strong>`
                            + `<br>Fill level: ${Number.isFinite(fill) ? `${fill}%` : "Unavailable"}`
                            + `<br>Status: ${escapeHTML(binStatusLabel(bin))}`
                            + `<br>Source: ${escapeHTML(sourceLabel)}`
                            + `<br>Updated: ${escapeHTML(formatTimestamp(bin.reading_at))}`
                            + (bin.distance_km != null ? `<br>Distance: ${Number(bin.distance_km).toFixed(2)} km` : "");
                        L.circleMarker(coords, {
                            radius: 9,
                            color: "#ffffff",
                            weight: 2,
                            fillColor: color,
                            fillOpacity: 0.92
                        }).addTo(binMarkers).bindPopup(popup);
                    });
                    if (bounds.length > 1) binMap.fitBounds(bounds, { padding: [24, 24] });
                    else binMap.setView(userCoords, 13);
                    setTimeout(() => binMap.invalidateSize(), 50);
                }
                if (!result.items.length) {
                    results.textContent = "No stored smart bins were found within 10 km.";
                    return;
                }
                results.innerHTML = `<h3>Nearby Smart Bins</h3>${result.items.map(bin => `
                    <p><strong>${escapeHTML(bin.location)}</strong> · ${Number(bin.distance_km).toFixed(1)} km · ${Number(bin.fill_level)}% full · ${escapeHTML(binStatusLabel(bin))}
                    <span>${bin.reading_source === "simulated" ? "Simulated reading" : escapeHTML(bin.reading_source || "Unknown")}${bin.reading_at ? ` · ${escapeHTML(formatTimestamp(bin.reading_at))}` : ""}</span></p>`).join("")}`;
            } catch (error) {
                results.textContent = `Nearby bins could not be loaded: ${error.message}`;
            }
        }, error => { results.textContent = geolocationErrorMessage(error, "Allow location access to search for nearby bins."); },
        { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 });
    });

    const identify = byId("identifyBtn");
    if (identify) identify.addEventListener("click", async () => {
        const status = byId("analysisStatus");
        const result = byId("scannerResult");
        const file = byId("scannerImage").files[0];
        if (!file) { status.style.display = "block"; status.textContent = "Choose or capture an image first."; return; }
        status.style.display = "block";
        status.textContent = "Analyzing image�";
        result.style.display = "none";
        identify.disabled = true;
        try {
            const data = new FormData(); data.append("image", file, file.name);
            const response = await api.request("/reports/scan-image", { method: "POST", body: data });
            const prediction = response.prediction;
            const guidance = response.guidance;
            byId("detectedCategory").textContent = prediction.category;
            byId("confidenceScore").textContent = (prediction.confidence * 100).toFixed(1) + "%";
            byId("confidenceFill").style.width = Math.max(0, Math.min(100, prediction.confidence * 100)) + "%";
            const level = response.confidence_level === "low" ? "Low confidence: select the category manually before disposal."
                : response.confidence_level === "tentative" ? "Tentative result: please check the category."
                : "Higher confidence prediction; this is not verified truth.";
            byId("detectedDescription").textContent = level;
            byId("disposalAdvice").textContent = guidance.stream + ". " + guidance.bin_label + ". Bin colours vary by municipality; follow your local guidance. " + guidance.instructions.join(" ");
            byId("scannerSafety").textContent = (guidance.safety_warnings || []).join(" ");
            const selector = byId("correctCategory");
            selector.value = "";
            byId("confirmationMessage").textContent = response.manual_selection_required
                ? "Choose the category manually to continue. AI predictions never update your report category." : "Review the guidance and select the category you want to use for your report.";
            byId("confirmResultBtn").disabled = true;
            byId("reportScannerBtn").disabled = true;
            result.style.display = "block";
            status.style.display = "none";
            window.lastWasteScan = { prediction, guidance };
        } catch (error) {
            status.style.display = "block";
            status.textContent = "Scan failed: " + error.message;
        } finally { identify.disabled = false; }
    });
    const categorySelector = byId("correctCategory");
    const confirmResult = byId("confirmResultBtn");
    if (categorySelector) {
        categorySelector.addEventListener("change", () => {
            const selected = Boolean(categorySelector.value);
            confirmResult.disabled = !selected;
            byId("reportScannerBtn").disabled = !selected;
            const selectedCategory = categories.find(item => Number(item.id) === Number(categorySelector.value));
            if (selectedCategory && /e[- ]?waste|electronic/i.test(selectedCategory.name)) {
                byId("disposalAdvice").textContent = "E-waste is unsupported by this model. Keep electronics and batteries separate and use an authorised e-waste collection service; follow local municipal guidance.";
                byId("scannerSafety").textContent = "Do not place electronics or batteries in household dry- or wet-waste bins.";
            }
        });
        byId("changeCategoryBtn").addEventListener("click", () => {
            categorySelector.focus();
            categorySelector.dispatchEvent(new Event("change"));
        });
        confirmResult.addEventListener("click", () => {
            byId("confirmationMessage").textContent = "Category selected. This choice will be used only if you submit a report.";
        });
        byId("reportScannerBtn").addEventListener("click", () => {
            byId("wasteCategory").value = categorySelector.value;
            const file = byId("scannerImage").files[0];
            if (file) { const transfer = new DataTransfer(); transfer.items.add(file); byId("wasteImage").files = transfer.files; }
            document.querySelector("#report").scrollIntoView({ behavior: "smooth" });
            byId("wasteLocation").focus({ preventScroll: true });
        });
    }

    const scannerInput = byId("scannerImage");
    const scannerPreview = byId("scannerPreview");
    const previewContainer = byId("previewContainer");
    const cameraContainer = byId("cameraContainer");
    const video = byId("cameraVideo");
    let stream = null;
    if (scannerInput && scannerPreview) {
        scannerInput.addEventListener("change", () => {
            const file = scannerInput.files[0];
            if (!file) return;
            if (!/^image\/(jpeg|png|webp)$/.test(file.type) || file.size > 5 * 1024 * 1024) {
                scannerInput.value = "";
                byId("analysisStatus").style.display = "block";
                byId("analysisStatus").textContent = "Choose a JPG, PNG, or WebP image no larger than 5 MB.";
                return;
            }
            scannerPreview.src = URL.createObjectURL(file);
            previewContainer.style.display = "block";
        });
        byId("openCameraBtn").addEventListener("click", async () => {
            try {
                stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
                video.srcObject = stream; cameraContainer.style.display = "block";
            } catch (error) {
                byId("analysisStatus").style.display = "block";
                byId("analysisStatus").textContent = "Camera access is unavailable. You can upload an image instead.";
            }
        });
        const stopCamera = () => { if (stream) stream.getTracks().forEach(track => track.stop()); stream = null; if (video) video.srcObject = null; cameraContainer.style.display = "none"; };
        byId("closeCameraBtn").addEventListener("click", stopCamera);
        byId("captureBtn").addEventListener("click", () => {
            const canvas = document.createElement("canvas");
            canvas.width = video.videoWidth; canvas.height = video.videoHeight;
            if (!canvas.width || !canvas.height) return;
            canvas.toBlob(blob => {
                if (!blob) return;
                const file = new File([blob], "waste-capture.jpg", { type: "image/jpeg" });
                const transfer = new DataTransfer(); transfer.items.add(file); scannerInput.files = transfer.files;
                scannerPreview.src = URL.createObjectURL(file); previewContainer.style.display = "block"; stopCamera();
            }, "image/jpeg");
        });
        byId("removeImageBtn").addEventListener("click", () => { scannerInput.value = ""; scannerPreview.removeAttribute("src"); previewContainer.style.display = "none"; });
        byId("retakeBtn").addEventListener("click", () => { scannerInput.value = ""; previewContainer.style.display = "none"; byId("openCameraBtn").click(); });
    }

    await loadCategories();
    const scannerCategory = byId("correctCategory");
    if (scannerCategory) scannerCategory.innerHTML = '<option value="">Select category manually</option>' + categories.map(item => '<option value="' + Number(item.id) + '">' + escapeHTML(item.name) + '</option>').join("");
    await loadReports();
    await loadCollectionUpdates();
});
