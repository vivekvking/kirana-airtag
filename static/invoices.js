// Invoice images share the customer chat, draft preview and confirmation flow.
const invoiceImages = new Map();
function clearInvoiceImages() {
  for(const url of invoiceImages.values()) URL.revokeObjectURL(url);
  invoiceImages.clear();
}
function imageMessageHTML(index) {
  const url = invoiceImages.get(index);
  return `${url ? `<img class="invoice-image-thumb" src="${escapeHTML(url)}" alt="Uploaded invoice image">` : ''}<p>Invoice image${url ? '' : ' · image available only in the original session'}</p>`;
}
function imageItemsHTML(order) {
  const raw = order.invoice_extraction?.items || [];
  return order.items.map((item,index) => {
    const selected = item.selected_by_customer;
    const suggestions = !order.submitted && item.suggestions?.length ? `<div class="invoice-suggestions"><strong>Closest inventory matches</strong><p>Choose a product to use for this line. Check its brand, pack size and unit.</p>${item.suggestions.map(product => `<button type="button" class="secondary invoice-choice" data-invoice-line="${index+1}" data-invoice-sku="${escapeHTML(product.sku)}"><strong>${escapeHTML(product.name)}</strong><span>${escapeHTML([product.brand,product.variant].filter(Boolean).join(' · '))}</span><span>${escapeHTML(product.available)} ${escapeHTML(product.unit)} available${product.price == null ? ' · price needed' : ` · ${money(Math.round(product.price*100))} / ${escapeHTML(product.unit)}`}</span></button>`).join('')}</div>` : '';
    return `<div class="invoice-item">${itemTable({items:[item]})}${selected ? `<p class="invoice-original">Selected for “${escapeHTML(raw[index]?.name || item.original_text)}”${!order.submitted ? ` · <button type="button" class="text-button" data-invoice-line="${index+1}" data-invoice-clear>Undo choice</button>` : ''}</p>` : ''}${suggestions}</div>`;
  }).join('') + (order.warnings.length ? `<div class="notes-box warning"><strong>PLEASE REVIEW</strong>${order.warnings.map(escapeHTML).join('<br>')}</div>` : '') + (order.quote_excluded_lines?.length ? `<p class="invoice-partial-note">Lines ${order.quote_excluded_lines.join(', ')} need a match, quantity, unit or price before the full order total can be calculated.</p>` : '');
}
function bindInvoiceChoices(order) {
  document.querySelectorAll('[data-invoice-line]').forEach(button => {
    button.disabled = pending || voiceBusy || Boolean(recording);
    button.onclick = async () => {
      if(pending || voiceBusy || recording || currentResult?.id !== order.id) return;
      pending = true; chatNotice = ''; updateComposer();
      document.querySelectorAll('[data-invoice-line]').forEach(choice => choice.disabled = true);
      try {
        const updated = await post(`/api/orders/${order.id}/invoice-selection`, {
          line:Number(button.dataset.invoiceLine), sku:button.hasAttribute('data-invoice-clear') ? null : button.dataset.invoiceSku,
          revision:order.revision
        });
        renderResult(updated);
      } catch(error) { chatNotice = error.message; }
      finally { pending = false; updateComposer(); renderConversation(); if(currentResult) bindInvoiceChoices(currentResult); }
    };
  });
}
$('#invoice-file').onchange = async event => {
  const image = event.target.files[0];
  if(!image) return;
  if(pending || voiceBusy || recording || micStarting) { event.target.value=''; return; }
  if(!image.size || image.size > 10*1024*1024 || !/\.(jpe?g|png|webp)$/i.test(image.name)) {
    chatNotice = 'Choose a JPEG, PNG or WebP image up to 10 MB.'; event.target.value=''; renderConversation(); return;
  }
  if(currentResult && currentResult.submitted !== false) newOrder();
  const index = currentResult?.conversation?.length || 0;
  const url = URL.createObjectURL(image); invoiceImages.set(index,url);
  const orderId = currentResult?.submitted === false ? currentResult.id : null;
  pending = true; chatNotice = ''; localMessage = {source:'invoice_image'};
  updateComposer(); renderConversation(); $('#preview').setAttribute('aria-busy','true');
  $('#voice-status').textContent = 'Reading your invoice image… This can take up to 3 minutes.';
  const controller = new AbortController(), timer = setTimeout(() => controller.abort(),210000);
  try {
    const order = await api('/api/chat-images' + (orderId ? `?order_id=${encodeURIComponent(orderId)}` : ''), {
      method:'POST',headers:{'Content-Type':image.type || 'application/octet-stream'},body:image,signal:controller.signal
    });
    localMessage = null; renderResult(order);
    $('#voice-status').textContent = 'Image read. Review the items and total before confirming.';
  } catch(error) {
    localMessage = null; invoiceImages.delete(index); URL.revokeObjectURL(url);
    chatNotice = error.name === 'AbortError' ? 'Image processing timed out. Reload this chat before retrying; the server may have finished.' : error.message;
    $('#voice-status').textContent = 'Could not finish reading the image. Try again or send a message.';
  } finally {
    clearTimeout(timer); pending=false; event.target.value=''; $('#preview').setAttribute('aria-busy','false');
    updateComposer(); renderConversation(); if(currentResult) bindInvoiceChoices(currentResult);
  }
};
window.addEventListener('pagehide',clearInvoiceImages);
