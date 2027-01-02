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


const LIVE_REFRESH_INTERVAL_MS = 60_000;
const LIVE_INITIAL_REFRESH_DELAY_MS = 1_000;

let liveRefreshTimer = null;
let liveRefreshInFlight = false;
let liveUpdatesStarted = false;

function scheduleLiveRefresh(delay = LIVE_REFRESH_INTERVAL_MS) {
    clearTimeout(liveRefreshTimer);

    if (document.visibilityState !== "visible") return;

    liveRefreshTimer = setTimeout(() => {
        runLiveRefresh(true);
    }, delay);
}

async function fetchCurrentValuation() {
    const response = await fetch("/api/dashboard/current", {
        headers: { "Accept": "application/json" },
        cache: "no-store"
    });

    if (!response.ok) {
        throw new Error(`Current valuation returned HTTP ${response.status}`);
    }

    const data = await response.json();

    if (data.error) {
        throw new Error(data.error);
    }

    return data;
}

const QUOTE_REFRESH_POLL_INTERVAL_MS = 1500;
const QUOTE_REFRESH_MAX_WAIT_MS = 15 * 60 * 1000;

async function triggerQuoteRefresh() {
    try {
        const response = await fetch("/api/market-data/quotes/refresh", {
            method: "POST",
            headers: { "Accept": "application/json" },
            cache: "no-store"
        });

        const result = await response.json();

        if (response.status === 429) {
            return {
                state: "cooldown",
                retryAfter: Number(result.retry_after_seconds) || 60
            };
        }

        if (response.status === 202 && result.job_id) {
            return await waitForQuoteRefresh(result.job_id);
        }

        if (!response.ok) {
            console.warn("Quote refresh failed:", result);
            return { state: "failed", error: result.error };
        }

        return { state: result.status || "failed" };
    } catch (error) {
        console.warn("Unable to trigger quote refresh:", error);
        return { state: "failed", error: error.message };
    }
}

function sleep(milliseconds) {
    return new Promise(resolve => setTimeout(resolve, milliseconds));
}

async function waitForQuoteRefresh(jobId) {
    const startedAt = Date.now();

    while (Date.now() - startedAt < QUOTE_REFRESH_MAX_WAIT_MS) {
        await sleep(QUOTE_REFRESH_POLL_INTERVAL_MS);

        try {
            const response = await fetch(
                `/api/market-data/quotes/refresh/${encodeURIComponent(jobId)}`,
                {
                    headers: { "Accept": "application/json" },
                    cache: "no-store"
                }
            );

            if (!response.ok) {
                throw new Error(
                    `Quote-refresh status returned HTTP ${response.status}`
                );
            }

            const job = await response.json();

            if (job.status === "completed") {
                return { state: "completed", job };
            }

            if (job.status === "failed") {
                return {
                    state: "failed",
                    error: job.error || "Quote refresh failed."
                };
            }

            if (job.status === "cooldown") {
                return {
                    state: "cooldown",
                    retryAfter: Number(job.retry_after_seconds) || 60
                };
            }

            if (job.status === "already_running") {
                return { state: "already_running" };
            }

            if (job.status === "not_found") {
                return { state: "failed", error: "Quote-refresh job not found." };
            }
        } catch (error) {
            console.warn("Quote-refresh status polling failed:", error);
            return { state: "failed", error: error.message };
        }
    }

    return {
        state: "failed",
        error: "Quote refresh did not finish within the 15-minute wait limit."
    };
}

