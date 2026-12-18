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
            if (file) data.append("image", file, file.name);
            const result = await api.request("/reports", { method: "POST", body: data });
            notice.textContent = `Report #${result.id} submitted. Status: ${result.status}.`;
            form.reset();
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
                const params = new URLSearchParams({
                    latitude: position.coords.latitude,
                    longitude: position.coords.longitude,
                    radius_km: 10
                });
                const result = await api.request(`/bins/nearby?${params}`);
                if (window.L) {
                    const mapNode = byId("citizenBinMap");
                    if (!binMap) {
                        binMap = L.map(mapNode).setView([position.coords.latitude, position.coords.longitude], 13);
                        L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap contributors" }).addTo(binMap);
                        binMarkers = L.layerGroup().addTo(binMap);
                    }
                    binMarkers.clearLayers();
                    L.marker([position.coords.latitude, position.coords.longitude]).addTo(binMarkers).bindPopup("Your location");
                    const bounds = [[position.coords.latitude, position.coords.longitude]];
                    result.items.forEach(bin => {
                        if (bin.latitude == null || bin.longitude == null) return;
                        const point = [Number(bin.latitude), Number(bin.longitude)]; bounds.push(point);
                        L.marker(point).addTo(binMarkers).bindPopup(`${escapeHTML(bin.location)} · ${Number(bin.fill_level)}% full`);
                    });
                    if (bounds.length > 1) binMap.fitBounds(bounds, { padding: [20, 20] });
                    setTimeout(() => binMap.invalidateSize(), 50);
                }
                if (!result.items.length) {
                    results.textContent = "No stored smart bins were found within 10 km.";
                    return;
                }
                results.innerHTML = `<h3>Nearby Smart Bins</h3>${result.items.map(bin => `
                    <p><strong>${escapeHTML(bin.location)}</strong> · ${Number(bin.distance_km).toFixed(1)} km · ${Number(bin.fill_level)}% full
                    <span>${bin.reading_source === "simulated" ? "Simulated reading" : escapeHTML(bin.reading_source)}${bin.reading_at ? ` · ${escapeHTML(bin.reading_at)}` : ""}</span></p>`).join("")}`;
            } catch (error) {
                results.textContent = `Nearby bins could not be loaded: ${error.message}`;
            }
        }, () => { results.textContent = "Allow location access to search for nearby bins."; });
    });

    const identify = byId("identifyBtn");
    if (identify) identify.addEventListener("click", () => {
        const status = byId("analysisStatus");
        const result = byId("scannerResult");
        status.style.display = "block";
        status.textContent = "AI image classification is temporarily unavailable. You can still submit a report with your own category selection.";
        result.style.display = "none";
    });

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
    await loadReports();
    await loadCollectionUpdates();
});
