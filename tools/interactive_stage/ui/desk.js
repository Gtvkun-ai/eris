import * as pdfjsLib from '/vendor/pdf.min.mjs';

pdfjsLib.GlobalWorkerOptions.workerSrc = '/vendor/pdf.worker.min.mjs';

const els = {
  tabs: document.querySelectorAll('#deskTabs .pill'),
  notebookBadge: document.getElementById('notebookBadge'),
  tabPdf: document.getElementById('tabPdf'),
  tabConcept: document.getElementById('tabConcept'),
  tabNotebook: document.getElementById('tabNotebook'),
  tabLab: document.getElementById('tabLab'),
  // PDF controls
  pdfPrevBtn: document.getElementById('pdfPrevBtn'),
  pdfNextBtn: document.getElementById('pdfNextBtn'),
  pdfPageInput: document.getElementById('pdfPageInput'),
  pdfTotalPages: document.getElementById('pdfTotalPages'),
  pdfChapterSelect: document.getElementById('pdfChapterSelect'),
  pdfZoomOut: document.getElementById('pdfZoomOut'),
  pdfZoomIn: document.getElementById('pdfZoomIn'),
  pdfZoomLabel: document.getElementById('pdfZoomLabel'),
  erisPointerBanner: document.getElementById('erisPointerBanner'),
  erisPointerText: document.getElementById('erisPointerText'),
  pdfScroll: document.getElementById('pdfScroll'),
  pdfEmpty: document.getElementById('pdfEmpty'),
  quickPdfPath: document.getElementById('quickPdfPath'),
  quickPdfBtn: document.getElementById('quickPdfBtn'),
  pdfPageStage: document.getElementById('pdfPageStage'),
  pdfCanvas: document.getElementById('pdfCanvas'),
  pdfHighlightLayer: document.getElementById('pdfHighlightLayer'),
  pdfTextLayer: document.getElementById('pdfTextLayer'),
  selectionPopover: document.getElementById('selectionPopover'),
  selAskBtn: document.getElementById('selAskBtn'),
  selSaveBtn: document.getElementById('selSaveBtn'),
  // Concept tab
  conceptEmpty: document.getElementById('conceptEmpty'),
  coreJumpGrid: document.getElementById('coreJumpGrid'),
  conceptBody: document.getElementById('conceptBody'),
  conceptKicker: document.getElementById('conceptKicker'),
  conceptTitle: document.getElementById('conceptTitle'),
  conceptMarkdown: document.getElementById('conceptMarkdown'),
  conceptTrap: document.getElementById('conceptTrap'),
  conceptQuestion: document.getElementById('conceptQuestion'),
  conceptSaveBtn: document.getElementById('conceptSaveBtn'),
  conceptBackPdfBtn: document.getElementById('conceptBackPdfBtn'),
  // Notebook tab
  nbPathLabel: document.getElementById('nbPathLabel'),
  nbArticle: document.getElementById('nbArticle'),
  nbPrintBtn: document.getElementById('nbPrintBtn'),
  nbDownloadBtn: document.getElementById('nbDownloadBtn'),
  // Bottom Focus Ask Bar
  focusAskForm: document.getElementById('focusAskForm'),
  focusAskInput: document.getElementById('focusAskInput'),
  askCtxPill: document.getElementById('askCtxPill'),
  // Ingest modal
  openIngestBtn: document.getElementById('openIngestBtn'),
  ingestOverlay: document.getElementById('ingestOverlay'),
  closeIngestBtn: document.getElementById('closeIngestBtn'),
  ingestForm: document.getElementById('ingestForm'),
  ingestTopic: document.getElementById('ingestTopic'),
  ingestSources: document.getElementById('ingestSources'),
  ingestFilePicker: document.getElementById('ingestFilePicker'),
  ingestFileStatus: document.getElementById('ingestFileStatus'),
  ingestGoal: document.getElementById('ingestGoal'),
  ingestHint: document.getElementById('ingestHint'),
  ingestSubmitBtn: document.getElementById('ingestSubmitBtn'),
  deskToast: document.getElementById('deskToast'),
};

let activeTab = 'pdf';
let pdfDoc = null;
let loadedPdfPath = '';
let currentPage = 1;
let currentScale = 1.25;
let renderTask = null;
let renderSeq = 0;
let lastHighlightSig = '';
let renderId = null;
let lastDeskRevision = -1;
let pendingHighlightQuote = '';
let pendingHighlightLabel = '';
let currentSelectedText = '';
let currentConcept = null;
let viewingTimer = null;
let uploadedFiles = [];
let toastTimer = null;