function applyCurrentValuation(data) {
    if (!data || !Array.isArray(data.securities)) {
        throw new Error("Current valuation response has an invalid structure");
    }

    // Match each current security to its historical dashboard row.
    const currentByAccountSecurity = new Map(
        data.securities.map(item => [
            String(item.account_security_id),
            item
        ])
    );

    allHoldings = allHoldings.map(holding => {
        const current = currentByAccountSecurity.get(
            String(holding.account_security_id)
        );

        if (!current) return holding;

        const updated = { ...holding };

        // Keep the last displayed value if the current API has no usable price.
        if (
            hasNumericValue(current.price) &&
            current.price_currency
        ) {
            updated.current_price = current.price;
            updated.current_price_currency = current.price_currency;
            updated.average_cost_currency = current.price_currency;
            updated.price_date = current.price_date;
            updated.price_source = current.price_source;
            updated.price_provider = current.provider;
            updated.freshness_status = current.freshness_status;
        }

        if (hasNumericValue(current.inr_value)) {
            updated.current_value = Number(current.inr_value);
        }

        if (hasNumericValue(current.security_xirr_percent)) {
            updated.security_xirr_percent =
                Number(current.security_xirr_percent);
        }

        // Recalculate holding P&L only when cost basis can be converted
        // reliably to INR using the FX rate supplied by the current API.
        if (
            hasNumericValue(current.inr_value) &&
            hasNumericValue(current.cost_basis) &&
            current.fx &&
            hasNumericValue(current.fx.rate)
        ) {
            const costInr =
                Number(current.cost_basis) * Number(current.fx.rate);
            const pnlInr = Number(current.inr_value) - costInr;

            updated.cost_value = costInr;
            updated.unrealized_pnl = pnlInr;
            updated.unrealized_pnl_percent = costInr !== 0
                ? (pnlInr / Math.abs(costInr)) * 100
                : null;
        }

        return updated;
    });

    // Do not replace aggregate summary cards with partial valuations.
    // Stale-but-available observations remain usable; missing components do not.
    const missingComponents = data.data_quality &&
        data.data_quality.missing_components;

    const aggregateValuationComplete =
        Array.isArray(missingComponents) &&
        missingComponents.length === 0;

    // Update the existing summary cards in place.
    if (
        aggregateValuationComplete &&
        hasNumericValue(data.portfolio_value_inr)
    ) {
        setMetric("portfolio-value", data.portfolio_value_inr);
        // The historical invested-capital figure remains unchanged.
        // Portfolio return is recalculated below only if its original
        // numeric value was retained in the dashboard state.
        if (hasNumericValue(window.dashboardInvestedCapital)) {
            const currentReturn =
                Number(data.portfolio_value_inr) -
                Number(window.dashboardInvestedCapital);

            setMetric("portfolio-return", currentReturn);
            setMetric(
                "portfolio-return-percent",
                Number(window.dashboardInvestedCapital) !== 0
                    ? currentReturn /
                      Number(window.dashboardInvestedCapital) * 100
                    : null,
                "percent"
            );

            setValueClass(
                document.getElementById("portfolio-return"),
                currentReturn
            );
            setValueClass(
                document.getElementById("portfolio-return-percent"),
                Number(window.dashboardInvestedCapital) !== 0
                    ? currentReturn /
                      Number(window.dashboardInvestedCapital) * 100
                    : null
            );
        }
    }

    if (aggregateValuationComplete) {
        if (hasNumericValue(data.retirement_value_inr)) {
            setMetric("retirement-balance", data.retirement_value_inr);
        }

        if (hasNumericValue(data.net_worth_inr)) {
            setMetric("net-worth", data.net_worth_inr);
        }

        if (hasNumericValue(data.portfolio_xirr_percent)) {
            setMetric(
                "portfolio-xirr",
                data.portfolio_xirr_percent,
                "percent"
            );
        }

        if (hasNumericValue(data.net_worth_daily_change)) {
            setSignedMetric(
                "net-worth-daily-change",
                data.net_worth_daily_change
            );
        }

        if (hasNumericValue(data.net_worth_daily_change_percent)) {
            setMetric(
                "net-worth-daily-percent",
                data.net_worth_daily_change_percent,
                "percent"
            );
            setValueClass(
                document.getElementById("net-worth-daily-percent"),
                data.net_worth_daily_change_percent
            );
        }

        if (hasNumericValue(data.retirement_daily_change)) {
            setSignedMetric(
                "retirement-daily-change",
                data.retirement_daily_change,
                true
            );
        }
    }

    if (data.valuation_date) {
        document.getElementById("overview-valuation-date").textContent =
            formatDate(data.valuation_date);
        document.getElementById("valuation-date").textContent =
            formatDate(data.valuation_date);
    }

    // Recalculate account totals from the merged holdings and current cash.
    const currentAccounts = new Map(
        (data.accounts || []).map(account => [
            String(account.account_id),
            account
        ])
    );

    // Aggregate account securities strictly from the current API response.
    // Never mix historical holding values into a current account valuation.
    const securitiesByAccount = new Map();

    (data.securities || []).forEach(item => {
        const key = String(item.account_id);
        const current = securitiesByAccount.get(key) || {
            value: 0,
            cost: 0,
            pnl: 0,
            holdingCount: 0,
            valueComplete: true,
            pnlComplete: true
        };

        current.holdingCount += 1;

        if (hasNumericValue(item.inr_value)) {
            current.value += Number(item.inr_value);
        } else {
            current.valueComplete = false;
            current.pnlComplete = false;
        }

        if (
            hasNumericValue(item.inr_value) &&
            hasNumericValue(item.cost_basis) &&
            item.fx &&
            hasNumericValue(item.fx.rate)
        ) {
            const costInr =
                Number(item.cost_basis) * Number(item.fx.rate);

            current.cost += costInr;
            current.pnl += Number(item.inr_value) - costInr;
        } else {
            current.pnlComplete = false;
        }

        securitiesByAccount.set(key, current);
    });

    const retirementByAccount = new Map(
        (data.retirement_accounts || []).map(account => [
            String(account.account_id),
            account
        ])
    );

    const historicalAccounts = window.dashboardAccounts || [];

    const updatedAccounts = historicalAccounts.map(account => {
        const key = String(account.account_id);
        const current = currentAccounts.get(key);
        const securities = securitiesByAccount.get(key);

        if (current || securities) {
            const cashComplete = current &&
                hasNumericValue(current.cash_value_inr);

            const cashValue = cashComplete
                ? Number(current.cash_value_inr)
                : Number(account.total_cash || 0);

            const securitiesComplete =
                !securities || securities.valueComplete;

            const securitiesValue = !securities
                ? 0
                : securitiesComplete
                    ? securities.value
                    : Number(account.total_securities_value || 0);

            const componentsComplete =
                cashComplete && securitiesComplete;

            const updated = {
                ...account,

                // Keep all account value columns on the same valuation basis.
                total_cash: componentsComplete
                    ? cashValue
                    : account.total_cash,
                total_securities_value: componentsComplete
                    ? securitiesValue
                    : account.total_securities_value,
                total_account_value: componentsComplete
                    ? cashValue + securitiesValue
                    : account.total_account_value
            };

            if (hasNumericValue(current.account_xirr_percent)) {
                updated.account_xirr_percent =
                    Number(current.account_xirr_percent);
            }

            if (hasNumericValue(current.daily_change)) {
                updated.daily_change = Number(current.daily_change);
            }

            if (hasNumericValue(current.daily_change_percent)) {
                updated.daily_change_percent =
                    Number(current.daily_change_percent);
            }

            // Update account P&L only when every current holding has
            // a usable current value and convertible cost basis.
            if (
                securities &&
                securities.holdingCount > 0 &&
                securities.pnlComplete
            ) {
                updated.total_unrealized_pnl = securities.pnl;
                updated.unrealized_pnl_percent =
                    securities.cost !== 0
                        ? securities.pnl / Math.abs(securities.cost) * 100
                        : null;
            }

            return updated;
        }

        // Balance-only accounts use the current retirement snapshot.
        const retirement = retirementByAccount.get(key);
        if (retirement && hasNumericValue(retirement.inr_value)) {
            const updated = {
                ...account,
                total_account_value: Number(retirement.inr_value)
            };

            if (hasNumericValue(retirement.daily_change)) {
                updated.daily_change = Number(retirement.daily_change);
            }

            if (hasNumericValue(retirement.daily_change_percent)) {
                updated.daily_change_percent =
                    Number(retirement.daily_change_percent);
            }

            return updated;
        }

        return account;
    });

    window.dashboardAccounts = updatedAccounts;
    renderAccounts(updatedAccounts);
    renderHoldings(allHoldings);
}

