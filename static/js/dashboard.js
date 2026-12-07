const currencyFormatter = new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
});

const numberFormatter = new Intl.NumberFormat("en-IN", {
    minimumFractionDigits: 0,
    maximumFractionDigits: 4
});

const priceFormatter = new Intl.NumberFormat("en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
});

let allHoldings = [];
let activeHoldingsAccount = "all";

async function loadDashboard() {
    const errorMessage = document.getElementById("error-message");

    try {
        setStatus("Loading", "");
        const response = await fetch("/api/dashboard", {
            headers: { "Accept": "application/json" },
            cache: "no-store"
        });

        if (!response.ok) {
            throw new Error(`API returned HTTP ${response.status}`);
        }

        const data = await response.json();
        if (data.error) throw new Error(data.error);

        renderOverview(data.overview);
        renderAccounts(data.accounts || []);
        renderClassifications(data.classifications || []);
        allHoldings = data.securities || [];
        renderHoldings(allHoldings);

        setStatus("Updated", "success");
        errorMessage.classList.add("hidden");
    } catch (error) {
        console.error("Failed to load dashboard:", error);
        setStatus("Unavailable", "error");
        errorMessage.textContent =
            "Unable to load portfolio data. Please check the Portfolio Tracker service.";
        errorMessage.classList.remove("hidden");
    }
}

function renderOverview(o) {
    if (!o) throw new Error("Dashboard overview is unavailable");

    document.getElementById("valuation-date").textContent =
        formatDate(o.valuation_date);
    document.getElementById("overview-valuation-date").textContent =
        formatDate(o.valuation_date);

    setMetric("net-worth", o.net_worth);
    setMetric("portfolio-value", o.portfolio_value);
    setMetric("invested-capital", o.invested_capital);
    setMetric("portfolio-return", o.portfolio_return);
    setMetric("portfolio-xirr", o.portfolio_xirr_percent, "percent");
    setMetric("retirement-balance", o.retirement_balance);
    setMetric("emergency-fund", o.emergency_fund);

    setSignedMetric("net-worth-daily-change", o.daily_change);
    setMetric("net-worth-daily-percent", o.daily_change_percent, "percent");
    setValueClass(
        document.getElementById("net-worth-daily-percent"),
        o.daily_change_percent
    );

    setMetric("portfolio-return-percent", o.portfolio_return_percent, "percent");
    setValueClass(
        document.getElementById("portfolio-return"),
        o.portfolio_return
    );
    setValueClass(
        document.getElementById("portfolio-return-percent"),
        o.portfolio_return_percent
    );

    setSignedMetric("retirement-daily-change", o.retirement_daily_change, true);

    document.getElementById("emergency-fund-detail").textContent =
        `Bank balance ${formatCurrency(o.bank_balance)} · Debt investments ${formatCurrency(o.debt_investments)}`;
}

function renderAccounts(rows) {
    const body = document.getElementById("accounts-body");

    body.innerHTML = rows.length ? rows.map(account => {
        const balanceOnly = account.account_role === "BALANCE_ONLY";
        const name = balanceOnly && account.balance_date
            ? `${escapeHtml(account.account_name)}<span class="table-note">Balance as of ${escapeHtml(formatDate(account.balance_date))}</span>`
            : escapeHtml(account.account_name);

        return `<tr>
            <td>${name}</td>
            <td>${formatCurrency(account.total_account_value)}</td>
            <td class="${valueClass(account.daily_change)}">${formatSignedCurrency(account.daily_change)}</td>
            <td class="${valueClass(account.daily_change_percent)}">${formatPercent(account.daily_change_percent)}</td>
            <td>${balanceOnly ? "—" : formatCurrency(account.total_securities_value)}</td>
            <td>${balanceOnly ? "—" : formatCurrency(account.total_cash)}</td>
            <td class="${balanceOnly ? "" : valueClass(account.total_unrealized_pnl)}">${balanceOnly ? "—" : formatCurrency(account.total_unrealized_pnl)}</td>
            <td>${balanceOnly ? "—" : formatPercent(account.unrealized_pnl_percent)}</td>
            <td>${balanceOnly ? "—" : formatPercent(account.account_xirr_percent)}</td>
        </tr>`;
    }).join("") : emptyRow(9, "No account data available");
}

function renderClassifications(rows) {
    const body = document.getElementById("classifications-body");

    body.innerHTML = rows.length ? rows.map(item => `
        <tr>
            <td>${escapeHtml(item.classification_name)}</td>
            <td>${formatCurrency(item.total_securities_value)}</td>
            <td class="${valueClass(item.total_unrealized_pnl)}">${formatCurrency(item.total_unrealized_pnl)}</td>
            <td class="${valueClass(item.unrealized_pnl_percent)}">${formatPercent(item.unrealized_pnl_percent)}</td>
            <td>${formatPercent(item.classification_xirr_percent)}</td>
        </tr>
    `).join("") : emptyRow(5, "No classification data available");
}

