const $ = selector => document.querySelector(selector);
const samples = {
  english: 'Please send 1 L milk, 2 packets Maggi and 1 Campa. Deliver after 6 pm, please.',
  hindi: 'भैया १ लीटर दूध, २ पैकेट मैगी और १ कैंपा भेज दीजिए। शाम ६ बजे तक चाहिए।',
  hinglish: 'Bhaiya 1 litre doodh, 2 packet Maggi aur 1 Campa bhej dena.',
  mixed: '1 litre toned milk, 2 packets of 2 Maggi, aur dhaniya 1 bunch.'
};
let orders = [], inventory = [], pending = false, currentResult = null;
let inputSource = 'text', recording = null, voiceBusy = false;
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
function isDraft(order) { return order && order.availability_status === 'needs_clarification' && order.status !== 'cancelled'; }
function updateComposer() {
  const draft = isDraft(currentResult);
  $('#draft-banner').hidden = !draft;
  $('#submit').textContent = draft ? 'Send answer' : 'Create order';
  $('#customer-name').disabled = Boolean(draft);
  $('#message').placeholder = draft ? 'Reply here: e.g. Just 2 single packets of Maggi, and remove the dhaniya.' : 'Bhaiya 1 litre doodh, 2 packet Maggi aur 1 Campa bhej dena.';
}
function itemTable(order) {
  return `<table class="item-list"><thead><tr><th>Item</th><th>Quantity</th></tr></thead><tbody>${order.items.map(item => `<tr><td>${escapeHTML(item.name)}${item.brand ? `<small>${escapeHTML(item.brand)}</small>` : ''}<small>${escapeHTML(item.original_text)}</small>${item.notes ? `<small>${escapeHTML(item.notes)}</small>` : ''}${item.availability ? `<small class="availability ${item.availability}">${escapeHTML(item.availability.replaceAll('_',' '))}</small>` : ''}</td><td>${item.quantity === null ? 'Confirm' : escapeHTML(item.quantity)} ${item.unit ? escapeHTML(item.unit) : '<small>Unit needed</small>'}</td></tr>`).join('')}</tbody></table>`;
}
function notes(order) {
  return `${order.delivery_notes ? `<div class="notes-box"><strong>DELIVERY & CUSTOMER NOTES</strong>${escapeHTML(order.delivery_notes)}</div>` : ''}${order.warnings.length ? `<div class="notes-box warning"><strong>NEEDS YOUR ANSWER</strong>${order.warnings.map(escapeHTML).join('<br>')}</div>` : ''}`;
}
function jsonDetails(order) { return `<details class="json-details"><summary>View structured JSON</summary><pre>${escapeHTML(JSON.stringify(order, null, 2))}</pre></details>`; }
function renderConversation(order) {
  const messages = order.conversation || [];
  $('#conversation').hidden = !messages.length;
  $('#conversation').innerHTML = `<h3>Your conversation</h3>${messages.map(message => `<div class="chat-bubble ${message.role}"><strong>${message.role === 'user' ? 'You' : 'Kirana assistant'}</strong><p>${escapeHTML(message.content)}</p></div>`).join('')}`;
}
function renderResult(order) {
  currentResult = order;
  const draft = isDraft(order);
  $('#preview-badge').textContent = draft ? 'Waiting for you' : 'Saved';
  $('#result').innerHTML = `<div class="order-result"><div class="${draft ? 'notes-box warning' : 'success-line'}">${draft ? 'Draft saved · please answer the question in chat. Stock is not reserved.' : '✓ Order saved · stock reserved'}</div><div class="order-meta"><strong>${escapeHTML(order.customer_name)}</strong><span>${shortId(order)} · ${escapeHTML(order.language)}</span></div>${itemTable(order)}${notes(order)}<div class="order-actions"><button class="secondary" id="download-order">Download JSON</button><button class="secondary" id="view-inbox">View in owner inbox</button></div>${jsonDetails(order)}<p class="visually-small">Prices are added by the store. This is an order, not a priced bill.</p></div>`;
  $('#download-order').onclick = () => download(order);
  $('#view-inbox').onclick = () => switchView('owner');
  renderConversation(order); updateComposer();
  if (draft) sessionStorage.setItem('kiranaDraft', order.id); else sessionStorage.removeItem('kiranaDraft');
}
function newOrder() {
  currentResult = null; sessionStorage.removeItem('kiranaDraft');
  $('#conversation').hidden = true; $('#conversation').innerHTML = '';
  $('#message').value = ''; inputSource = 'text'; updateCount(); updateComposer();
  $('#preview-badge').textContent = 'Preview';
  $('#result').innerHTML = '<div class="empty-state"><h3>Ready for your next shopping list.</h3><p>Type a message or record a voice note.<br>We’ll check the store’s inventory.</p></div>';
  showError('');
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
  document.querySelectorAll('[data-download]').forEach(button => button.onclick = () => download(orders.find(order => order.id === button.dataset.download)));
  document.querySelectorAll('[data-resume]').forEach(button => button.onclick = () => { switchView('customer'); renderResult(orders.find(order => order.id === button.dataset.resume)); $('#message').value = ''; updateCount(); $('#message').focus(); });
  document.querySelectorAll('[data-status]').forEach(select => select.onchange = async () => {
    const original = orders.find(order => order.id === select.dataset.status);
    select.disabled = true; showError('');
    try { const updated = await post(`/api/orders/${select.dataset.status}/status`, {status:select.value}); orders = orders.map(order => order.id === updated.id ? updated : order); if(currentResult?.id === updated.id) { if(updated.status === 'cancelled') newOrder(); else renderResult(updated); } renderInbox(); }
    catch(error) { showError(error.message); select.value = original.status; select.disabled = false; }
  });
}
async function loadOrders() {
  try { orders = await api('/api/orders'); renderInbox(); }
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
  $('#inventory-list').innerHTML = categories.filter(category => visible.some(item => item.category === category)).map(category => `<section class="inventory-category"><h2>${escapeHTML(category)} <span class="subtle-tag">${visible.filter(item => item.category === category).length} items</span></h2>${visible.filter(item => item.category === category).map(item => `<article class="card inventory-item"><div><h3>${escapeHTML(item.name)}</h3><p>${escapeHTML([item.brand, item.variant].filter(Boolean).join(' · ') || 'Unbranded / regular')}</p><small>Aliases: ${item.aliases.map(escapeHTML).join(', ') || 'Exact product name'}</small><details class="item-metadata"><summary>Edit category, brand & type</summary><form data-metadata="${escapeHTML(item.sku)}"><label>Category<input name="category" list="category-options" maxlength="80" value="${escapeHTML(item.category)}" required></label><label>Brand<input name="brand" maxlength="100" value="${escapeHTML(item.brand)}"></label><label>Type / variant / pack size<input name="variant" maxlength="100" value="${escapeHTML(item.variant)}"></label><button type="submit" class="secondary">Save details</button></form></details></div><div class="stock-panel"><span class="stock-badge ${item.available === 0 ? 'out' : ''}">${item.available} ${escapeHTML(item.unit)} available</span><small>${item.committed} ${escapeHTML(item.unit)} reserved / fulfilled</small><form data-stock="${escapeHTML(item.sku)}"><label for="stock-${escapeHTML(item.sku)}">Set available (${escapeHTML(item.unit)})</label><div><input id="stock-${escapeHTML(item.sku)}" type="number" value="${item.available}" min="0" max="1000000" step="${['packet','piece','bottle','bunch'].includes(item.unit) ? '1' : 'any'}" required><button class="secondary" type="submit">Save</button></div></form></div></article>`).join('')}</section>`).join('') || '<div class="card inbox-empty">No items match. Add an item below or change your filters.</div>';
  document.querySelectorAll('[data-stock], [data-metadata]').forEach(form => form.onsubmit = async event => {
    event.preventDefault(); const button = form.querySelector('button'); button.disabled = true; showError('');
    try {
      const metadata = Boolean(form.dataset.metadata);
      const payload = metadata ? {sku:form.dataset.metadata, ...Object.fromEntries(new FormData(form))} : {sku:form.dataset.stock, available:Number(form.querySelector('input').value)};
      inventory = await post(metadata ? '/api/inventory/metadata' : '/api/inventory', payload);
      renderInventory(); $('#inventory-notice').textContent = 'Inventory saved.';
    } catch(error) { showError(error.message); button.disabled = false; }
  });
}
$('#inventory-search').oninput = renderInventory;
$('#category-filter').onchange = renderInventory;
$('#add-examples').onclick = async () => {
  const button = $('#add-examples'); button.disabled = true; showError('');
  try { inventory = await post('/api/inventory/examples', {}); renderInventory(); $('#inventory-notice').textContent = 'Demo examples added: Mother Dairy low-fat and high-fat milk, whole wheat bread and Amul butter. Existing quantities were preserved.'; }
  catch(error) { showError(error.message); } finally { button.disabled = false; }
};
async function loadInventory() { try { inventory = await api('/api/inventory'); renderInventory(); } catch(error) { showError(error.message); } }
$('#product-form').onsubmit = async event => {
  event.preventDefault(); const button = event.target.querySelector('button'); button.disabled = true; showError('');
  try { inventory = await post('/api/inventory/products',{name:$('#product-name').value.trim(), category:$('#product-category').value.trim(), brand:$('#product-brand').value.trim(), variant:$('#product-variant').value.trim(), unit:$('#product-unit').value, available:Number($('#product-stock').value), aliases:$('#product-aliases').value.split(',').map(x=>x.trim()).filter(Boolean)}); $('#category-filter').value = ''; $('#inventory-search').value = ''; renderInventory(); event.target.reset(); $('#inventory-notice').textContent = 'Item added to inventory.'; }
  catch(error) { showError(error.message); } finally { button.disabled = false; }
};
function updateCount() { $('#char-count').textContent = `${$('#message').value.length.toLocaleString()} / 5,000`; }
$('#message').oninput = updateCount;
['customer','owner','inventory'].forEach(view => $(`#${view}-tab`).onclick = () => switchView(view));
$('#refresh').onclick = () => { showError(''); loadOrders(); };
$('#refresh-inventory').onclick = () => { showError(''); loadInventory(); };
$('#filter').onchange = renderInbox;
$('#new-order').onclick = newOrder;
document.querySelectorAll('[data-sample]').forEach(button => button.onclick = () => { if(pending || voiceBusy || recording) return; newOrder(); $('#message').value = samples[button.dataset.sample]; updateCount(); $('#message').focus(); });
$('#message').addEventListener('keydown', event => { if(event.key === 'Enter' && !event.shiftKey && !event.isComposing) { event.preventDefault(); if (!pending && !voiceBusy && !recording) $('#order-form').requestSubmit(); } });
$('#order-form').onsubmit = async event => {
  event.preventDefault(); if(pending || voiceBusy || recording) return;
  const message = $('#message').value.trim(); if(!message) return showError('Enter a shopping list or your answer first.');
  pending = true; showError('');
  const previous = $('#result').innerHTML;
  $('#submit').disabled = true; $('#submit').textContent = 'Checking your order…';
  $('#preview').setAttribute('aria-busy','true'); $('#preview-badge').textContent = 'Processing';
  $('#result').innerHTML = '<div class="processing"><div class="spinner"></div>Matching your list and checking inventory…<p class="visually-small">Extraction and a reply can take up to two minutes.</p></div>';
  try {
    const path = isDraft(currentResult) ? `/api/orders/${currentResult.id}/messages` : '/api/orders';
    const order = await post(path, {message, customer_name:$('#customer-name').value.trim(),source:inputSource});
    renderResult(order); $('#message').value = ''; inputSource = 'text'; updateCount(); await loadOrders(); await loadInventory();
  } catch(error) {
    $('#result').innerHTML = previous; $('#preview-badge').textContent = 'Try again'; showError(error.message);
    if(currentResult) renderResult(currentResult);
  } finally { pending = false; $('#submit').disabled = false; updateComposer(); }
};
async function transcribeAudio(blob) {
  if(voiceBusy || pending) return;
  voiceBusy = true; $('#submit').disabled = true; $('#record-voice').disabled = true; $('#message').disabled = true;
  showError(''); $('#voice-status').textContent = 'Transcribing with Whisper via OpenRouter… This can take up to a minute.';
  try {
    const extension = blob.name ? blob.name.split('.').pop().toLowerCase() : '';
    const result = await api(`/api/transcribe?language=${encodeURIComponent($('#voice-language').value)}&format=${encodeURIComponent(extension)}`, {method:'POST',headers:{'Content-Type':blob.type || 'application/octet-stream'},body:blob});
    const existing = $('#message').value.trim(); const combined = existing ? `${existing}\n${result.text}` : result.text;
    if(combined.length > 5000) throw new Error('Combined text exceeds 5,000 characters. Shorten your existing message and record again.');
    $('#message').value = combined; inputSource = 'voice'; updateCount();
    $('#voice-status').textContent = 'Transcript ready. Check product names and quantities, then send it.';
  } catch(error) { showError(error.message); $('#voice-status').textContent = 'Transcription failed. You can retry or type your message.'; }
  finally { voiceBusy = false; $('#submit').disabled = false; $('#record-voice').disabled = false; $('#message').disabled = false; $('#audio-file').value = ''; }
}
$('#audio-file').onchange = event => {
  if(pending || voiceBusy || recording) { event.target.value=''; return; }
  const file = event.target.files[0];
  if(file) { if(file.size > 12*1024*1024) return showError('Use an audio clip under 12 MB and 90 seconds.'); transcribeAudio(file); }
};
$('#record-voice').onclick = async () => {
  if(recording) { recording.stop(); return; }
  if(pending || voiceBusy) return;
  if(!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) return showError('Recording is not supported here. Upload an audio file instead.');
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({audio:true});
    const recorder = new MediaRecorder(stream); const chunks=[];
    recording = recorder;
    const timer = setTimeout(()=> {if(recorder.state === 'recording') recorder.stop();}, 90000);
    recorder.ondataavailable = event => { if(event.data.size) chunks.push(event.data); };
    recorder.onstop = () => {
      clearTimeout(timer); stream.getTracks().forEach(track => track.stop()); recording=null;
      $('#record-voice').textContent='● Record voice'; $('#submit').disabled=false;
      transcribeAudio(new Blob(chunks,{type:recorder.mimeType}));
    };
    recorder.onerror = () => { clearTimeout(timer); stream.getTracks().forEach(track=>track.stop()); recording=null; $('#record-voice').textContent='● Record voice'; $('#submit').disabled=false; showError('Recording failed. Try uploading an audio file.'); };
    recorder.start(); $('#record-voice').textContent='■ Stop recording'; $('#submit').disabled=true;
    $('#voice-status').textContent='Recording… Speak naturally in Hindi, English or Hinglish. Stops at 90 seconds.';
  } catch(error) { if(stream) stream.getTracks().forEach(track=>track.stop()); recording=null; $('#submit').disabled=false; showError('Microphone access is unavailable. Allow microphone access or upload audio.'); }
};
window.addEventListener('pagehide',()=> { if(recording) recording.stream.getTracks().forEach(track=>track.stop()); });
async function init() {
  try { const config = await api('/api/config'); $('#setup').hidden = config.configured; $('#model-label').textContent = `${config.model.split('/')[1]} · OpenRouter`; if(!config.voice_configured) $('#voice-status').textContent = 'Add your OpenRouter API key to enable voice and text orders.'; }
  catch(error) { showError(error.message); }
  await loadOrders();
  const draftId = sessionStorage.getItem('kiranaDraft');
  const draft = orders.find(order=>order.id===draftId && isDraft(order)); if(draft) renderResult(draft);
}
init();