function showToast(msg) {
  els.deskToast.textContent = msg;
  els.deskToast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { els.deskToast.hidden = true; }, 2400);
}

function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function renderInlineMd(text) {
  return String(text ?? '').split(/(`[^`\n]+`)/g).map(part => {
    if (part.startsWith('`') && part.endsWith('`')) return `<code>${escapeHtml(part.slice(1, -1))}</code>`;
    let s = escapeHtml(part);
    s = s.replace(/\[(TRAP|RULE|GAP_FIX|SUMMARY)\]/g, (_, t) => `<span class="nb-badge ${t.toLowerCase()}">${t}</span>`);
    s = s.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/(?<!\*)\*([^*\n]+)\*(?!\*)/g, '<em>$1</em>');
    s = s.replace(/(?<!_)_([^_\n]+)_(?!_)/g, '<em>$1</em>');
    return s;
  }).join('');
}

function renderMarkdown(md) {
  const lines = String(md || '').replace(/\r\n/g, '\n').split('\n');
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const ln = lines[i].trim();
    if (!ln) { i++; continue; }
    const h = /^(#{1,3})\s+(.+)$/.exec(ln);
    if (h) { out.push(`<h${h[1].length}>${renderInlineMd(h[2])}</h${h[1].length}>`); i++; continue; }
    if (ln.startsWith('>')) {
      const q = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) q.push(lines[i++].trim().replace(/^>\s?/, ''));
      out.push(`<blockquote>${renderInlineMd(q.join(' '))}</blockquote>`);
      continue;
    }
    if (ln.includes('|') && i + 1 < lines.length && /^\s*\|?[\s:\-|]+\|/.test(lines[i + 1])) {
      const splitRow = r => r.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map(x => x.trim());
      const headers = splitRow(ln);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].includes('|')) rows.push(splitRow(lines[i++]));
      const thead = '<thead><tr>' + headers.map(c => `<th>${renderInlineMd(c)}</th>`).join('') + '</tr></thead>';
      const tbody = '<tbody>' + rows.map(r => '<tr>' + headers.map((_, idx) => `<td>${renderInlineMd(r[idx] || '')}</td>`).join('') + '</tr>').join('') + '</tbody>';
      out.push(`<div class="nb-table-wrap"><table>${thead}${tbody}</table></div>`);
      continue;
    }
    if (/^[-*•]\s+/.test(ln)) {
      const items = [];
      while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) items.push(lines[i++].trim().replace(/^[-*•]\s+/, ''));
      out.push('<ul>' + items.map(it => `<li>${renderInlineMd(it)}</li>`).join('') + '</ul>');
      continue;
    }
    out.push(`<p>${renderInlineMd(ln)}</p>`);
    i++;
  }
  return out.join('\n');
}

function sendSilentViewing(extra = {}) {
  clearTimeout(viewingTimer);
  viewingTimer = setTimeout(() => {
    fetch('/api/desk/viewing', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        tab: activeTab,
        render_id: renderId,
        page: currentPage,
        selected_text: currentSelectedText,
        ...extra,
      }),
    }).catch(() => {});
  }, 380);
}

function setTab(tab, { syncServer = false } = {}) {
  if (!['pdf', 'concept', 'notebook', 'lab'].includes(tab)) return;
  if (tab !== 'lab') document.body.classList.remove('cinema');
  activeTab = tab;
  els.tabs.forEach(btn => btn.classList.toggle('active', btn.dataset.tab === tab));
  els.tabPdf.hidden = tab !== 'pdf';
  els.tabConcept.hidden = tab !== 'concept';
  els.tabNotebook.hidden = tab !== 'notebook';
  els.tabLab.hidden = tab !== 'lab';
  els.focusAskForm.hidden = tab === 'lab' && !window.__ERIS_LAST_DESK_STATE__?.lab;
  if (tab !== 'lab') document.getElementById('cinemaBtn').setAttribute('aria-pressed','false');
  updateAskPill();
  if (tab === 'notebook') refreshNotebook();
  if (tab === 'lab') window.dispatchEvent(new Event('resize'));
  if (syncServer) {
    fetch('/api/desk/tab', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tab }),
    }).catch(() => {});
  }
}

function updateAskPill() {
  if (activeTab === 'pdf') {
    els.askCtxPill.textContent = pdfDoc ? `Trang ${currentPage}` : 'Sách PDF';
    els.focusAskInput.placeholder = pdfDoc
      ? `Hỏi Eris về trang ${currentPage}, hoặc bôi đen chữ trên sách…`
      : 'Nhắn hỏi Eris hoặc dán đường dẫn PDF…';
  } else if (activeTab === 'lab') {
    els.askCtxPill.textContent = 'Thí nghiệm';
    els.focusAskInput.placeholder = 'Hỏi Eris về kết quả hoặc nhờ thử cách khác…';
  } else if (activeTab === 'concept') {
    els.askCtxPill.textContent = 'Kiến thức nền';
    els.focusAskInput.placeholder = 'Hỏi thêm hoặc gõ cách bạn tự hiểu để Eris góp ý…';
  } else {
    els.askCtxPill.textContent = 'Sổ tay';
    els.focusAskInput.placeholder = 'Nhờ Eris bổ sung hoặc giải thích thêm mục nào trong sổ tay…';
  }
}

// --- REAL PDF.JS RENDERER + PROGRAMMATIC HIGHLIGHTER ---
async function ensurePdfLoaded(pathStr) {
  if (!pathStr || pathStr === loadedPdfPath && pdfDoc) return;
  ++renderSeq;
  renderTask?.cancel();
  pdfDoc = null;
  loadedPdfPath = pathStr;
  els.pdfEmpty.hidden = true;
  els.pdfPageStage.hidden = false;
  try {
    const loadingTask = pdfjsLib.getDocument({
      url: '/api/pdf/file?v=' + encodeURIComponent(pathStr),
      disableAutoFetch: true,
      disableStream: false,
    });
    const doc = await loadingTask.promise;
    if (loadedPdfPath !== pathStr) { await doc.destroy(); return; }
    pdfDoc = doc;
    els.pdfTotalPages.textContent = String(pdfDoc.numPages);
    els.pdfPageInput.max = String(pdfDoc.numPages);
    await renderPdfPage(currentPage);
  } catch (err) {
    if (loadedPdfPath !== pathStr) return;
    loadedPdfPath = '';
    reportRender(false);
    console.error('[Eris Desk] PDF load failed:', err);
    showToast('Không tải được file PDF.');
  }
}

function normText(s) {
  return String(s || '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').replace(/\s+/g, ' ').trim();
}

function applyPdfHighlight(quote, label) {
  els.pdfHighlightLayer.replaceChildren();
  els.erisPointerBanner.hidden = true;
  const target = normText(quote);
  if (!target) return false;

  // Require the whole phrase. Keyword overlap cannot confirm a highlight.
  let combined = ' ';
  const ranges = [];
  for (const sp of els.pdfTextLayer.querySelectorAll('span')) {
    const t = normText(sp.textContent);
    if (!t) continue;
    const start = combined.length;
    combined += t + ' ';
    ranges.push({ sp, start, end: start + t.length });
  }
  const match = combined.indexOf(' ' + target + ' ');
  const pos = match + 1;
  const matchedSpans = match >= 0 ? ranges.filter(r => r.end > pos && r.start < pos + target.length)
    .map(r => r.sp).filter(sp => sp.offsetWidth && sp.offsetHeight) : [];

  if (matchedSpans.length) {
    let firstBox = null;
    for (const sp of matchedSpans) {
      const box = document.createElement('div');
      box.className = 'pdf-hl-box';
      box.style.left = (sp.offsetLeft - 3) + 'px';
      box.style.top = (sp.offsetTop - 2) + 'px';
      box.style.width = (sp.offsetWidth + 6) + 'px';
      box.style.height = (sp.offsetHeight + 4) + 'px';
      els.pdfHighlightLayer.appendChild(box);
      if (!firstBox) firstBox = box;
    }
    els.erisPointerBanner.hidden = false;
    els.erisPointerText.textContent = label ? `Eris đang chỉ: ${label}` : `Eris đang đánh dấu: “${quote.slice(0, 72)}”`;
    if (firstBox) {
      requestAnimationFrame(() => firstBox.scrollIntoView({ behavior: 'smooth', block: 'center' }));
    }
  } else {
    els.erisPointerBanner.hidden = false;
    els.erisPointerText.textContent = `Không tìm thấy đoạn cần tô trên trang ${currentPage}.`;
  }
  return matchedSpans.length > 0;
}

function reportRender(rendered, highlighted = false) {
  fetch('/api/desk/viewing', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ render_id: renderId, page: currentPage, rendered, highlighted }),
  }).catch(() => showToast('Chưa đồng bộ được trang PDF với Eris.'));
}

function turnManually(page) {
  pendingHighlightQuote = '';
  pendingHighlightLabel = '';
  renderPdfPage(page);
}

async function renderPdfPage(pageNum) {
  if (!pdfDoc) return;
  const clamped = Math.max(1, Math.min(pdfDoc.numPages, Number(pageNum) || 1));
  clearTimeout(viewingTimer);
  currentSelectedText = '';
  els.selectionPopover.hidden = true;
  currentPage = clamped;
  els.pdfPageInput.value = String(clamped);
  els.pdfZoomLabel.textContent = `${Math.round(currentScale * 100)}%`;
  updateAskPill();

  const mySeq = ++renderSeq;
  if (renderTask) {
    try { renderTask.cancel(); } catch {}
    renderTask = null;
  }

  try {
    await paintPage(clamped, mySeq);
  } catch (err) {
    if (mySeq !== renderSeq || err?.name === 'RenderingCancelledException') return;
    reportRender(false);
    console.error(err);
    showToast('Không hiển thị được trang PDF.');
  }
}

async function paintPage(clamped, mySeq) {
  const page = await pdfDoc.getPage(clamped);
  if (mySeq !== renderSeq) return;
  const viewport = page.getViewport({ scale: currentScale });
  const dpr = Math.min(window.devicePixelRatio || 1, 2);

  els.pdfPageStage.style.width = `${viewport.width}px`;
  els.pdfPageStage.style.height = `${viewport.height}px`;
  els.pdfCanvas.width = Math.floor(viewport.width * dpr);
  els.pdfCanvas.height = Math.floor(viewport.height * dpr);
  els.pdfCanvas.style.width = `${viewport.width}px`;
  els.pdfCanvas.style.height = `${viewport.height}px`;

  const ctx = els.pdfCanvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  renderTask = page.render({ canvasContext: ctx, viewport });
  await renderTask.promise;
  if (mySeq !== renderSeq) return;

  // Build crisp selectable text layer aligned with PDF canvas
  const textContent = await page.getTextContent();
  if (mySeq !== renderSeq) return;
  els.pdfTextLayer.replaceChildren();
  const frag = document.createDocumentFragment();
  for (const item of textContent.items) {
    if (!item.str || !item.str.trim()) continue;
    const tx = pdfjsLib.Util.transform(viewport.transform, item.transform);
    const fontHeight = Math.hypot(tx[2], tx[3]) || (item.height * currentScale) || 12;
    const span = document.createElement('span');
    span.textContent = item.str;
    span.style.left = `${tx[4]}px`;
    span.style.top = `${tx[5] - fontHeight}px`;
    span.style.fontSize = `${fontHeight}px`;
    if (item.width > 0) {
      span.style.width = `${item.width * currentScale}px`;
    }
    frag.appendChild(span);
  }
  els.pdfTextLayer.appendChild(frag);

  const marked = applyPdfHighlight(pendingHighlightQuote, pendingHighlightLabel);
  reportRender(true, marked);
}

// --- CONCEPT TAB// --- CONCEPT TAB & NOTEBOOK TAB ---
function renderConceptTab(study) {
  const card = study?.concept_card;
  const core10 = study?.knowledge_map?.core_10 || [];
  currentConcept = card || null;

  if (!card || !card.markdown) {
    els.conceptEmpty.hidden = false;
    els.conceptBody.hidden = true;
    els.coreJumpGrid.replaceChildren();
    for (const c of core10) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'core-jump-card';
      btn.innerHTML = `<strong>${escapeHtml(c.title)}</strong><small>Tr.${escapeHtml(c.pages || '?')}</small>`;
      btn.addEventListener('click', () => {
        if (c.start_page) {
          setTab('pdf', { syncServer: true });
          turnManually(c.start_page);
        }
      });
      els.coreJumpGrid.appendChild(btn);
    }
    return;
  }

  els.conceptEmpty.hidden = true;
  els.conceptBody.hidden = false;
  els.conceptKicker.textContent = card.kicker || 'KIẾN THỨC NỀN';
  els.conceptTitle.textContent = card.title || '';
  els.conceptMarkdown.innerHTML = renderMarkdown(card.markdown || '');
  if (card.trap) {
    els.conceptTrap.hidden = false;
    els.conceptTrap.innerHTML = `<strong>Dễ nhầm</strong> ${renderInlineMd(card.trap)}`;
  } else {
    els.conceptTrap.hidden = true;
  }
  if (card.question) {
    els.conceptQuestion.hidden = false;
    els.conceptQuestion.innerHTML = `<strong>Thử suy nghĩ</strong> ${renderInlineMd(card.question)}`;
  } else {
    els.conceptQuestion.hidden = true;
  }
}

async function refreshNotebook() {
  try {
    const resp = await fetch('/api/study/notebook', { cache: 'no-store' });
    const data = await resp.json();
    const md = String(data.markdown || '').trim();
    if (!data.path && md.includes('Chưa có mục lục tra cứu') && !md.includes('Ghi chú rút gọn')) {
      els.nbPathLabel.textContent = 'Chưa có ghi chép';
      els.nbArticle.innerHTML = '<div class="empty-nb"><h3>Trang đầu tiên</h3><p>Chọn một đoạn trong sách rồi nhấn <strong>Lưu sổ tay</strong>.<br>Thẻ kiến thức bạn lưu cũng sẽ xuất hiện ở đây.</p></div>';
      return;
    }
    els.nbPathLabel.textContent = data.path?.split(/[\\/]/).pop() || 'Sổ tay';
    els.nbPathLabel.title = data.path || '';
    els.nbArticle.innerHTML = renderMarkdown(md);
  } catch {}
}

function populateChapters(chapters, core10 = []) {
  if (!Array.isArray(chapters) || !chapters.length) {
    els.pdfChapterSelect.hidden = true;
    return;
  }
  const prevVal = els.pdfChapterSelect.value;
  els.pdfChapterSelect.hidden = false;
  els.pdfChapterSelect.replaceChildren();
  const coreRanges = (core10 || []).map(c => [Number(c.start_page || 0), Number(c.end_page || 0)]);
  const isCoreChapter = ch => coreRanges.some(([s, e]) => Number(ch.start_page || 0) <= e && Number(ch.end_page || 0) >= s);
  const coreCount = chapters.filter(isCoreChapter).length;

  const def = document.createElement('option');
  def.value = '';
  def.textContent = coreCount
    ? `Mục lục (${coreCount} lõi / ${chapters.length} chương)`
    : `Mục lục (${chapters.length} chương)`;
  els.pdfChapterSelect.appendChild(def);
  for (const ch of chapters) {
    const opt = document.createElement('option');
    opt.value = String(ch.start_page || 1);
    const badge = coreRanges.length ? (isCoreChapter(ch) ? '🔥 LÕI · ' : '⏩ Skip · ') : '';
    opt.textContent = `${badge}Ch.${ch.number}: ${String(ch.title || '').slice(0, 34)} (Tr.${ch.start_page})`;
    els.pdfChapterSelect.appendChild(opt);
  }
  if (prevVal) els.pdfChapterSelect.value = prevVal;
}

// --- RECEIVE LIVE STATE FROM SSE (via stage.js) ---
async function handleDeskState(state) {
  if (!state || typeof state !== 'object') return;
  if (state.revision != null && state.revision <= lastDeskRevision) return;
  lastDeskRevision = state.revision ?? lastDeskRevision;
  const study = state.study || {};
  const scene = state.scene || 'pendulum';

  // Count earned notes for subtle badge
  const earnedCount = (study.live_notes || []).length + (study.knowledge_gaps || []).filter(g => !g.resolved).length;
  if (earnedCount > 0) {
    els.notebookBadge.hidden = false;
    els.notebookBadge.textContent = String(earnedCount);
  } else {
    els.notebookBadge.hidden = true;
  }

  // Decide active tab smoothly when Eris drives it
  els.tabLab.classList.toggle('physics-active', !!state.lab);
  if (activeTab === 'lab') els.focusAskForm.hidden = !state.lab;
  if (state.lab) {
    if (activeTab !== 'lab') setTab('lab');
  } else if (scene === 'custom_html' || ['pendulum', 'projectile', 'wave', 'function_plot'].includes(scene)) {
    if (scene === 'custom_html' || state.scene_requested || (state.prompt && state.prompt.question)) {
      setTab('lab');
    }
  } else if (scene === 'study_board') {
    const desired = study.active_tab || 'pdf';
    if (desired !== activeTab) setTab(desired);
  }

  // Update PDF view if present
  const pv = study.pdf_view || {};
  const core10 = study.knowledge_map?.core_10 || [];
  if (pv.chapters?.length) populateChapters(pv.chapters, core10);
  if (pv.path) {
    const targetPage = Number(pv.page || 1);
    const hlSig = JSON.stringify([pv.path, pv.render_id, targetPage, pv.highlight_quote, pv.highlight_label]);
    if (hlSig !== lastHighlightSig) {
      lastHighlightSig = hlSig;
      renderId = pv.render_id || null;
      clearTimeout(viewingTimer);
      pendingHighlightQuote = pv.highlight_quote || '';
      pendingHighlightLabel = pv.highlight_label || '';
      if (pv.path !== loadedPdfPath) {
        currentPage = targetPage;
        await ensurePdfLoaded(pv.path);
      } else if (!pdfDoc) {
        currentPage = targetPage;
      } else if (targetPage !== currentPage || pv.render_status === 'pending') {
        await renderPdfPage(targetPage);
      }
    }
  }

  updateAskPill();
  renderConceptTab(study);
  if (activeTab === 'notebook') refreshNotebook();
}

window.addEventListener('eris:desk-state', ev => { handleDeskState(ev.detail); });

// Guarantee initial sync even if stage.js fetched state before ES module desk.js finished loading!
if (window.__ERIS_LAST_DESK_STATE__) {
  handleDeskState(window.__ERIS_LAST_DESK_STATE__);
} else {
  fetch('/api/state', { cache: 'no-store' }).then(r => r.json()).then(handleDeskState).catch(() => {});
}

// --- USER INTERACTIONS ---
els.tabs.forEach(btn => {
  btn.addEventListener('click', () => setTab(btn.dataset.tab, { syncServer: true }));
});

els.pdfPrevBtn.addEventListener('click', () => {
  if (!pdfDoc || currentPage <= 1) return;
  turnManually(currentPage - 1);
});

els.pdfNextBtn.addEventListener('click', () => {
  if (!pdfDoc || currentPage >= pdfDoc.numPages) return;
  turnManually(currentPage + 1);
});

els.pdfPageInput.addEventListener('change', () => {
  turnManually(Number(els.pdfPageInput.value));
});

els.pdfChapterSelect.addEventListener('change', () => {
  const pg = Number(els.pdfChapterSelect.value);
  if (pg > 0) {
    turnManually(pg);
  }
});

els.pdfZoomOut.addEventListener('click', () => {
  currentScale = Math.max(0.75, Number((currentScale - 0.15).toFixed(2)));
  renderPdfPage(currentPage);
});

els.pdfZoomIn.addEventListener('click', () => {
  currentScale = Math.min(2.2, Number((currentScale + 0.15).toFixed(2)));
  renderPdfPage(currentPage);
});

els.quickPdfBtn.addEventListener('click', async () => {
  const p = (els.quickPdfPath.value || '').trim().replace(/^"|"$/g, '');
  if (!p) return;
  const r = await fetch('/api/desk/open_pdf', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ path: p, page: 1 }),
  });
  if (!r.ok) showToast('Không tìm thấy file PDF tại đường dẫn đó.');
});

// Text selection popover on real PDF page -> Ask Eris / Save Note
els.pdfScroll.addEventListener('mouseup', () => {
  const sel = window.getSelection();
  const txt = (sel?.toString() || '').replace(/\s+/g, ' ').trim();
  if (!txt || txt.length < 4) {
    els.selectionPopover.hidden = true;
    currentSelectedText = '';
    return;
  }
  currentSelectedText = txt.slice(0, 420);
  sendSilentViewing({ selected_text: currentSelectedText });
  const range = sel.getRangeAt(0);
  const rect = range.getBoundingClientRect();
  const parentRect = els.tabPdf.getBoundingClientRect();
  els.selectionPopover.style.left = `${Math.max(12, Math.min(parentRect.width - 210, rect.left - parentRect.left + rect.width / 2 - 95))}px`;
  els.selectionPopover.style.top = `${Math.max(54, rect.top - parentRect.top - 42)}px`;
  els.selectionPopover.hidden = false;
});

document.addEventListener('mousedown', ev => {
  if (!els.selectionPopover.contains(ev.target)) {
    els.selectionPopover.hidden = true;
  }
});

els.selAskBtn.addEventListener('click', async () => {
  if (!currentSelectedText) return;
  const quote = currentSelectedText;
  els.selectionPopover.hidden = true;
  window.getSelection()?.removeAllRanges();
  const r = await fetch('/api/desk/ask', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ page: currentPage, selected_text: quote }),
  });
  showToast(r.ok ? 'Đã gửi đoạn vừa bôi cho Eris ✦' : 'Eris chưa mở hoặc chưa kết nối.');
});

els.selSaveBtn.addEventListener('click', async () => {
  if (!currentSelectedText) return;
  const quote = currentSelectedText;
  els.selectionPopover.hidden = true;
  window.getSelection()?.removeAllRanges();
  const r = await fetch('/api/desk/save_note', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ title: `Trích trang ${currentPage}`, content: quote, page: currentPage, tag: 'summary' }),
  });
  if (r.ok) showToast('Đã lưu vào Sổ tay sống ✓');
});

// Concept tab actions
els.conceptBackPdfBtn.addEventListener('click', () => setTab('pdf', { syncServer: true }));
els.conceptSaveBtn.addEventListener('click', async () => {
  if (!currentConcept) return;
  const r = await fetch('/api/desk/save_note', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      title: currentConcept.title || 'Kiến thức nền',
      content: currentConcept.markdown || '',
      page: currentPage,
      tag: 'rule',
    }),
  });
  if (r.ok) showToast('Đã lưu thẻ kiến thức vào Sổ tay ✓');
});

// Notebook tab actions
els.nbPrintBtn.addEventListener('click', () => window.print());
els.nbDownloadBtn.addEventListener('click', () => window.open('/api/study/export', '_blank'));

// Bottom Focus Ask Bar -> direct to Eris!
els.focusAskForm.addEventListener('submit', async ev => {
  ev.preventDefault();
  const q = (els.focusAskInput.value || '').trim();
  if (!q) return;
  els.focusAskInput.value = '';
  const r = await fetch('/api/desk/ask', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(activeTab === 'lab' ? { question: q }
      : { question: q, page: currentPage, selected_text: currentSelectedText }),
  });
  showToast(r.ok ? 'Đã gửi cho Eris ✦' : 'Chưa kết nối tới Eris.');
});

// Ingest modal
els.openIngestBtn.addEventListener('click', () => {
  els.ingestOverlay.hidden = false;
  els.ingestSources.focus();
});
els.closeIngestBtn.addEventListener('click', () => { els.ingestOverlay.hidden = true; });
els.ingestFilePicker.addEventListener('change', async () => {
  uploadedFiles = [];
  for (const f of Array.from(els.ingestFilePicker.files || []).slice(0, 8)) {
    try { uploadedFiles.push({ name: f.name, content: (await f.text()).slice(0, 18000) }); } catch {}
  }
  els.ingestFileStatus.textContent = uploadedFiles.length ? `Đã chọn ${uploadedFiles.length} file` : 'Chưa chọn file thêm';
});
els.ingestForm.addEventListener('submit', async ev => {
  ev.preventDefault();
  const raw = (els.ingestSources.value || '').trim();
  const cleanedPath = raw.replace(/^"|"$/g, '');
  if (!raw && !uploadedFiles.length) return;
  els.ingestSubmitBtn.disabled = true;
  try {
    // Single PDF path -> open directly in PDF.js Focus Desk!
    if (!uploadedFiles.length && !raw.includes('\n') && cleanedPath.toLowerCase().endsWith('.pdf')) {
      const r = await fetch('/api/desk/open_pdf', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path: cleanedPath, page: 1 }),
      });
      if (!r.ok) throw new Error('pdf_not_found');
      els.ingestOverlay.hidden = true;
      setTab('pdf');
      showToast('Đã mở sách PDF lên bàn học ✦');
    } else {
      const r = await fetch('/api/study/synthesize', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          topic: (els.ingestTopic.value || '').trim() || 'Tổng hợp đa nguồn',
          sources_text: raw,
          files: uploadedFiles,
          goal_mode: els.ingestGoal.value || 'deep_mastery',
        }),
      });
      if (!r.ok) throw new Error('synth_failed');
      els.ingestOverlay.hidden = true;
      setTab('notebook');
      showToast('Worker đang tổng hợp đa nguồn…');
    }
  } catch {
    els.ingestHint.textContent = 'Không mở được — kiểm tra đường dẫn file hoặc server.';
  } finally {
    els.ingestSubmitBtn.disabled = false;
  }
});