function renderHoldings(rows) {
    const filtered = activeHoldingsAccount === "all"
        ? rows
        : rows.filter(item => item.account_name === activeHoldingsAccount);

    document.getElementById("holdings-count").textContent =
        `${filtered.length} holding${filtered.length === 1 ? "" : "s"}`;

    const tableBody = document.getElementById("holdings-body");
    const cards = document.getElementById("holdings-cards");

    tableBody.innerHTML = filtered.length ? filtered.map(item => `
        <tr>
            <td>${escapeHtml(item.security_name)}</td>
            <td>${escapeHtml(item.account_name)}</td>
            <td>${formatNumber(item.quantity_held)}</td>
            <td>${formatPrice(item.average_cost)}</td>
            <td>${formatPrice(item.current_price)}</td>
            <td>${formatCurrency(item.current_value)}</td>
            <td class="${valueClass(item.unrealized_pnl)}">${formatCurrency(item.unrealized_pnl)}</td>
            <td class="${valueClass(item.unrealized_pnl_percent)}">${formatPercent(item.unrealized_pnl_percent)}</td>
            <td>${formatPercent(item.security_xirr_percent)}</td>
        </tr>
    `).join("") : emptyRow(9, "No holdings available for this account");

    cards.innerHTML = filtered.length ? filtered.map(item => `
        <article class="holding-card">
            <div class="holding-card-heading">
                <div>
                    <h3>${escapeHtml(item.security_name)}</h3>
                    <span>${escapeHtml(item.account_name)}</span>
                </div>
                <strong>${formatCurrency(item.current_value)}</strong>
            </div>
            <div class="holding-card-grid">
                <div><span>Quantity</span><strong>${formatNumber(item.quantity_held)}</strong></div>
                <div><span>Average Cost</span><strong>${formatPrice(item.average_cost)}</strong></div>
                <div><span>Current Price</span><strong>${formatPrice(item.current_price)}</strong></div>
                <div><span>P&amp;L</span><strong class="${valueClass(item.unrealized_pnl)}">${formatCurrency(item.unrealized_pnl)}</strong></div>
                <div><span>P&amp;L %</span><strong class="${valueClass(item.unrealized_pnl_percent)}">${formatPercent(item.unrealized_pnl_percent)}</strong></div>
                <div><span>XIRR</span><strong>${formatPercent(item.security_xirr_percent)}</strong></div>
            </div>
        </article>
    `).join("") : `<div class="empty-holdings">No holdings available for this account.</div>`;
}

function setupHoldingsTabs() {
    document.querySelectorAll(".holdings-tab").forEach(button => {
        button.addEventListener("click", () => {
            activeHoldingsAccount = button.dataset.account;

            document.querySelectorAll(".holdings-tab").forEach(tab => {
                const selected = tab === button;
                tab.classList.toggle("active", selected);
                tab.setAttribute("aria-selected", String(selected));
            });

            renderHoldings(allHoldings);
        });
    });
}

function setMetric(id, value, type = "currency") {
    const element = document.getElementById(id);
    element.textContent = type === "percent"
        ? formatPercent(value)
        : formatCurrency(value);
}

function setSignedMetric(id, value, includeLabel = false) {
    const element = document.getElementById(id);
    const formatted = formatSignedCurrency(value);
    element.textContent = includeLabel ? `Daily change: ${formatted}` : formatted;
    setValueClass(element, value);
}

function hasNumericValue(value) {
    return value !== null
        && value !== undefined
        && value !== ""
        && Number.isFinite(Number(value));
}

function formatCurrency(value) {
    if (!hasNumericValue(value)) return "—";
    return currencyFormatter.format(Number(value));
}

function formatSignedCurrency(value) {
    if (!hasNumericValue(value)) return "—";
    const number = Number(value);
    if (number > 0) return `+${formatCurrency(number)}`;
    if (number < 0) return `−${formatCurrency(Math.abs(number))}`;
    return formatCurrency(0);
}

function formatPrice(value) {
    if (!hasNumericValue(value)) return "—";
    return `₹${priceFormatter.format(Number(value))}`;
}

function formatNumber(value) {
    if (!hasNumericValue(value)) return "—";
    return numberFormatter.format(Number(value));
}

function formatPercent(value) {
    if (!hasNumericValue(value)) return "—";
    return `${Number(value).toFixed(2)}%`;
}

function formatDate(value) {
    if (!value) return "—";
    const date = new Date(`${value}T00:00:00`);
    return Number.isNaN(date.getTime())
        ? value
        : date.toLocaleDateString("en-IN", {
            day: "2-digit",
            month: "short",
            year: "numeric"
        });
}

function valueClass(value) {
    if (!hasNumericValue(value)) return "";
    const number = Number(value);
    return number !== 0 ? (number > 0 ? "positive" : "negative") : "";
}

function setValueClass(element, value) {
    element.classList.remove("positive", "negative");
    const cssClass = valueClass(value);
    if (cssClass) element.classList.add(cssClass);
}

function setStatus(text, state) {
    const status = document.getElementById("status");
    status.classList.remove("success", "error");
    if (state) status.classList.add(state);
    status.innerHTML =
        `<span class="status-dot"></span>${escapeHtml(text)}`;
}

function emptyRow(columns, message) {
    return `<tr><td colspan="${columns}" class="muted">${escapeHtml(message)}</td></tr>`;
}

function escapeHtml(value) {
    return String(value ?? "")
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll('"', "&quot;")
        .replaceAll("'", "&#039;");
}

document.addEventListener("DOMContentLoaded", () => {
    setupHoldingsTabs();
    loadDashboard();
});
