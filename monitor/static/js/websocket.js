const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
const socket = new WebSocket(
    `${protocol}//${window.location.host}/ws/monitor/`
);

// socket.onopen = () => {
//     console.log("WEBSOCKET CONNECTED");
// };
socket.onmessage = (event) => {
    const data = JSON.parse(event.data);
    // console.log("SERVER:", data);


if (data.type === "active_counts") {
    const counts = data.counts || {};
    let total = 0;
    let savedCounts = {};

    try {
        savedCounts = JSON.parse(
            localStorage.getItem("pppoe-monitor-last-counts-v1") || "{}"
        );
    } catch (error) {
        console.warn("Could not read previous counts:", error);
    }

    const nextSavedCounts = { ...savedCounts };

    function updateComparison(elementId, key, current) {
        const element = document.getElementById(elementId);
        if (!element) return;

        const previous = savedCounts[key];

        if (previous === undefined || !Number.isFinite(Number(previous))) {
            element.textContent = "Previous: --";
            element.className = "mt-1 text-xs text-gray-500";
            nextSavedCounts[key] = current;
            return;
        }

        const previousCount = Number(previous);
        const difference = current - previousCount;

        let change = "No change";
        let color = "text-gray-500";

        if (difference > 0) {
            change = `↑ ${difference}`;
            color = "text-green-600";
        } else if (difference < 0) {
            change = `↓ ${Math.abs(difference)}`;
            color = "text-red-600";

            // Update previous count only when reduction is greater than 8
            if (Math.abs(difference) > 8) {
                nextSavedCounts[key] = current;
            }
        }

        element.textContent = `Previous: ${previousCount} · ${change}`;
        element.className = `mt-1 text-xs font-medium ${color}`;
    }

    Object.entries(counts).forEach(([acId, count]) => {
        const number = Number(count) || 0;
        total += number;

        const acCount = document.getElementById(`ac-count-${acId}`);
        const panelCount = document.getElementById(`panel-count-${acId}`);

        if (acCount) {
            acCount.textContent = number;
        }

        if (panelCount) {
            panelCount.textContent = `${number} users`;
        }

        updateComparison(
            `ac-comparison-${acId}`,
            `ac:${acId}`,
            number
        );
    });

    const totalElement = document.getElementById("total-active-users");

    if (totalElement) {
        totalElement.textContent = total;
    }

    updateComparison("total-active-comparison", "total", total);

    // Save only initialized or qualifying updated baselines
    try {
        localStorage.setItem(
            "pppoe-monitor-last-counts-v1",
            JSON.stringify(nextSavedCounts)
        );
    } catch (error) {
        console.warn("Could not save previous counts:", error);
    }

    return;
}

    if (data.type === "location_summary") {
        if (typeof window.updateLocationSummary === "function") {
            window.updateLocationSummary(data.locations || []);
        }
        return;
    }

    if (!data.event) {
        return;
    }
    const username = data.username || "UNKNOWN";
    const mac =  data.mac || "No MAC";
    const ac = data.ac;
    const eventType = data.event;
    const timestamp = data.timestamp;

    if (!ac) {
        return;
    }
    const acInfo = (window.MONITOR_ACS || []).find(item => item.name === ac);
    if (!acInfo) {
        // console.warn("AC panel not found:", ac);
        return;
    }
    const logContainer = document.getElementById(`logs-${acInfo.id}`);
    if (!logContainer) {
        // console.warn("Log container not found:", `logs-${acInfo.id}`);
        return;
    }

    let badgeClass = "bg-gray-100 text-gray-600";
    let badgeText = eventType;
    if (eventType === "LOGIN") {
        badgeClass = "bg-green-50 text-green-700";
        badgeText = "LOGIN";
    } else if (eventType === "LOGOUT") {
        badgeClass = "bg-red-50 text-red-700";
        badgeText = "LOGOUT";
    } else if (eventType === "AUTH_FAILURE") {
        badgeClass = "bg-orange-50 text-orange-700";
        badgeText = "AUTH FAIL";
    } else if (eventType === "CONNECTION") {
        badgeClass = "bg-blue-50 text-blue-700";
        badgeText = "CONNECTION";
    }

    let formattedTime = "";
    if (timestamp) {
        const date = new Date(timestamp);
        if (!isNaN(date)) {
            formattedTime = date.toLocaleString(
                    "en-US", {
                            month: "short",
                            day: "2-digit",
                            year: "numeric",
                            hour: "2-digit",
                            minute: "2-digit",
                            second: "2-digit"
                        }
                );
        }
    }
    const logElement = document.createElement("div");
    logElement.className = "log-entry cursor-pointer border-b border-gray-100 px-4 py-2.5 hover:bg-gray-50";
    logElement.dataset.username = username;
    logElement.dataset.mac = mac;
    logElement.innerHTML = `
        <div class="flex items-start justify-between gap-3">
            <div class="min-w-0">
                <p class="js-user truncate text-sm font-medium text-gray-900"></p>
                <p class="js-mac mt-0.5 truncate text-[11px] text-gray-500"></p>
            </div>
            <div class="shrink-0 text-right">
                <span class="js-badge rounded-full px-2 py-0.5 text-[10px] font-medium"></span>
                <p class="js-time mt-1 whitespace-nowrap text-[10px] text-gray-400"></p>
            </div>
        </div>
    `;
    logElement.querySelector(".js-user").textContent = username;
    logElement.querySelector(".js-mac").textContent = mac;
    logElement.querySelector(".js-time").textContent = formattedTime;

    const badge = logElement.querySelector(".js-badge");
    badge.textContent = badgeText;
    badge.classList.add(...badgeClass.split(" "));
    logContainer.prepend(logElement);
    while (logContainer.children.length > 50) {
        logContainer.removeChild(logContainer.lastElementChild);
    }
    logElement.classList.add("bg-blue-50");
    setTimeout(() => {logElement.classList.remove(
            "bg-blue-50"
        );
    }, 1500);
};
// socket.onclose = (event) => {
//     console.log("WEBSOCKET CLOSED", event.code, event.reason);
// };
// socket.onerror = (error) => {
//     console.error( "WEBSOCKET ERROR:",error);
// };