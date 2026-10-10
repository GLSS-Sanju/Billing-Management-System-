/* Billing Management System — front-end interactions */

function removeItemRow(btn) {
  const tbody = document.getElementById("items-body");
  const rows = tbody.querySelectorAll(".item-row");
  if (rows.length <= 1) return; // always keep at least one row
  btn.closest("tr").remove();
  recalcTotals();
}

function addItemRow() {
  const tbody = document.getElementById("items-body");
  const tr = document.createElement("tr");
  tr.className = "item-row";
  tr.innerHTML = `
    <td><input type="text" name="description[]" placeholder="Service or product description" required></td>
    <td class="col-num"><input type="number" step="0.01" min="0" name="quantity[]" value="1" class="qty-input"></td>
    <td class="col-num"><input type="number" step="0.01" min="0" name="unit_price[]" value="0" class="price-input"></td>
    <td class="col-num line-total mono">0.00</td>
    <td><button type="button" class="btn-remove-row" onclick="removeItemRow(this)">&times;</button></td>
  `;
  tbody.appendChild(tr);
  recalcTotals();
}

function recalcTotals() {
  const symbol = window.CURRENCY_SYMBOL || "";
  const rows = document.querySelectorAll("#items-body .item-row");
  let subtotal = 0;

  rows.forEach((row) => {
    const qty = parseFloat(row.querySelector(".qty-input")?.value || 0);
    const price = parseFloat(row.querySelector(".price-input")?.value || 0);
    const lineTotal = (qty || 0) * (price || 0);
    subtotal += lineTotal;
    const cell = row.querySelector(".line-total");
    if (cell) cell.textContent = lineTotal.toFixed(2);
  });

  const taxRate = parseFloat(document.getElementById("tax_rate")?.value || 0);
  const discount = parseFloat(document.getElementById("discount")?.value || 0);

  const afterDiscount = Math.max(subtotal - (discount || 0), 0);
  const taxAmount = afterDiscount * ((taxRate || 0) / 100);
  const total = afterDiscount + taxAmount;

  setText("preview-subtotal", symbol + subtotal.toFixed(2));
  setText("preview-discount", symbol + (discount || 0).toFixed(2));
  setText("preview-tax", symbol + taxAmount.toFixed(2));
  setText("preview-total", symbol + total.toFixed(2));
}

function setText(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value;
}

function initInvoiceForm() {
  const table = document.getElementById("items-table");
  if (!table) return;

  document.getElementById("add-item-btn")?.addEventListener("click", addItemRow);

  table.addEventListener("input", (e) => {
    if (e.target.classList.contains("qty-input") || e.target.classList.contains("price-input")) {
      recalcTotals();
    }
  });

  document.getElementById("tax_rate")?.addEventListener("input", recalcTotals);
  document.getElementById("discount")?.addEventListener("input", recalcTotals);

  recalcTotals();
}

// Auto-dismiss flash messages after a few seconds
document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll(".flash").forEach((el) => {
    setTimeout(() => {
      el.style.transition = "opacity 0.4s ease";
      el.style.opacity = "0";
      setTimeout(() => el.remove(), 400);
    }, 4000);
  });
});
