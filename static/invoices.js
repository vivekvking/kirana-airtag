// Owner invoice upload -> catalogue/unit validation -> explicit received order.
let invoiceRuns = [], invoiceBusy = false, invoicePreviewURL = null, invoiceCurrent = null;
const invoiceError = message => {
  $('#invoice-error').textContent = message;
  $('#invoice-error').hidden = !message;
};
function invoiceControls() {
  $('#invoice-file').disabled = invoiceBusy;
  $('#invoice-extract').disabled = invoiceBusy;
  $('#invoice-refresh').disabled = invoiceBusy;
  document.querySelectorAll('[data-invoice-open], #invoice-validate, #invoice-confirm').forEach(button => button.disabled = invoiceBusy);
  $('#invoice-results').setAttribute('aria-busy', String(invoiceBusy));
}
function renderInvoiceResult() {
  const run = invoiceCurrent;
  if(!run) {
    $('#invoice-results').innerHTML = '<p class="invoice-empty">Your validated invoice items will appear here.</p>';
    return;
  }
  const validation = run.validation, data = validation?.result || run.extraction, usage = run.usage;
  const cost = usage.cost == null ? 'Cost unavailable' : `$${usage.cost.toFixed(6)} reported cost`;
  const tokens = usage.total_tokens == null ? 'Tokens unavailable' : `${usage.total_tokens.toLocaleString()} tokens`;
  const status = !validation ? 'Not yet checked against inventory' : validation.status === 'ready' ? 'Inventory matched · units checked · ready to add' : 'Needs review · see the alerts below';
  const corrections = validation?.corrections.length ? `<div class="notes-box"><strong>UNIT CORRECTIONS</strong>${validation.corrections.map(entry => escapeHTML(entry.message)).join('<br>')}</div>` : '';
  const added = run.order_id ? `<div class="success-line">Added to received orders · ${escapeHTML(run.order_id.slice(0,11).toUpperCase())}.<br>Open the received order below for its current fulfilment status.</div>` : '';
  $('#invoice-results').innerHTML = `<article class="invoice-run"><h3>Invoice items</h3><p class="invoice-metrics">${escapeHTML(run.model)} · ${(run.elapsed_ms/1000).toFixed(2)} s<br>${escapeHTML(tokens)} · ${escapeHTML(cost)}</p><p class="visually-small">Source: ${escapeHTML(data.language)} → English · ${escapeHTML(new Date(run.created_at).toLocaleString())}</p>${added}<div class="notes-box ${validation?.status === 'needs_review' ? 'warning' : ''}">${escapeHTML(status)}</div>${data.items.length ? itemTable(data) : '<p>No product lines extracted.</p>'}${corrections}${data.delivery_notes ? `<div class="notes-box"><strong>DELIVERY NOTES</strong>${escapeHTML(data.delivery_notes)}</div>` : ''}${data.warnings.length ? `<div class="notes-box warning" role="alert"><strong>PLEASE REVIEW</strong>${data.warnings.map(escapeHTML).join('<br>')}</div>` : ''}<div class="invoice-buttons"><button type="button" class="secondary" id="invoice-validate">${validation ? 'Recheck inventory & units' : 'Validate inventory & units'}</button>${run.order_id ? '<button type="button" class="primary" id="invoice-view-order">View received order</button>' : data.items.length ? '<button type="button" class="primary" id="invoice-confirm">Confirm & add to received orders</button>' : ''}<button type="button" class="secondary" id="invoice-download">Download JSON</button></div>${validation?.status === 'needs_review' && !run.order_id ? '<p class="visually-small">Confirming adds a received draft marked Needs review. No stock is reserved until all items are resolved.</p>' : ''}${jsonDetails(run)}</article>`;
  $('#invoice-download').onclick = () => download(invoiceCurrent);
  $('#invoice-validate').onclick = () => invoiceAction('validate');
  if($('#invoice-confirm')) $('#invoice-confirm').onclick = () => invoiceAction('confirm');
  if($('#invoice-view-order')) $('#invoice-view-order').onclick = () => {
    const card = document.querySelector(`[data-order-id="${invoiceCurrent.order_id}"]`);
    (card || $('#orders')).scrollIntoView({behavior:'smooth',block:'start'});
  };
  invoiceControls();
}
function renderInvoiceHistory() {
  $('#invoice-history-list').innerHTML = invoiceRuns.length ? invoiceRuns.map(run => `<div class="invoice-history-row"><span><strong>${escapeHTML(run.model)}</strong> · ${run.extraction.items.length} items<br><small>${escapeHTML(new Date(run.created_at).toLocaleString())} · ${run.order_id ? 'Added to orders' : escapeHTML((run.validation_status || 'not_validated').replaceAll('_',' '))}</small></span><button type="button" class="secondary" data-invoice-open="${escapeHTML(run.id)}">Open</button></div>`).join('') : '<p class="visually-small">No saved extractions yet.</p>';
  document.querySelectorAll('[data-invoice-open]').forEach(button => button.onclick = () => {
    if(invoiceBusy) return;
    invoiceError(''); invoiceCurrent = invoiceRuns.find(run => run.id === button.dataset.invoiceOpen);
    renderInvoiceResult(); $('#invoice-results').scrollIntoView({behavior:'smooth',block:'start'});
  });
  invoiceControls();
}
async function loadInvoiceRuns() {
  try {
    invoiceRuns = await api('/api/invoice-extractions');
    if(invoiceCurrent) {
      invoiceCurrent = invoiceRuns.find(run => run.id === invoiceCurrent.id) || invoiceCurrent;
      renderInvoiceResult();
    }
    renderInvoiceHistory();
  } catch(error) { invoiceError(`Could not load saved extractions: ${error.message}`); }
}
async function invoiceAction(action) {
  if(invoiceBusy || !invoiceCurrent) return;
  invoiceBusy = true; invoiceError(''); invoiceControls();
  try {
    const result = await post(`/api/invoice-extractions/${encodeURIComponent(invoiceCurrent.id)}/${action}`, {});
    invoiceCurrent = action === 'confirm' ? result.run : result;
    renderInvoiceResult();
    if(action === 'confirm') {
      $('#invoice-status').textContent = `${result.created ? 'Added to received orders.' : 'This invoice is already in received orders.'} ${result.order.needs_review ? 'It needs review; no stock was reserved.' : ''}`;
      await loadOrders(); await loadInventory();
    } else $('#invoice-status').textContent = invoiceCurrent.validation.status === 'ready' ? 'Inventory and units checked. Ready to confirm.' : 'Validation found items to review. See the alerts.';
    await loadInvoiceRuns();
  } catch(error) { invoiceError(error.message); }
  finally { invoiceBusy = false; invoiceControls(); }
}
$('#invoice-file').onchange = () => {
  if(invoicePreviewURL) URL.revokeObjectURL(invoicePreviewURL);
  invoicePreviewURL = null; $('#invoice-preview').hidden = true;
  $('#invoice-preview').removeAttribute('src'); invoiceError('');
  const file = $('#invoice-file').files[0];
  if(!file) return;
  if(file.size > 10*1024*1024 || !file.size) { $('#invoice-file').value = ''; return invoiceError('Choose an image up to 10 MB.'); }
  if(!/\.(jpe?g|png|webp)$/i.test(file.name)) { $('#invoice-file').value = ''; return invoiceError('Choose a JPEG, PNG or WebP image.'); }
  invoicePreviewURL = URL.createObjectURL(file);
  $('#invoice-preview').src = invoicePreviewURL; $('#invoice-preview').hidden = false;
  invoiceCurrent = null; renderInvoiceResult();
  $('#invoice-status').textContent = 'Image ready. Extract and validate its items with Qwen3 VL 30B.';
};
$('#invoice-form').onsubmit = async event => {
  event.preventDefault(); if(invoiceBusy) return;
  const image = $('#invoice-file').files[0];
  if(!image) return invoiceError('Choose an invoice image first.');
  invoiceBusy = true; invoiceError(''); invoiceControls();
  $('#invoice-status').textContent = 'Reading invoice and checking inventory… Up to 3 minutes.';
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 210000);
  try {
    invoiceCurrent = await api('/api/invoice-extractions', {method:'POST', headers:{'Content-Type':image.type || 'application/octet-stream'}, body:image, signal:controller.signal});
    renderInvoiceResult(); await loadInvoiceRuns();
    $('#invoice-status').textContent = invoiceCurrent.validation.status === 'ready' ? 'Items validated. Review them and confirm to add to received orders.' : 'Invoice read. Some items need review; see the alerts before confirming.';
  } catch(error) {
    invoiceError(error.name === 'AbortError' ? 'The request timed out. Refresh saved runs before retrying; the server may have finished.' : error.message);
    $('#invoice-status').textContent = 'Could not finish invoice extraction.';
  } finally { clearTimeout(timer); invoiceBusy = false; invoiceControls(); }
};
$('#invoice-refresh').onclick = loadInvoiceRuns;
window.addEventListener('pagehide', () => { if(invoicePreviewURL) URL.revokeObjectURL(invoicePreviewURL); });
