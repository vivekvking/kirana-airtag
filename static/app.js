const $ = selector => document.querySelector(selector);
let orders = [], inventory = [], pending = false, currentResult = null;
let recording = null, voiceBusy = false, micStarting = false, recordTimer = null;
let localMessage = null, chatNotice = '', audioNotes = new Map();
const escapeHTML = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const shortId = order => order.id.slice(0, 11).toUpperCase();
function showError(message) { $('#error').textContent = message; $('#error').hidden = !message; }
async function api(path, options) {
  const response = await fetch(path, options);
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || 'Request failed. Please retry.');
  return body;
}
function post(path, body) { return api(path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)}); }
function isDraft(order) { return order && (order.submitted === false || order.availability_status === 'needs_clarification') && order.status !== 'cancelled'; }
const money = paise => new Intl.NumberFormat('en-IN', {style:'currency',currency:'INR'}).format(paise / 100);
function updateComposer() {
  const busy = pending || voiceBusy || micStarting;
  $('#submit').disabled = busy || Boolean(recording);
  $('#message').disabled = busy || Boolean(recording);
  $('#record-voice').disabled = busy;
  $('#new-order').disabled = busy || Boolean(recording);
  $('#audio-file').disabled = busy || Boolean(recording);
  $('#invoice-file').disabled = busy || Boolean(recording);
  document.querySelectorAll('[data-invoice-line]').forEach(button => button.disabled = busy || Boolean(recording));
  $('#submit').textContent = 'Send';
  $('#record-voice').textContent = recording ? '■ Send voice' : '● Voice';
  $('#record-voice').setAttribute('aria-label', recording ? 'Send voice note' : 'Record voice note');
  $('#message').placeholder = currentResult?.submitted ? 'Start your next order…' : 'Type a message…';
  const confirm = $('#confirm-order'); if(confirm) confirm.disabled = busy || Boolean(recording);
}
function invoiceHTML(invoice, partial=false) {
  return `<div class="invoice-receipt"><div class="invoice-heading"><strong>APNI KIRANA STORE</strong><span>${invoice.number ? 'INVOICE · DEMO' : partial ? 'MATCHED ITEMS ESTIMATE' : 'ORDER ESTIMATE'}</span></div><p>${escapeHTML(invoice.number || (partial ? 'Matched items only' : 'Order estimate'))}${invoice.issued_at ? `<br>${escapeHTML(new Date(invoice.issued_at).toLocaleString('en-IN'))}` : ''}</p><table><thead><tr><th>Item / quantity</th><th>Amount</th></tr></thead><tbody>${invoice.lines.map(line => `<tr><td><strong>${escapeHTML(line.name)}</strong><small>${escapeHTML(line.brand || '')} ${escapeHTML(line.variant || '')}</small><small>${line.quantity} ${escapeHTML(line.unit)} × ${money(line.rate_paise)} / ${escapeHTML(line.unit)}</small></td><td>${money(line.amount_paise)}</td></tr>`).join('')}</tbody><tfoot><tr><th>${partial ? 'Matched subtotal' : 'Total'}</th><td>${money(invoice.total_paise)}</td></tr></tfoot></table><small>${escapeHTML(invoice.note)}</small>${invoice.lines.some(line => line.demo_price) ? '<small>Sample product prices are for this demo.</small>' : ''}${invoice.number ? '<p class="invoice-thanks">Thank you for shopping with us.</p>' : ''}</div>`;
}
function voiceHTML(index, pendingVoice=false) {
  const note = audioNotes.get(index);
  return `<div class="voice-note"><span class="voice-note-icon" aria-hidden="true">♫</span><div><strong>Voice message</strong>${note ? `<audio controls preload="metadata" src="${escapeHTML(note.url)}" aria-label="Play voice message"></audio>` : '<div class="voice-wave" aria-hidden="true">▂ ▅ ▃ ▇ ▄ ▂ ▆ ▃ ▅ ▂ ▇ ▃ ▂ ▅</div>'}<small>${pendingVoice ? 'Processing voice note…' : note?.duration || 'Sent · audio available in this session only'}</small></div></div>`;
}
function itemTable(order) {
  return `<table class="item-list"><thead><tr><th>Item</th><th>Quantity</th></tr></thead><tbody>${order.items.map(item => `<tr><td>${escapeHTML(item.name)}${item.brand ? `<small>${escapeHTML(item.brand)}</small>` : ''}<small>${escapeHTML(item.original_text)}</small>${item.notes ? `<small>${escapeHTML(item.notes)}</small>` : ''}${item.availability ? `<small class="availability ${item.availability}">${escapeHTML(item.availability.replaceAll('_',' '))}</small>` : ''}</td><td>${item.quantity === null ? 'Confirm' : escapeHTML(item.quantity)} ${item.unit ? escapeHTML(item.unit) : '<small>Unit needed</small>'}</td></tr>`).join('')}</tbody></table>`;
}
function notes(order) {
  return `${order.delivery_notes ? `<div class="notes-box"><strong>DELIVERY & CUSTOMER NOTES</strong>${escapeHTML(order.delivery_notes)}</div>` : ''}${order.warnings.length ? `<div class="notes-box warning"><strong>NEEDS YOUR ANSWER</strong>${order.warnings.map(escapeHTML).join('<br>')}</div>` : ''}`;
}
function jsonDetails(order) { return `<details class="json-details"><summary>View structured JSON</summary><pre>${escapeHTML(JSON.stringify(order, null, 2))}</pre></details>`; }
function renderConversation(order=currentResult) {
  const messages = order?.conversation || [];
  const content = (message,index,processing=false) => message.source === 'voice' ? voiceHTML(index,processing) : message.source === 'invoice_image' && typeof imageMessageHTML === 'function' ? imageMessageHTML(index) : `<p>${escapeHTML(message.content)}</p>`;
  $('#conversation').innerHTML = '<div class="chat-day">TODAY · DEMO CONVERSATION</div><div class="chat-bubble assistant"><strong>Apni Kirana Store</strong><p>Namaste! Send your shopping list as a message, voice note or invoice image. Review your list, then confirm your order.</p></div>' + messages.map((message,index) => `<div class="chat-bubble ${message.role}">${message.role === 'assistant' ? '<strong>Apni Kirana Store</strong>' : ''}${content(message,index)}</div>`).join('') + (order?.invoice ? `<div class="chat-bubble assistant invoice-bubble">${invoiceHTML(order.invoice)}</div>` : '') + (localMessage ? `<div class="chat-bubble user">${content(localMessage,messages.length,true)}</div>` : '') + (pending || voiceBusy ? '<div class="chat-bubble assistant typing-indicator">● ● ● <span>Preparing your order…</span></div>' : '') + (chatNotice ? `<div class="chat-system" role="status">${escapeHTML(chatNotice)}</div>` : '');
  const feed = $('#conversation'); feed.scrollTop = feed.scrollHeight;
}
function renderResult(order) {
  currentResult = order;
  const placed = order.submitted === true || (order.submitted !== false && !isDraft(order));
  const canConfirm = order.submitted === false && order.availability_status === 'ready' && order.quote && order.quote_complete !== false;
  const imageFlow = order.source === 'invoice_image' && typeof imageItemsHTML === 'function';
  const preview = imageFlow ? imageItemsHTML(order) + (order.quote ? invoiceHTML(order.quote,order.quote_complete === false) : '<p class="visually-small">Order total will appear once items, quantities, units and prices are resolved.</p>') : placed ? itemTable(order) : order.quote ? invoiceHTML(order.quote) : itemTable(order);
  $('#preview-badge').textContent = placed ? 'Order created' : canConfirm ? 'Ready to confirm' : 'Draft';
  $('#result').innerHTML = `<div class="order-result"><div class="${placed ? 'success-line' : 'notes-box'}">${placed ? '✓ Order created · stock reserved' : canConfirm ? 'Review your list. Confirm below to place the order.' : 'Building your order together. No stock reserved yet.'}</div>${preview}${order.quote ? `${placed && !imageFlow ? `<div class="preview-total"><span>Total</span><strong>${money(order.quote.total_paise)}</strong></div>` : ''}<p class="visually-small">${order.quote.lines.some(line=>line.demo_price) ? 'Includes sample demo prices. ' : ''}No additional tax or delivery charge.</p>` : ''}${order.delivery_notes ? `<div class="notes-box">${escapeHTML(order.delivery_notes)}</div>` : ''}${canConfirm ? '<button class="primary" id="confirm-order">Confirm order</button><p class="visually-small">You can send changes in chat before confirming.</p>' : ''}${placed ? `<p class="visually-small">${shortId(order)} · Your invoice is in the chat.</p>` : ''}</div>`;
  if(canConfirm) $('#confirm-order').onclick = confirmCurrentOrder;
  if(imageFlow) bindInvoiceChoices(order);
  renderConversation(order); updateComposer();
  sessionStorage.setItem('kiranaChat', order.id);
}
function newOrder() {
  if(pending || voiceBusy || recording) return;
  currentResult = null; localMessage = null; chatNotice = ''; sessionStorage.removeItem('kiranaChat'); sessionStorage.removeItem('kiranaDraft');
  for(const note of audioNotes.values()) URL.revokeObjectURL(note.url); audioNotes.clear();
  if(typeof clearInvoiceImages === 'function') clearInvoiceImages();
  $('#message').value = ''; updateComposer(); renderConversation();
  $('#preview-badge').textContent = 'Preview';
  $('#result').innerHTML = '<div class="empty-state"><h3>Your next order starts here.</h3><p>Send a message or voice note.<br>Your list will appear here for confirmation.</p></div>';
  showError('');
}
async function confirmCurrentOrder() {
  if(pending || voiceBusy || recording || !currentResult) return;
  pending = true; chatNotice = ''; updateComposer(); renderConversation();
  try {
    const order = await post(`/api/orders/${currentResult.id}/confirm`, {revision:currentResult.revision});
    renderResult(order); await loadOrders(); await loadInventory();
  } catch(error) { chatNotice = error.message; }
  finally { pending = false; updateComposer(); renderConversation(); }
}
function download(order) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(order, null, 2)], {type:'application/json'}));
  const link = document.createElement('a'); link.href = url; link.download = `${order.id}.json`; link.click(); URL.revokeObjectURL(url);
}
function switchView(view) {
  ['customer','owner','inventory'].forEach(name => {
    $(`#${name}-view`).hidden = name !== view;
    $(`#${name}-tab`).classList.toggle('active', name === view);
    $(`#${name}-tab`).setAttribute('aria-selected', String(name === view));
  });
  $('#breadcrumb').textContent = {customer:'Customer view',owner:'Owner inbox',inventory:'Inventory'}[view];
  showError(''); if(view === 'owner') loadOrders(); if(view === 'inventory') loadInventory();
}
function renderInbox() {
  $('#nav-count').textContent = orders.length;
  $('#total-count').textContent = orders.length;
  $('#review-count').textContent = orders.filter(order => isDraft(order)).length;
  $('#completed-count').textContent = orders.filter(order => order.status === 'completed').length;
  const filter = $('#filter').value;
  const visible = orders.filter(order => filter === 'all' || (filter === 'review' ? isDraft(order) : order.status === filter));
  $('#orders').innerHTML = visible.length ? visible.map(order => `<article class="card inbox-card"><div class="inbox-title"><div><h3>${escapeHTML(order.customer_name)}${isDraft(order) ? '<span class="review-label">Waiting for customer</span>' : ''}</h3><small>${shortId(order)} · ${escapeHTML(new Date(order.created_at).toLocaleString())} · ${escapeHTML(order.language)}</small></div><label class="status-label">Status <select aria-label="Status for ${shortId(order)}" data-status="${order.id}" ${['cancelled','completed'].includes(order.status) ? 'disabled' : ''}>${['received','confirmed','packed','completed','cancelled'].map(status => `<option value="${status}" ${order.status === status ? 'selected' : ''} ${isDraft(order) && !['received','cancelled'].includes(status) ? 'disabled' : ''}>${status[0].toUpperCase()+status.slice(1)}</option>`).join('')}</select></label></div><blockquote class="original-message">${escapeHTML(order.original_message)}</blockquote>${itemTable(order)}${notes(order)}${order.customer_reply ? `<div class="notes-box"><strong>ASSISTANT REPLY</strong>${escapeHTML(order.customer_reply)}</div>` : ''}${jsonDetails(order)}<div class="order-actions"><span class="visually-small">${order.items.length} items · ${escapeHTML(order.source)}</span><div>${isDraft(order) ? `<button class="secondary" data-resume="${order.id}">Reply as customer</button>` : ''} <button class="secondary" data-download="${order.id}">Download JSON</button></div></div></article>`).join('') : '<div class="card inbox-empty"><h3>No orders here yet</h3><p>Send a shopping list from Customer view.</p></div>';
  document.querySelectorAll('#orders .inbox-card').forEach((card, index) => card.dataset.orderId = visible[index].id);
  document.querySelectorAll('[data-download]').forEach(button => button.onclick = () => download(orders.find(order => order.id === button.dataset.download)));
  document.querySelectorAll('[data-resume]').forEach(button => button.onclick = () => { switchView('customer'); renderResult(orders.find(order => order.id === button.dataset.resume)); $('#message').value = ''; $('#message').focus(); });
  document.querySelectorAll('[data-status]').forEach(select => select.onchange = async () => {
    const original = orders.find(order => order.id === select.dataset.status);
    select.disabled = true; showError('');
    try { const updated = await post(`/api/orders/${select.dataset.status}/status`, {status:select.value}); orders = orders.map(order => order.id === updated.id ? updated : order); if(currentResult?.id === updated.id) { if(updated.status === 'cancelled') newOrder(); else renderResult(updated); } renderInbox(); }
    catch(error) { showError(error.message); select.value = original.status; select.disabled = false; }
  });
}
async function loadOrders() {
  try { orders = (await api('/api/orders')).filter(order => order.submitted !== false); renderInbox(); }
  catch(error) { showError(error.message); }
}
function renderInventory() {
  const selected = $('#category-filter').value;
  const categories = [...new Set(inventory.map(item => item.category || 'Uncategorized'))].sort();
  $('#category-filter').innerHTML = '<option value="">All categories</option>' + categories.map(category => `<option value="${escapeHTML(category)}">${escapeHTML(category)}</option>`).join('');
  $('#category-filter').value = categories.includes(selected) ? selected : '';
  $('#category-options').innerHTML = categories.map(category => `<option value="${escapeHTML(category)}"></option>`).join('');
  const search = $('#inventory-search').value.trim().toLocaleLowerCase();
  const visible = inventory.filter(item => (!selected || item.category === selected) && [item.name, item.brand, item.variant, item.category, ...item.aliases].join(' ').toLocaleLowerCase().includes(search));
  $('#inventory-summary').textContent = `${visible.length} of ${inventory.length} items · ${categories.length} categories · ${inventory.filter(item => item.available === 0).length} out of stock`;
  $('#inventory-list').innerHTML = categories.filter(category => visible.some(item => item.category === category)).map(category => `<section class="inventory-category"><h2>${escapeHTML(category)} <span class="subtle-tag">${visible.filter(item => item.category === category).length} items</span></h2>${visible.filter(item => item.category === category).map(item => `<article class="card inventory-item"><div><h3>${escapeHTML(item.name)}</h3><p>${escapeHTML([item.brand, item.variant].filter(Boolean).join(' · ') || 'Unbranded / regular')}</p><small>Aliases: ${item.aliases.map(escapeHTML).join(', ') || 'Exact product name'}</small><details class="item-metadata"><summary>Edit category, brand & type</summary><form data-metadata="${escapeHTML(item.sku)}"><label>Category<input name="category" list="category-options" maxlength="80" value="${escapeHTML(item.category)}" required></label><label>Brand<input name="brand" maxlength="100" value="${escapeHTML(item.brand)}"></label><label>Type / variant / pack size<input name="variant" maxlength="100" value="${escapeHTML(item.variant)}"></label><label>Price (₹ per ${escapeHTML(item.unit)})<input name="price" type="number" min="0" max="1000000" step="0.01" value="${item.price ?? ''}" placeholder="Set price"></label><small>${item.price_source === 'demo' ? 'Sample demo price' : 'Store price'}</small><button type="submit" class="secondary">Save details</button></form></details></div><div class="stock-panel"><span class="stock-badge ${item.available === 0 ? 'out' : ''}">${item.available} ${escapeHTML(item.unit)} available</span><small>${item.committed} ${escapeHTML(item.unit)} reserved / fulfilled</small><form data-stock="${escapeHTML(item.sku)}"><label for="stock-${escapeHTML(item.sku)}">Set available (${escapeHTML(item.unit)})</label><div><input id="stock-${escapeHTML(item.sku)}" type="number" value="${item.available}" min="0" max="1000000" step="${['packet','piece','bottle','bunch'].includes(item.unit) ? '1' : 'any'}" required><button class="secondary" type="submit">Save</button></div></form></div></article>`).join('')}</section>`).join('') || '<div class="card inbox-empty">No items match. Add an item below or change your filters.</div>';
  document.querySelectorAll('[data-stock], [data-metadata]').forEach(form => form.onsubmit = async event => {
    event.preventDefault(); const button = form.querySelector('button'); button.disabled = true; showError('');
    try {
      const metadata = Boolean(form.dataset.metadata);
      const payload = metadata ? {sku:form.dataset.metadata, ...Object.fromEntries(new FormData(form))} : {sku:form.dataset.stock, available:Number(form.querySelector('input').value)};
      if(metadata) payload.price = payload.price === '' ? null : Number(payload.price);
      inventory = await post(metadata ? '/api/inventory/metadata' : '/api/inventory', payload);
      renderInventory(); $('#inventory-notice').textContent = 'Inventory saved.';
    } catch(error) { showError(error.message); button.disabled = false; }
  });
}
$('#inventory-search').oninput = renderInventory;
$('#category-filter').onchange = renderInventory;
$('#add-examples').onclick = async () => {
  const button = $('#add-examples'); button.disabled = true; showError('');
  try { inventory = await post('/api/inventory/examples', {}); renderInventory(); $('#inventory-notice').textContent = 'Demo products added across vegetables, fruits, dairy, chocolates, snacks, drinks and protein. Existing quantities were preserved.'; }
  catch(error) { showError(error.message); } finally { button.disabled = false; }
};
async function loadInventory() { try { inventory = await api('/api/inventory'); renderInventory(); } catch(error) { showError(error.message); } }
$('#product-form').onsubmit = async event => {
  event.preventDefault(); const button = event.target.querySelector('button'); button.disabled = true; showError('');
  try { inventory = await post('/api/inventory/products',{name:$('#product-name').value.trim(), category:$('#product-category').value.trim(), brand:$('#product-brand').value.trim(), variant:$('#product-variant').value.trim(), price:Number($('#product-price').value), unit:$('#product-unit').value, available:Number($('#product-stock').value), aliases:$('#product-aliases').value.split(',').map(x=>x.trim()).filter(Boolean)}); $('#category-filter').value = ''; $('#inventory-search').value = ''; renderInventory(); event.target.reset(); $('#inventory-notice').textContent = 'Item added to inventory.'; }
  catch(error) { showError(error.message); } finally { button.disabled = false; }
};
['customer','owner','inventory'].forEach(view => $(`#${view}-tab`).onclick = () => switchView(view));
$('#refresh').onclick = () => { showError(''); loadOrders(); };
$('#refresh-inventory').onclick = () => { showError(''); loadInventory(); };
$('#filter').onchange = renderInbox;
$('#new-order').onclick = newOrder;
$('#message').addEventListener('keydown', event => { if(event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); if (!pending && !voiceBusy && !recording) $('#order-form').requestSubmit(); } });
async function sendMessage(message, source='text', audio=null) {
  if(pending || recording) return;
  if(currentResult && !isDraft(currentResult)) newOrder();
  const index = currentResult?.conversation?.length || 0;
  if(audio) audioNotes.set(index, audio);
  pending = true; chatNotice = ''; localMessage = {content:message,source};
  updateComposer(); renderConversation(); $('#preview').setAttribute('aria-busy','true');
  try {
    const path = currentResult ? `/api/orders/${currentResult.id}/messages` : '/api/chats';
    const order = await post(path, {message, source});
    localMessage = null; $('#message').value = ''; renderResult(order); return true;
  } catch(error) {
    localMessage = null; chatNotice = error.message + ' Please send your message again.';
    if(audio) { URL.revokeObjectURL(audio.url); audioNotes.delete(index); }
    return false;
  } finally { pending = false; $('#preview').setAttribute('aria-busy','false'); updateComposer(); renderConversation(); }
}
$('#order-form').onsubmit = async event => {
  event.preventDefault(); if(pending || voiceBusy || recording) return;
  const message = $('#message').value.trim(); if(!message) return;
  await sendMessage(message);
};
async function transcribeAudio(blob, duration='Voice note') {
  if(voiceBusy || pending) return;
  if(blob.size > 12*1024*1024 || !blob.size) { chatNotice = 'Use a non-empty voice note under 12 MB.'; renderConversation(); return; }
  if(currentResult && !isDraft(currentResult)) newOrder();
  voiceBusy = true; chatNotice = ''; localMessage = {source:'voice'};
  const index = currentResult?.conversation?.length || 0;
  const note = {url:URL.createObjectURL(blob), duration}; audioNotes.set(index,note);
  updateComposer(); renderConversation(); $('#voice-status').textContent = 'Processing voice note…';
  try {
    const extension = blob.name ? blob.name.split('.').pop().toLowerCase() : '';
    const result = await api(`/api/transcribe?language=${encodeURIComponent($('#voice-language').value)}&format=${encodeURIComponent(extension)}`, {method:'POST',headers:{'Content-Type':blob.type || 'application/octet-stream'},body:blob});
    if(result.text.length > 5000) throw new Error('Voice note is too long. Send a shorter note.');
    localMessage = null;
    const sent = await sendMessage(result.text, 'voice', note);
    $('#voice-status').textContent = sent ? 'Voice note sent. Review your order on the right.' : 'Voice note could not be processed. Please try again.';
  } catch(error) {
    localMessage = null; chatNotice = error.message + ' Please record or upload again.';
    URL.revokeObjectURL(note.url); audioNotes.delete(index);
    $('#voice-status').textContent = 'Could not process voice note.';
  } finally { voiceBusy = false; $('#audio-file').value = ''; updateComposer(); renderConversation(); }
}
$('#audio-file').onchange = event => { const file = event.target.files[0]; if(file && !pending && !voiceBusy && !recording) transcribeAudio(file); };
function stopRecording(cancel=false) { if(recording && recording.state !== 'inactive') { recording.discard = cancel; recording.stop(); } }
$('#cancel-recording').onclick = () => stopRecording(true);
$('#record-voice').onclick = async () => {
  if(recording) { stopRecording(); return; }
  if(pending || voiceBusy || micStarting) return;
  if(!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) { chatNotice='Recording is unavailable. Upload a voice note instead.'; renderConversation(); return; }
  micStarting = true; updateComposer();
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({audio:true});
    const recorder = new MediaRecorder(stream), chunks=[], started=Date.now();
    recording=recorder;
    recorder.ondataavailable = event => { if(event.data.size) chunks.push(event.data); };
    const elapsed = () => {const seconds=Math.floor((Date.now()-started)/1000); return `${Math.floor(seconds/60)}:${String(seconds%60).padStart(2,'0')}`;};
    const timer = setTimeout(()=>stopRecording(),90000);
    recordTimer = setInterval(()=> {$('#recording-time').textContent=elapsed();},250);
    const cleanup = () => { clearTimeout(timer); clearInterval(recordTimer); stream.getTracks().forEach(track=>track.stop()); recording=null; $('#recording-indicator').hidden=true; updateComposer(); };
    recorder.onstop = () => { const duration=elapsed(); cleanup(); if(!recorder.discard) transcribeAudio(new Blob(chunks,{type:recorder.mimeType}),duration); else $('#voice-status').textContent='Recording cancelled.'; };
    recorder.onerror = () => {recorder.discard=true; cleanup(); chatNotice='Recording failed. Try uploading a voice note.'; renderConversation();};
    recorder.start(); $('#recording-time').textContent='0:00'; $('#recording-indicator').hidden=false;
    $('#voice-status').textContent='Recording your voice… Tap Send voice when you’re done. Stops at 90 seconds.';
  } catch(error) { if(stream) stream.getTracks().forEach(track=>track.stop()); recording=null; chatNotice='Microphone access is unavailable. Allow microphone access or upload a voice note.'; renderConversation(); }
  finally {micStarting=false; updateComposer();}
};
window.addEventListener('pagehide',()=> { if(recording) {recording.discard=true; recording.stream.getTracks().forEach(track=>track.stop());} for(const note of audioNotes.values()) URL.revokeObjectURL(note.url); });
async function init() {
  try { const config = await api('/api/config'); $('#setup').hidden = config.configured; $('#model-label').textContent = `${config.model.split('/')[1]} · OpenRouter`; if(!config.voice_configured) $('#voice-status').textContent = 'Add your OpenRouter API key to enable voice and text orders.'; }
  catch(error) { showError(error.message); }
  await loadOrders();
  const chatId = sessionStorage.getItem('kiranaChat');
  if(chatId) { try { renderResult(await api(`/api/orders/${chatId}`)); } catch(error) { sessionStorage.removeItem('kiranaChat'); } }
  if(!currentResult) renderConversation(); updateComposer();
}
init();