async function runLiveRefresh(refreshQuotes = true) {
    if (
        liveRefreshInFlight ||
        document.visibilityState !== "visible"
    ) {
        return;
    }

    liveRefreshInFlight = true;
    let nextDelay = LIVE_REFRESH_INTERVAL_MS;

    try {
        let refreshState = { state: "initial" };

        if (refreshQuotes) {
            refreshState = await triggerQuoteRefresh();

            if (refreshState.state === "cooldown") {
                nextDelay = Math.max(
                    LIVE_REFRESH_INTERVAL_MS,
                    refreshState.retryAfter * 1000
                );
            }
        }

        // Do not start another request after the user leaves the dashboard.
        if (document.visibilityState !== "visible") return;

        const currentData = await fetchCurrentValuation();

        if (document.visibilityState !== "visible") return;

        applyCurrentValuation(currentData);

        if (currentData.status === "INCOMPLETE") {
            setStatus("Live · Incomplete data", "");
        } else if (refreshState.state === "failed") {
            setStatus("Live · Refresh unavailable", "");
        } else if (refreshState.state === "already_running") {
            setStatus("Live · Another refresh is running", "");
        } else if (refreshState.state === "cooldown") {
            setStatus("Live · Latest available", "success");
        } else {
            setStatus("Live · Updated", "success");
        }
    } catch (error) {
        // Keep the last successful dashboard values visible.
        console.warn("Current dashboard update failed:", error);
        setStatus("Live · Last update retained", "");
    } finally {
        liveRefreshInFlight = false;

        if (document.visibilityState === "visible") {
            scheduleLiveRefresh(nextDelay);
        }
    }
}

