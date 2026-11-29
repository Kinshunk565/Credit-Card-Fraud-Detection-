document.addEventListener("DOMContentLoaded", () => {
  // Elements
  const txForm = document.getElementById("txForm");
  const amountInput = document.getElementById("amount");
  const merchantInput = document.getElementById("merchant");
  const timestampInput = document.getElementById("timestamp");
  const locationInput = document.getElementById("location");
  const cardPresentOptions = document.querySelectorAll(".toggle-option");
  const cardInput = document.getElementById("cardNumber");
  const submitBtn = document.getElementById("submitBtn");

  const scoreResultEmpty = document.getElementById("scoreResultEmpty");
  const scoreResultCard = document.getElementById("scoreResultCard");
  const scoreNumber = document.getElementById("scoreNumber");
  const creditScoreNumber = document.getElementById("creditScoreNumber");
  const creditRatingBadge = document.getElementById("creditRatingBadge");
  const verdictBadge = document.getElementById("verdictBadge");
  const actionText = document.getElementById("actionText");
  const maskedCardText = document.getElementById("maskedCardText");
  const declineNoticeBox = document.getElementById("declineNoticeBox");
  const declineCodeBadge = document.getElementById("declineCodeBadge");
  const declineReasonText = document.getElementById("declineReasonText");
  const reasonsList = document.getElementById("reasonsList");
  const howToImproveList = document.getElementById("howToImproveList");
  const merchantRecList = document.getElementById("merchantRecList");
  const formErrorAlert = document.getElementById("formErrorAlert");

  const totalTxEl = document.getElementById("totalTx");
  const flaggedTxEl = document.getElementById("flaggedTx");
  const fraudTxEl = document.getElementById("fraudTx");
  const approvedTxEl = document.getElementById("approvedTx");
  const avgScoreEl = document.getElementById("avgScore");
  const txTableBody = document.getElementById("txTableBody");
  const filterBtns = document.querySelectorAll(".filter-btn");

  let currentCardPresent = false;
  let currentFilter = "ALL";

  // Set default timestamp to now in local datetime-local format
  function setCurrentTimestamp() {
    const now = new Date();
    now.setMinutes(now.getMinutes() - now.getTimezoneOffset());
    timestampInput.value = now.toISOString().slice(0, 16);
  }
  setCurrentTimestamp();

  // Toggle Card Present / Not Present
  cardPresentOptions.forEach(opt => {
    opt.addEventListener("click", () => {
      cardPresentOptions.forEach(o => o.classList.remove("active"));
      opt.classList.add("active");
      currentCardPresent = opt.dataset.value === "true";
    });
  });

  // Presets definition
  const presets = {
    normal: {
      amount: "42.50",
      merchant: "Walmart Supercenter",
      location: "New York, US",
      cardPresent: true,
      card: "4111222233331001",
      offsetHours: 0
    },
    suspicious: {
      amount: "649.00",
      merchant: "Best Buy Online",
      location: "Miami, US",
      cardPresent: false,
      card: "4242424242425002",
      offsetHours: -14 // early morning window
    },
    fraud: {
      amount: "1850.00",
      merchant: "Binance Crypto Voucher",
      location: "Lagos, NG",
      cardPresent: false,
      card: "5500000000009903",
      offsetHours: -15
    },
    probe: {
      amount: "1.99",
      merchant: "Unknown Overseas Electronics",
      location: "Kyiv, UA",
      cardPresent: false,
      card: "4000001234567890",
      offsetHours: -16
    }
  };

  window.loadPreset = function(type) {
    const p = presets[type];
    if (!p) return;
    amountInput.value = p.amount;
    merchantInput.value = p.merchant;
    locationInput.value = p.location;
    cardInput.value = p.card;

    // Set toggle
    cardPresentOptions.forEach(o => {
      if ((o.dataset.value === "true") === p.cardPresent) {
        o.classList.add("active");
      } else {
        o.classList.remove("active");
      }
    });
    currentCardPresent = p.cardPresent;

    // Compute synthetic timestamp
    const d = new Date();
    d.setHours(d.getHours() + p.offsetHours);
    d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
    timestampInput.value = d.toISOString().slice(0, 16);
  };

  // Fetch Dashboard Summary
  async function fetchSummary() {
    try {
      const res = await fetch("/api/v1/dashboard/summary");
      if (!res.ok) return;
      const data = await res.json();
      totalTxEl.textContent = data.total_transactions;
      flaggedTxEl.textContent = data.flagged_count;
      fraudTxEl.textContent = data.fraud_blocked_count;
      approvedTxEl.textContent = data.approved_count;
      avgScoreEl.textContent = (data.average_risk_score * 100).toFixed(1) + "%";
    } catch (e) {
      console.error("Failed to load dashboard summary:", e);
    }
  }

  // Fetch Transactions Ledger
  async function fetchTransactions() {
    try {
      let url = "/api/v1/transactions?limit=50";
      if (currentFilter !== "ALL") {
        url += `&status=${currentFilter}`;
      }
      const res = await fetch(url);
      if (!res.ok) return;
      const txs = await res.json();
      renderTable(txs);
    } catch (e) {
      console.error("Failed to fetch transactions:", e);
    }
  }

  function renderTable(txs) {
    if (!txs || txs.length === 0) {
      txTableBody.innerHTML = `<tr><td colspan="8" style="text-align:center; color: var(--text-muted); padding: 2rem;">No transactions matching criteria.</td></tr>`;
      return;
    }

    txTableBody.innerHTML = txs.map(tx => {
      const scorePct = tx.risk_percentage;
      let scoreColor = "var(--risk-low)";
      if (scorePct >= 70) scoreColor = "var(--risk-high)";
      else if (scorePct >= 35) scoreColor = "var(--risk-medium)";

      const formattedDate = new Date(tx.timestamp).toLocaleString();
      const amountStr = `$${tx.amount.toFixed(2)}`;

      return `
        <tr>
          <td><code style="color:var(--text-secondary);">${tx.id}</code></td>
          <td>${formattedDate}</td>
          <td><strong>${escapeHtml(tx.merchant)}</strong><br><small style="color:var(--text-muted);">${tx.merchant_category}</small></td>
          <td><strong>${amountStr}</strong></td>
          <td>${escapeHtml(tx.location)} <br><small style="color:var(--text-muted);">${tx.card_present ? 'Physical Chip' : 'CNP (Online)'}</small></td>
          <td>
            <span style="font-weight:700; color:${scoreColor};">${scorePct}%</span><br>
            <small style="color:var(--text-muted);">Credit: <strong>${tx.credit_score || 'N/A'}</strong></small>
          </td>
          <td>
            <span class="status-badge status-${tx.status}">${tx.status.replace(/_/g, " ")}</span>
          </td>
          <td>
            ${tx.status !== "FLAGGED_FOR_REVIEW" ? 
              `<button class="action-btn" onclick="updateTxStatus('${tx.id}', 'FLAGGED_FOR_REVIEW')">Review</button>` : ''}
            ${tx.status !== "RESOLVED_LEGITIMATE" && tx.status !== "AUTO_APPROVED" ? 
              `<button class="action-btn btn-success" onclick="updateTxStatus('${tx.id}', 'RESOLVED_LEGITIMATE')">Approve</button>` : ''}
            ${tx.status !== "CONFIRMED_FRAUD" && tx.status !== "BLOCKED" ? 
              `<button class="action-btn btn-danger" onclick="updateTxStatus('${tx.id}', 'CONFIRMED_FRAUD')">Block</button>` : ''}
          </td>
        </tr>
      `;
    }).join("");
  }

  window.updateTxStatus = async function(txId, newStatus) {
    try {
      const res = await fetch(`/api/v1/transactions/${txId}/status`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: newStatus, reviewer_notes: "Status updated by fraud analyst via dashboard." })
      });
      if (res.ok) {
        await fetchSummary();
        await fetchTransactions();
      } else {
        alert("Could not update transaction status.");
      }
    } catch (e) {
      console.error(e);
      alert("Error updating transaction status.");
    }
  };

  // Filter Buttons
  filterBtns.forEach(btn => {
    btn.addEventListener("click", () => {
      filterBtns.forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      currentFilter = btn.dataset.filter;
      fetchTransactions();
    });
  });

  // Handle Form Submission
  txForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    formErrorAlert.style.display = "none";
    formErrorAlert.innerHTML = "";

    const amount = parseFloat(amountInput.value);
    const merchant = merchantInput.value.trim();
    const location = locationInput.value.trim();
    const rawTime = timestampInput.value;
    const cardVal = cardInput.value.trim();

    if (isNaN(amount) || amount <= 0) {
      showError("Please enter a valid amount greater than $0.00.");
      return;
    }
    if (!merchant) {
      showError("Please enter a merchant name.");
      return;
    }
    if (!location) {
      showError("Please enter a transaction location.");
      return;
    }

    // Convert local datetime input to ISO-8601 UTC
    const dateObj = new Date(rawTime);
    const isoTimestamp = dateObj.toISOString();

    const payload = {
      amount: amount,
      merchant: merchant,
      timestamp: isoTimestamp,
      location: location,
      card_present: currentCardPresent,
      card_number: cardVal || undefined,
      currency: "USD"
    };

    submitBtn.disabled = true;
    submitBtn.textContent = "Evaluating Authorization...";

    try {
      const res = await fetch("/api/v1/score", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });

      const data = await res.json();

      if (!res.ok) {
        let msg = data.message || "Failed to score transaction.";
        if (data.details) {
          msg += "<br><ul style='margin-top:0.5rem; padding-left:1.2rem;'>" + 
                 data.details.map(d => `<li>${escapeHtml(d.field)}: ${escapeHtml(d.message)}</li>`).join("") + 
                 "</ul>";
        }
        showError(msg);
        return;
      }

      // Render Score Result
      renderScorecard(data);

      // Refresh Ledger and Metrics
      await fetchSummary();
      await fetchTransactions();

    } catch (err) {
      console.error(err);
      showError("Network error: Could not reach scoring server.");
    } finally {
      submitBtn.disabled = false;
      submitBtn.textContent = "Evaluate Risk & Score Transaction";
    }
  });

  function renderScorecard(data) {
    scoreResultEmpty.style.display = "none";
    scoreResultCard.style.display = "block";

    scoreNumber.textContent = `${data.risk_percentage}%`;
    maskedCardText.textContent = `Card: ${data.masked_card}`;
    actionText.textContent = `Recommendation: ${data.recommended_action.replace(/_/g, " ")}`;

    // Populate Credit & Trust Score
    if (creditScoreNumber) {
      creditScoreNumber.textContent = data.credit_score || "N/A";
      let csColor = "var(--risk-low)";
      if (data.credit_score < 580) csColor = "var(--risk-high)";
      else if (data.credit_score < 670) csColor = "var(--risk-medium)";
      else if (data.credit_score < 750) csColor = "#1d4ed8";
      creditScoreNumber.style.color = csColor;
    }
    if (creditRatingBadge) {
      creditRatingBadge.textContent = `${data.credit_rating || 'STANDARD'} TRUST`;
    }

    // Verdict Badge & Colors
    verdictBadge.textContent = data.verdict;
    verdictBadge.className = "verdict-badge";

    if (data.risk_level === "HIGH") {
      verdictBadge.classList.add("verdict-fraudulent");
      scoreNumber.style.color = "var(--risk-high)";
    } else if (data.risk_level === "MEDIUM") {
      verdictBadge.classList.add("verdict-suspicious");
      scoreNumber.style.color = "var(--risk-medium)";
    } else {
      verdictBadge.classList.add("verdict-legitimate");
      scoreNumber.style.color = "var(--risk-low)";
    }

    // Decline Diagnostics Box
    if (declineNoticeBox) {
      if (data.decline_reason && (data.risk_level === "HIGH" || data.risk_level === "MEDIUM")) {
        declineNoticeBox.style.display = "block";
        declineNoticeBox.className = (data.risk_level === "HIGH" ? "decline-box" : "decline-box warning");
        if (declineCodeBadge) declineCodeBadge.textContent = data.decline_code || "DEC_HOLD";
        if (declineReasonText) declineReasonText.textContent = data.decline_reason;
      } else {
        declineNoticeBox.style.display = "none";
      }
    }

    // Reasons list
    reasonsList.innerHTML = (data.reasons || []).map(r => {
      let severityClass = "low";
      if (data.risk_level === "HIGH") severityClass = "high";
      else if (data.risk_level === "MEDIUM") severityClass = "medium";
      return `<li class="reason-item ${severityClass}">${escapeHtml(r)}</li>`;
    }).join("");

    // Remediation: How cardholder can get approved
    if (howToImproveList) {
      howToImproveList.innerHTML = (data.how_to_improve || []).map(item => {
        return `<li class="remediation-item">
          <svg class="check-icon" width="16" height="16" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
            <path fill-rule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clip-rule="evenodd" />
          </svg>
          <span>${escapeHtml(item)}</span>
        </li>`;
      }).join("");
    }

    // Merchant recommendations
    if (merchantRecList) {
      merchantRecList.innerHTML = (data.merchant_recommendations || []).map(item => {
        return `<li class="remediation-item">
          <svg class="check-icon" width="16" height="16" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true">
            <path fill-rule="evenodd" d="M10 18a8 8 0 100-16 8 8 0 000 16zm3.707-9.293a1 1 0 00-1.414-1.414L9 10.586 7.707 9.293a1 1 0 00-1.414 1.414l2 2a1 1 0 001.414 0l4-4z" clip-rule="evenodd" />
          </svg>
          <span>${escapeHtml(item)}</span>
        </li>`;
      }).join("");
    }
  }

  function showError(msg) {
    formErrorAlert.innerHTML = msg;
    formErrorAlert.style.display = "block";
  }

  function escapeHtml(str) {
    if (!str) return "";
    return str
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  // Initial load
  fetchSummary();
  fetchTransactions();
});