function startLiveUpdates() {
    if (liveUpdatesStarted) return;
    liveUpdatesStarted = true;

    // Let the historical dashboard remain undisturbed during initial load.
    scheduleLiveRefresh(LIVE_INITIAL_REFRESH_DELAY_MS);
}

document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "hidden") {
        clearTimeout(liveRefreshTimer);
        return;
    }

    if (liveRefreshInFlight) return;

    // Resume with a short delay instead of triggering an immediate quote refresh.
    scheduleLiveRefresh(LIVE_INITIAL_REFRESH_DELAY_MS);
});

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
        window.dashboardAccounts = data.accounts || [];
        renderAccounts(window.dashboardAccounts);
        renderClassifications(data.classifications || []);
        allHoldings = data.securities || [];
        renderHoldings(allHoldings);

        // Historical data is now visible. Overlay the latest persisted
        // quotes without triggering another provider refresh.
        try {
            const currentData = await fetchCurrentValuation();
            applyCurrentValuation(currentData);

            if (currentData.status === "INCOMPLETE") {
                setStatus("Live · Incomplete data", "");
            } else {
                setStatus("Live · Latest available", "success");
            }
        } catch (currentError) {
            // A current-valuation failure must not invalidate the
            // successfully rendered historical dashboard.
            console.warn(
                "Initial current valuation unavailable; historical dashboard retained:",
                currentError
            );
            setStatus("Updated", "success");
        }

        errorMessage.classList.add("hidden");
        return true;
    } catch (error) {
        console.error("Failed to load dashboard:", error);
        setStatus("Unavailable", "error");
        errorMessage.textContent =
            "Unable to load portfolio data. Please check the Portfolio Tracker service.";
        errorMessage.classList.remove("hidden");
        return false;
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
    window.dashboardInvestedCapital = hasNumericValue(o.invested_capital)
        ? Number(o.invested_capital)
        : null;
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
            <td>${formatPrice(item.average_cost, item.average_cost_currency || "INR")}</td>
            <td>${formatPrice(item.current_price, item.current_price_currency || "INR")}</td>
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
                <div><span>Average Cost</span><strong>${formatPrice(item.average_cost, item.average_cost_currency || "INR")}</strong></div>
                <div><span>Current Price</span><strong>${formatPrice(item.current_price, item.current_price_currency || "INR")}</strong></div>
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

function formatPrice(value, currency = "INR") {
    if (!hasNumericValue(value)) return "—";

    const amount = priceFormatter.format(Number(value));
    return currency === "INR" ? `₹${amount}` : `${currency} ${amount}`;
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
    if (window.__portfolioDashboardInitializationStarted) return;

    window.__portfolioDashboardInitializationStarted = true;

    setupHoldingsTabs();

    loadDashboard().then(loaded => {
        if (loaded) {
            startLiveUpdates();
        }
    });
});
