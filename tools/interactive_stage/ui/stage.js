'use strict';

(() => {
  const canvas = document.getElementById('stageCanvas');
  const ctx = canvas.getContext('2d');
  const sandboxFrame = document.getElementById('sandboxFrame');
  const titleEl = document.getElementById('stageTitle');
  const subtitleEl = document.getElementById('stageSubtitle');
  const liveOrb = document.getElementById('liveOrb');
  const telemetryEl = document.getElementById('telemetryStrip');
  const controlsDrawer = document.getElementById('controlsDrawer');
  const controlsList = document.getElementById('controlsList');
  const sceneBadge = document.getElementById('sceneBadge');
  const pauseBtn = document.getElementById('pauseBtn');
  const resetBtn = document.getElementById('resetBtn');
  const controlsToggle = document.getElementById('controlsToggle');
  const socraticHud = document.getElementById('socraticHud');
  const socraticQuestion = document.getElementById('socraticQuestion');
  const socraticChoices = document.getElementById('socraticChoices');
  const hintToggle = document.getElementById('hintToggle');
  const socraticHint = document.getElementById('socraticHint');
  const socraticStatus = document.getElementById('socraticStatus');
  const standbyOverlay = document.getElementById('standbyOverlay');
  const wakeBtn = document.getElementById('wakeBtn');
  const studyBoard = document.getElementById('studyBoard');
  const studyDocTitle = document.getElementById('studyDocTitle');
  const goalSwitcher = document.getElementById('goalSwitcher');
  const studyProgress = document.getElementById('studyProgress');
  const spotlightBanner = document.getElementById('spotlightBanner');
  const spotlightNoteText = document.getElementById('spotlightNoteText');
  const workerStatusChip = document.getElementById('workerStatusChip');
  const anchorList = document.getElementById('anchorList');
  const notesCountTitle = document.getElementById('notesCountTitle');
  const nextAnchorBtn = document.getElementById('nextAnchorBtn');
  const exportNotesBtn = document.getElementById('exportNotesBtn');
  const drillBox = document.getElementById('drillBox');
  const drillQuestion = document.getElementById('drillQuestion');
  const drillInput = document.getElementById('drillInput');
  const drillFeedback = document.getElementById('drillFeedback');
  const drillScoreBadge = document.getElementById('drillScoreBadge');
  const submitDrillBtn = document.getElementById('submitDrillBtn');
  const gapsSection = document.getElementById('gapsSection');
  const gapsList = document.getElementById('gapsList');
  const liveNotesList = document.getElementById('liveNotesList');
  const coreTierStrip = document.getElementById('coreTierStrip');
  const coreCardsList = document.getElementById('coreCardsList');
  const refCountTag = document.getElementById('refCountTag');
  const notebookPathBar = document.getElementById('notebookPathBar');
  const openIngestBtn = document.getElementById('openIngestBtn');
  const ingestOverlay = document.getElementById('ingestOverlay');
  const closeIngestBtn = document.getElementById('closeIngestBtn');
  const ingestForm = document.getElementById('ingestForm');
  const ingestTopic = document.getElementById('ingestTopic');
  const ingestSources = document.getElementById('ingestSources');
  const ingestFilePicker = document.getElementById('ingestFilePicker');
  const ingestFileStatus = document.getElementById('ingestFileStatus');
  const ingestGoal = document.getElementById('ingestGoal');
  const ingestHint = document.getElementById('ingestHint');
  const ingestSubmitBtn = document.getElementById('ingestSubmitBtn');
  const openNotebookViewBtn = document.getElementById('openNotebookViewBtn');
  const notebookView = document.getElementById('notebookView');
  const nbPathLabel = document.getElementById('nbPathLabel');
  const nbArticle = document.getElementById('nbArticle');
  const nbBackToStudyBtn = document.getElementById('nbBackToStudyBtn');
  const nbPrintBtn = document.getElementById('nbPrintBtn');
  const nbDownloadBtn = document.getElementById('nbDownloadBtn');
  let notebookMode = false;
  let uploadedFiles = [];
  let lastSpotlightId = '';

  let appState = {
    revision: 0,
    visible: true,
    scene: 'pendulum',
    title: 'Con lắc đơn · Dao động điều hòa',
    subtitle: '',
    params: { length: 1.6, gravity: 9.81, angle_deg: 35, damping: 0.008, mass: 1.0, show_vectors: true, show_trail: true, paused: false },
    custom_html: '',
    prompt: null,
  };

  let lastAppliedRevision = -1;
  let lastCustomHtml = '';
  let paused = false;
  let interactTimer = null;

  // Dynamic simulation state
  const sim = {
    // Pendulum
    theta: (35 * Math.PI) / 180,
    omega: 0,
    trail: [],
    history: [],
    pivot: { x: 0, y: 0 },
    bob: { x: 0, y: 0 },
    pixelsPerMeter: 160,
    draggingPendulum: false,
    // Projectile
    projT: 0,
    // Wave
    waveT: 0,
    // Function plot
    draggingX0: false,
    plotBounds: { left: 60, right: 60, top: 70, bottom: 70, xmin: -6, xmax: 6, ymin: -4, ymax: 4 },
  };

  function postInteract(kind, extra = {}) {
    fetch('/api/interact', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ kind, scene: appState.scene, params: appState.params, ...extra }),
    }).catch(() => {});
  }

  function scheduleParamSync() {
    clearTimeout(interactTimer);
    interactTimer = setTimeout(() => postInteract('param_change'), 180);
  }

  // Safe mathematical expression parser for function_plot
  function compileMathExpression(source) {
    if (typeof source !== 'string' || source.length > 140) return null;
    const raw = source.replace(/\s+/g, '').toLowerCase();
    const tokens = raw.match(/(?:\d+(?:\.\d+)?|(?:sin|cos|tan|sqrt|log|exp|abs|pi|x)|[()+\-*/^])/g);
    if (!tokens || tokens.length > 120 || tokens.join('') !== raw) return null;
    let idx = 0;
    const fns = { sin: Math.sin, cos: Math.cos, tan: Math.tan, sqrt: Math.sqrt, log: Math.log, exp: Math.exp, abs: Math.abs };
    function atom() {
      const tok = tokens[idx++];
      if (!tok) throw new Error('missing');
      if (tok === '(') {
        const inner = parse(0);
        if (tokens[idx++] !== ')') throw new Error('paren');
        return inner;
      }
      if (tok === '+' || tok === '-') {
        const f = atom();
        return x => (tok === '-' ? -f(x) : f(x));
      }
      if (tok === 'x') return x => x;
      if (tok === 'pi') return () => Math.PI;
      if (fns[tok]) {
        if (tokens[idx++] !== '(') throw new Error('fn(');
        const f = parse(0);
        if (tokens[idx++] !== ')') throw new Error('fn)');
        return x => fns[tok](f(x));
      }
      const n = Number(tok);
      if (Number.isFinite(n)) return () => n;
      throw new Error('bad');
    }
    const prec = { '+': 1, '-': 1, '*': 2, '/': 2, '^': 3 };
    function parse(minP) {
      let lhs = atom();
      while (idx < tokens.length) {
        const op = tokens[idx], p = prec[op];
        if (p === undefined || p < minP) break;
        idx++;
        const rhs = parse(p + (op === '^' ? 0 : 1));
        const left = lhs;
        lhs = x => {
          const a = left(x), b = rhs(x);
          if (op === '+') return a + b;
          if (op === '-') return a - b;
          if (op === '*') return a * b;
          if (op === '/') return a / b;
          return Math.pow(a, b);
        };
      }
      return lhs;
    }
    try {
      const fn = parse(0);
      return idx === tokens.length ? fn : null;
    } catch {
      return null;
    }
  }

  function resetSimulationState() {
    const p = appState.params || {};
    if (appState.scene === 'pendulum') {
      sim.theta = (Number(p.angle_deg ?? 35) * Math.PI) / 180;
      sim.omega = 0;
      sim.trail = [];
      sim.history = [];
    } else if (appState.scene === 'projectile') {
      sim.projT = 0;
    } else if (appState.scene === 'wave') {
      sim.waveT = 0;
    }
  }

  const CONTROL_SCHEMAS = {
    pendulum: [
      { key: 'length', label: 'Chiều dài dây L', min: 0.4, max: 3.2, step: 0.05, unit: 'm' },
      { key: 'gravity', label: 'Trọng trường g', min: 1.6, max: 24.8, step: 0.1, unit: 'm/s²' },
      { key: 'angle_deg', label: 'Góc ban đầu θ₀', min: -85, max: 85, step: 1, unit: '°', resetOnInput: true },
      { key: 'damping', label: 'Ma sát cản', min: 0, max: 0.08, step: 0.002, unit: '' },
      { key: 'show_vectors', label: 'Hiện vector vận tốc / lực', type: 'checkbox' },
      { key: 'show_trail', label: 'Hiện vệt quỹ đạo', type: 'checkbox' },
    ],
    projectile: [
      { key: 'speed', label: 'Vận tốc đầu v₀', min: 8, max: 45, step: 0.5, unit: 'm/s' },
      { key: 'angle_deg', label: 'Góc ném θ', min: 10, max: 85, step: 1, unit: '°' },
      { key: 'gravity', label: 'Trọng trường g', min: 1.6, max: 20, step: 0.1, unit: 'm/s²' },
      { key: 'height', label: 'Độ cao ban đầu h₀', min: 0, max: 18, step: 0.5, unit: 'm' },
      { key: 'show_vectors', label: 'Hiện vector vx, vy', type: 'checkbox' },
    ],
    wave: [
      { key: 'amp1', label: 'Biên độ sóng 1 (A₁)', min: 0, max: 2, step: 0.05, unit: '' },
      { key: 'freq1', label: 'Tần số sóng 1 (f₁)', min: 0.4, max: 4, step: 0.1, unit: 'Hz' },
      { key: 'amp2', label: 'Biên độ sóng 2 (A₂)', min: 0, max: 2, step: 0.05, unit: '' },
      { key: 'freq2', label: 'Tần số sóng 2 (f₂)', min: 0.4, max: 4, step: 0.1, unit: 'Hz' },
      { key: 'phase_deg', label: 'Độ lệch pha Δφ', min: 0, max: 360, step: 5, unit: '°' },
      { key: 'speed', label: 'Tốc độ thời gian', min: 0.2, max: 2.5, step: 0.1, unit: 'x' },
    ],
    function_plot: [
      { key: 'expression', label: 'Hàm số f(x)', type: 'text' },
      { key: 'x0', label: 'Điểm khảo sát x₀', min: -6, max: 6, step: 0.05, unit: '' },
      { key: 'show_tangent', label: 'Hiện đường tiếp tuyến', type: 'checkbox' },
      { key: 'show_derivative', label: "Hiện đồ thị f'(x)", type: 'checkbox' },
    ],
  };

  function renderControls() {
    const schema = CONTROL_SCHEMAS[appState.scene];
    sceneBadge.textContent = String(appState.scene || '').toUpperCase();
    controlsList.replaceChildren();
    if (!schema) {
      controlsDrawer.hidden = true;
      return;
    }
    controlsDrawer.hidden = false;
    for (const field of schema) {
      const val = appState.params[field.key];
      if (field.type === 'checkbox') {
        const label = document.createElement('label');
        label.className = 'toggle-row';
        label.innerHTML = `<span>${field.label}</span>`;
        const input = document.createElement('input');
        input.type = 'checkbox';
        input.checked = Boolean(val);
        input.addEventListener('change', () => {
          appState.params[field.key] = input.checked;
          scheduleParamSync();
        });
        label.appendChild(input);
        controlsList.appendChild(label);
      } else if (field.type === 'text') {
        const row = document.createElement('div');
        row.className = 'control-row';
        const lbl = document.createElement('div');
        lbl.className = 'control-label';
        lbl.textContent = field.label;
        const input = document.createElement('input');
        input.type = 'text';
        input.value = String(val ?? 'sin(x)');
        input.addEventListener('input', () => {
          appState.params[field.key] = input.value;
          scheduleParamSync();
        });
        row.append(lbl, input);
        controlsList.appendChild(row);
      } else {
        const row = document.createElement('div');
        row.className = 'control-row';
        const head = document.createElement('div');
        head.className = 'control-label';
        const nameSpan = document.createElement('span');
        nameSpan.textContent = field.label;
        const out = document.createElement('output');
        out.textContent = `${Number(val ?? field.min).toFixed(field.step < 0.01 ? 3 : field.step < 1 ? 2 : 0)}${field.unit ? ' ' + field.unit : ''}`;
        head.append(nameSpan, out);
        const input = document.createElement('input');
        input.type = 'range';
        input.min = String(field.min);
        input.max = String(field.max);
        input.step = String(field.step);
        input.value = String(val ?? field.min);
        input.dataset.paramKey = field.key;
        input.addEventListener('input', () => {
          const num = Number(input.value);
          appState.params[field.key] = num;
          out.textContent = `${num.toFixed(field.step < 0.01 ? 3 : field.step < 1 ? 2 : 0)}${field.unit ? ' ' + field.unit : ''}`;
          if (field.resetOnInput) resetSimulationState();
          if (appState.scene === 'projectile') sim.projT = 0;
          scheduleParamSync();
        });
        row.append(head, input);
        controlsList.appendChild(row);
      }
    }
  }

  function renderPrompt() {
    const prompt = appState.prompt;
    if (!prompt || !prompt.question) {
      socraticHud.hidden = true;
      return;
    }
    socraticHud.hidden = false;
    socraticQuestion.textContent = prompt.question;
    socraticChoices.replaceChildren();
    for (const choice of prompt.choices || []) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'choice-btn' + (prompt.selected_choice === choice ? ' selected' : '');
      btn.textContent = choice;
      btn.addEventListener('click', () => {
        prompt.selected_choice = choice;
        socraticStatus.textContent = 'Đã gửi lựa chọn cho Eris ✓';
        renderPrompt();
        postInteract('answer', { choice });
      });
      socraticChoices.appendChild(btn);
    }
    if (prompt.hint) {
      hintToggle.hidden = false;
      socraticHint.textContent = prompt.hint;
      socraticHint.hidden = true;
    } else {
      hintToggle.hidden = true;
      socraticHint.hidden = true;
    }
    socraticStatus.textContent = prompt.selected_choice ? `Đã chọn: ${prompt.selected_choice}` : '';
  }

  function applyState(next) {
    if (!next || typeof next !== 'object') return;
    if (typeof next.revision === 'number' && next.revision === lastAppliedRevision && next.scene === appState.scene) return;
    const sceneChanged = next.scene !== appState.scene;
    const prevAngle = appState.params?.angle_deg;
    appState = next;
    lastAppliedRevision = typeof next.revision === 'number' ? next.revision : lastAppliedRevision + 1;
    paused = Boolean(appState.params?.paused);
    pauseBtn.textContent = paused ? '▶' : '⏸';

    titleEl.textContent = appState.title || 'Eris Interactive Stage';
    subtitleEl.textContent = appState.subtitle || '';
    standbyOverlay.hidden = appState.visible !== false;

    document.querySelectorAll('.scene-pills .pill').forEach(btn => {
      const target = notebookMode ? 'notebook_view' : appState.scene;
      btn.classList.toggle('active', btn.dataset.scene === target);
    });

    if (notebookMode) {
      sandboxFrame.hidden = true;
      studyBoard.hidden = true;
      notebookView.hidden = false;
      controlsDrawer.hidden = true;
      telemetryEl.innerHTML = '';
      refreshNotebookView();
    } else if (appState.scene === 'custom_html') {
      sandboxFrame.hidden = false;
      studyBoard.hidden = true;
      notebookView.hidden = true;
      telemetryEl.innerHTML = '';
      if (appState.custom_html !== lastCustomHtml) {
        lastCustomHtml = appState.custom_html || '';
        sandboxFrame.srcdoc = lastCustomHtml;
      }
    } else if (appState.scene === 'study_board') {
      sandboxFrame.hidden = true;
      studyBoard.hidden = false;
      notebookView.hidden = true;
      controlsDrawer.hidden = true;
      telemetryEl.innerHTML = '';
      renderStudyBoard(appState.study || null);
    } else {
      sandboxFrame.hidden = true;
      studyBoard.hidden = true;
      notebookView.hidden = true;
    }

    renderControls();
    renderPrompt();
    if (sceneChanged || (appState.scene === 'pendulum' && prevAngle !== appState.params?.angle_deg && !sim.draggingPendulum)) {
      resetSimulationState();
    }
  }

  function renderStudyBoard(study) {
    if (!study || !study.document) {
      studyDocTitle.textContent = 'Chưa nạp tài liệu';
      studyProgress.textContent = '0 / 0';
      spotlightBanner.hidden = true;
      anchorList.innerHTML = '<div class="note-card"><div class="note-body">Chưa có tài liệu nào được nạp. Hãy nhờ Eris gọi <code>study_load_doc</code> hoặc bấm nút bên trên.</div></div>';
      liveNotesList.replaceChildren();
      gapsSection.hidden = true;
      drillBox.hidden = true;
      return;
    }
    const doc = study.document;
    const readSet = new Set(study.read_anchors || []);
    const confusedSet = new Set(study.confused_anchors || []);
    const activeId = study.active_anchor_id || '';

    studyDocTitle.textContent = doc.title || 'Tài liệu học tập';
    studyProgress.textContent = `${readSet.size} / ${doc.anchor_count || (doc.anchors || []).length}`;
    workerStatusChip.textContent = study.worker_job_label
      ? `Worker: ${study.worker_job_label}`
      : `Worker: ${study.worker_status || 'idle'}`;
    goalSwitcher.querySelectorAll('button').forEach(btn => {
      btn.classList.toggle('active', btn.dataset.goal === study.goal_mode);
    });

    // 3-Tier Knowledge Map strip
    const kmap = study.knowledge_map || {};
    const core10 = kmap.core_10 || [];
    const ref70 = kmap.reference_70 || [];
    if (core10.length) {
      coreTierStrip.hidden = false;
      refCountTag.textContent = ref70.length ? `· ${ref70.length} mục tra cứu trong .md` : '';
      coreCardsList.replaceChildren();
      for (const c of core10) {
        const div = document.createElement('div');
        div.className = `core-pill st-${c.status || 'pending'}`;
        const icon = c.status === 'understood' ? '✓' : c.status === 'discussing' ? '●' : '○';
        const left = document.createElement('span');
        left.textContent = `${icon} ${c.title}`;
        const right = document.createElement('small');
        right.textContent = c.pages ? `Tr.${c.pages}` : '';
        div.append(left, right);
        coreCardsList.appendChild(div);
      }
      if (study.notebook_path) {
        notebookPathBar.hidden = false;
        notebookPathBar.textContent = `📓 Sổ tay sống: ${study.notebook_path}`;
      } else {
        notebookPathBar.hidden = true;
      }
    } else {
      coreTierStrip.hidden = true;
    }

    if (study.spotlight_note) {
      spotlightBanner.hidden = false;
      spotlightNoteText.textContent = study.spotlight_note;
    } else {
      spotlightBanner.hidden = true;
    }

    anchorList.replaceChildren();
    let activeEl = null;
    for (const a of doc.anchors || []) {
      const row = document.createElement('div');
      const isSpot = a.anchor_id === activeId;
      row.className = `anchor-row kind-${a.kind || 'paragraph'}` +
        (isSpot ? ' spotlight' : '') +
        (readSet.has(a.anchor_id) ? ' is-read' : '') +
        (confusedSet.has(a.anchor_id) ? ' is-confused' : '');
      row.dataset.anchorId = a.anchor_id;

      const meta = document.createElement('div');
      meta.className = 'anchor-meta';
      const statusLabel = readSet.has(a.anchor_id) ? '✓ Đã đọc' : confusedSet.has(a.anchor_id) ? '? Khó hiểu' : isSpot ? '● Eris đang chỉ' : '';
      meta.textContent = `Tr.${a.page} · ${a.anchor_id}${statusLabel ? ' · ' + statusLabel : ''}`;

      const text = document.createElement('div');
      text.className = 'anchor-text';
      text.textContent = a.text;

      row.append(meta, text);
      if (isSpot) {
        activeEl = row;
        const acts = document.createElement('div');
        acts.className = 'anchor-actions';
        const readBtn = document.createElement('button');
        readBtn.type = 'button';
        readBtn.className = 'mini-pill ok';
        readBtn.textContent = '✓ Đã đọc dòng này';
        readBtn.addEventListener('click', ev => {
          ev.stopPropagation();
          fetch('/api/study/focus', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ anchor_id: a.anchor_id, status: 'read' }),
          }).catch(() => {});
        });
        const confBtn = document.createElement('button');
        confBtn.type = 'button';
        confBtn.className = 'mini-pill warn';
        confBtn.textContent = '? Khó hiểu';
        confBtn.addEventListener('click', ev => {
          ev.stopPropagation();
          fetch('/api/study/focus', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ anchor_id: a.anchor_id, status: 'confused' }),
          }).catch(() => {});
        });
        acts.append(readBtn, confBtn);
        row.appendChild(acts);
      }

      row.addEventListener('click', () => {
        fetch('/api/study/focus', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ anchor_id: a.anchor_id, status: 'viewing' }),
        }).catch(() => {});
      });
      anchorList.appendChild(row);
    }

    if (activeEl && activeId !== lastSpotlightId) {
      lastSpotlightId = activeId;
      requestAnimationFrame(() => activeEl.scrollIntoView({ behavior: 'smooth', block: 'center' }));
    }

    // Active Drill
    const drill = study.active_drill;
    if (drill && drill.question) {
      drillBox.hidden = false;
      drillQuestion.textContent = drill.question;
      if (drill.evaluation) {
        drillScoreBadge.hidden = false;
        drillScoreBadge.textContent = `${drill.evaluation.score} / ${drill.evaluation.max_score} đ`;
        drillFeedback.textContent = drill.evaluation.feedback || '';
      } else {
        drillScoreBadge.hidden = true;
        drillFeedback.textContent = drill.hint ? `Gợi ý: ${drill.hint}` : '';
      }
    } else {
      drillBox.hidden = true;
    }

    // Knowledge Gaps
    const gaps = (study.knowledge_gaps || []).filter(g => !g.resolved);
    gapsList.replaceChildren();
    if (gaps.length) {
      gapsSection.hidden = false;
      for (const g of gaps.slice(-4).reverse()) {
        const div = document.createElement('div');
        div.className = 'gap-item';
        div.textContent = `⚠ ${g.mistake}`;
        gapsList.appendChild(div);
      }
    } else {
      gapsSection.hidden = true;
    }

    // Live Notes
    const notes = study.live_notes || [];
    notesCountTitle.textContent = `${notes.length} ghi chú`;
    liveNotesList.replaceChildren();
    for (const n of [...notes].reverse()) {
      const card = document.createElement('article');
      card.className = `note-card tag-${n.tag || 'summary'}`;
      const head = document.createElement('div');
      head.className = 'note-head';
      const titleSpan = document.createElement('span');
      titleSpan.textContent = n.title || 'Ghi chú';
      const tagSpan = document.createElement('span');
      tagSpan.className = 'note-tag';
      tagSpan.textContent = String(n.tag || 'summary').toUpperCase();
      head.append(titleSpan, tagSpan);
      const body = document.createElement('div');
      body.className = 'note-body';
      body.textContent = n.content || '';
      card.append(head, body);
      liveNotesList.appendChild(card);
    }
  }

  // Resize HiDPI canvas
  function resizeCanvas() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const rect = canvas.getBoundingClientRect();
    canvas.width = Math.max(1, Math.floor(rect.width * dpr));
    canvas.height = Math.max(1, Math.floor(rect.height * dpr));
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  window.addEventListener('resize', resizeCanvas);
  resizeCanvas();

  function drawGrid(w, h, step = 40) {
    ctx.save();
    ctx.strokeStyle = 'rgba(148, 163, 184, 0.065)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let x = step; x < w; x += step) {
      ctx.moveTo(x, 0); ctx.lineTo(x, h);
    }
    for (let y = step; y < h; y += step) {
      ctx.moveTo(0, y); ctx.lineTo(w, y);
    }
    ctx.stroke();
    ctx.restore();
  }

  function drawArrow(x1, y1, x2, y2, color, label) {
    const dx = x2 - x1, dy = y2 - y1;
    const len = Math.hypot(dx, dy);
    if (len < 6) return;
    const angle = Math.atan2(dy, dx);
    ctx.save();
    ctx.strokeStyle = color;
    ctx.fillStyle = color;
    ctx.lineWidth = 2.2;
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.lineTo(x2, y2);
    ctx.stroke();
    const head = 8;
    ctx.beginPath();
    ctx.moveTo(x2, y2);
    ctx.lineTo(x2 - head * Math.cos(angle - 0.45), y2 - head * Math.sin(angle - 0.45));
    ctx.lineTo(x2 - head * Math.cos(angle + 0.45), y2 - head * Math.sin(angle + 0.45));
    ctx.closePath();
    ctx.fill();
    if (label) {
      ctx.font = '600 11px "Cascadia Code", Consolas, monospace';
      ctx.fillText(label, x2 + 6, y2 - 4);
    }
    ctx.restore();
  }

  function setTelemetry(items) {
    telemetryEl.innerHTML = items.map(item =>
      `<div class="metric-chip ${item.tone || ''}"><span>${item.label}</span><strong>${item.value}</strong></div>`
    ).join('');
  }

  // --- SCENE 1: PENDULUM (RK4) ---
  function stepPendulum(dt, w, h) {
    const p = appState.params;
    const L = Math.max(0.25, Number(p.length ?? 1.6));
    const g = Math.max(0.5, Number(p.gravity ?? 9.81));
    const damping = Math.max(0, Number(p.damping ?? 0.008));
    const m = Math.max(0.2, Number(p.mass ?? 1.0));

    if (!paused && !sim.draggingPendulum) {
      const substeps = 4;
      const hStep = dt / substeps;
      const accel = (th, om) => -(g / L) * Math.sin(th) - damping * om * 6.0;
      for (let i = 0; i < substeps; i++) {
        const k1t = sim.omega;
        const k1o = accel(sim.theta, sim.omega);
        const k2t = sim.omega + 0.5 * hStep * k1o;
        const k2o = accel(sim.theta + 0.5 * hStep * k1t, sim.omega + 0.5 * hStep * k1o);
        const k3t = sim.omega + 0.5 * hStep * k2o;
        const k3o = accel(sim.theta + 0.5 * hStep * k2t, sim.omega + 0.5 * hStep * k2o);
        const k4t = sim.omega + hStep * k3o;
        const k4o = accel(sim.theta + hStep * k3t, sim.omega + hStep * k3o);
        sim.theta += (hStep / 6) * (k1t + 2 * k2t + 2 * k3t + k4t);
        sim.omega += (hStep / 6) * (k1o + 2 * k2o + 2 * k3o + k4o);
      }
      sim.history.push(sim.theta);
      if (sim.history.length > 180) sim.history.shift();
    }

    const usableW = controlsDrawer.classList.contains('collapsed') ? w : Math.max(360, w - 240);
    sim.pivot.x = usableW * 0.5;
    sim.pivot.y = Math.max(92, h * 0.19);
    sim.pixelsPerMeter = Math.min(usableW * 0.38, (h - sim.pivot.y - 110)) / Math.max(1.8, L);
    const armPx = L * sim.pixelsPerMeter;
    sim.bob.x = sim.pivot.x + Math.sin(sim.theta) * armPx;
    sim.bob.y = sim.pivot.y + Math.cos(sim.theta) * armPx;

    if (p.show_trail && !paused) {
      sim.trail.push({ x: sim.bob.x, y: sim.bob.y });
      if (sim.trail.length > 68) sim.trail.shift();
    } else if (!p.show_trail) {
      sim.trail = [];
    }

    // Equilibrium dashed line
    ctx.save();
    ctx.setLineDash([5, 6]);
    ctx.strokeStyle = 'rgba(148, 163, 184, 0.25)';
    ctx.beginPath();
    ctx.moveTo(sim.pivot.x, sim.pivot.y);
    ctx.lineTo(sim.pivot.x, sim.pivot.y + armPx + 24);
    ctx.stroke();
    ctx.restore();

    // Angle arc
    if (Math.abs(sim.theta) > 0.03) {
      ctx.save();
      ctx.strokeStyle = 'rgba(167, 139, 250, 0.7)';
      ctx.lineWidth = 2;
      ctx.beginPath();
      const startA = Math.PI / 2;
      const endA = Math.PI / 2 - sim.theta;
      ctx.arc(sim.pivot.x, sim.pivot.y, 44, Math.min(startA, endA), Math.max(startA, endA));
      ctx.stroke();
      ctx.restore();
    }

    // Glowing trail
    if (sim.trail.length > 2) {
      for (let i = 1; i < sim.trail.length; i++) {
        const alpha = (i / sim.trail.length) * 0.55;
        ctx.strokeStyle = `rgba(56, 189, 248, ${alpha.toFixed(3)})`;
        ctx.lineWidth = 2 + (i / sim.trail.length) * 2.5;
        ctx.beginPath();
        ctx.moveTo(sim.trail[i - 1].x, sim.trail[i - 1].y);
        ctx.lineTo(sim.trail[i].x, sim.trail[i].y);
        ctx.stroke();
      }
    }

    // Ceiling mount
    ctx.save();
    ctx.strokeStyle = 'rgba(148, 163, 184, 0.45)';
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(sim.pivot.x - 46, sim.pivot.y);
    ctx.lineTo(sim.pivot.x + 46, sim.pivot.y);
    ctx.stroke();

    // Rod
    const rodGrad = ctx.createLinearGradient(sim.pivot.x, sim.pivot.y, sim.bob.x, sim.bob.y);
    rodGrad.addColorStop(0, 'rgba(148, 163, 184, 0.55)');
    rodGrad.addColorStop(1, 'rgba(56, 189, 248, 0.95)');
    ctx.strokeStyle = rodGrad;
    ctx.lineWidth = 2.6;
    ctx.beginPath();
    ctx.moveTo(sim.pivot.x, sim.pivot.y);
    ctx.lineTo(sim.bob.x, sim.bob.y);
    ctx.stroke();

    // Pivot dot
    ctx.fillStyle = '#e2e8f0';
    ctx.beginPath();
    ctx.arc(sim.pivot.x, sim.pivot.y, 5, 0, Math.PI * 2);
    ctx.fill();

    // Vectors
    if (p.show_vectors) {
      const v = sim.omega * L;
      const vx = Math.cos(sim.theta) * v * 26;
      const vy = -Math.sin(sim.theta) * v * 26;
      drawArrow(sim.bob.x, sim.bob.y, sim.bob.x + vx, sim.bob.y + vy, '#34d399', 'v');
      drawArrow(sim.bob.x, sim.bob.y, sim.bob.x, sim.bob.y + m * g * 4.5, '#fbbf24', 'P');
    }

    // Glowing bob
    ctx.shadowColor = 'rgba(56, 189, 248, 0.75)';
    ctx.shadowBlur = 22;
    const bobGrad = ctx.createRadialGradient(sim.bob.x - 6, sim.bob.y - 6, 3, sim.bob.x, sim.bob.y, 20);
    bobGrad.addColorStop(0, '#e0f2fe');
    bobGrad.addColorStop(0.45, '#38bdf8');
    bobGrad.addColorStop(1, '#6366f1');
    ctx.fillStyle = bobGrad;
    ctx.beginPath();
    ctx.arc(sim.bob.x, sim.bob.y, 18, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();

    // Mini θ(t) sparkline bottom-left
    if (sim.history.length > 4) {
      const sx = 20, sy = h - (socraticHud.hidden ? 82 : 168), sw = 180, sh = 54;
      ctx.save();
      ctx.fillStyle = 'rgba(13, 20, 36, 0.65)';
      ctx.strokeStyle = 'rgba(148, 163, 184, 0.16)';
      ctx.beginPath();
      ctx.roundRect(sx, sy, sw, sh, 10);
      ctx.fill();
      ctx.stroke();
      ctx.strokeStyle = 'rgba(167, 139, 250, 0.9)';
      ctx.lineWidth = 1.8;
      ctx.beginPath();
      sim.history.forEach((val, i) => {
        const px = sx + 8 + (i / (sim.history.length - 1)) * (sw - 16);
        const py = sy + sh / 2 - Math.max(-1, Math.min(1, val / 1.5)) * (sh * 0.4);
        if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      });
      ctx.stroke();
      ctx.fillStyle = 'rgba(148, 163, 184, 0.85)';
      ctx.font = '10px "Cascadia Code", Consolas, monospace';
      ctx.fillText('θ(t)', sx + 8, sy + 13);
      ctx.restore();
    }

    const period = 2 * Math.PI * Math.sqrt(L / g);
    const vAbs = Math.abs(sim.omega * L);
    const ek = 0.5 * m * vAbs * vAbs;
    const ep = m * g * L * (1 - Math.cos(sim.theta));
    setTelemetry([
      { label: 'T ≈', value: `${period.toFixed(2)} s` },
      { label: 'θ', value: `${((sim.theta * 180) / Math.PI).toFixed(1)}°`, tone: 'violet' },
      { label: 'Ek', value: `${ek.toFixed(2)} J`, tone: 'emerald' },
      { label: 'Ep', value: `${ep.toFixed(2)} J`, tone: 'amber' },
    ]);
  }

  // --- SCENE 2: PROJECTILE ---
  function stepProjectile(dt, w, h) {
    const p = appState.params;
    const v0 = Math.max(1, Number(p.speed ?? 26));
    const rad = (Number(p.angle_deg ?? 45) * Math.PI) / 180;
    const g = Math.max(0.5, Number(p.gravity ?? 9.81));
    const h0 = Math.max(0, Number(p.height ?? 0));
    const vx0 = v0 * Math.cos(rad);
    const vy0 = v0 * Math.sin(rad);
    const tFlight = (vy0 + Math.sqrt(vy0 * vy0 + 2 * g * h0)) / g;
    const range = vx0 * tFlight;
    const maxH = h0 + (vy0 * vy0) / (2 * g);

    if (!paused) {
      sim.projT += dt;
      if (sim.projT > tFlight + 0.65) sim.projT = 0;
    }
    const t = Math.min(sim.projT, tFlight);
    const usableW = controlsDrawer.classList.contains('collapsed') ? w : Math.max(360, w - 260);
    const padL = 56, padB = socraticHud.hidden ? 64 : 155, padT = 82;
    const scaleX = (usableW - padL - 40) / Math.max(20, range * 1.12);
    const scaleY = (h - padB - padT) / Math.max(10, maxH * 1.25);
    const scale = Math.min(scaleX, scaleY);
    const toX = x => padL + x * scale;
    const toY = y => h - padB - y * scale;

    // Ground
    ctx.save();
    ctx.strokeStyle = 'rgba(148, 163, 184, 0.35)';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(padL - 20, toY(0));
    ctx.lineTo(usableW - 18, toY(0));
    ctx.stroke();

    // Full trajectory dashed
    ctx.setLineDash([6, 6]);
    ctx.strokeStyle = 'rgba(56, 189, 248, 0.4)';
    ctx.lineWidth = 2;
    ctx.beginPath();
    for (let i = 0; i <= 80; i++) {
      const ti = (tFlight * i) / 80;
      const px = toX(vx0 * ti);
      const py = toY(h0 + vy0 * ti - 0.5 * g * ti * ti);
      if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
    }
    ctx.stroke();
    ctx.setLineDash([]);

    // Active trail
    ctx.strokeStyle = '#38bdf8';
    ctx.lineWidth = 3;
    ctx.beginPath();
    for (let i = 0; i <= 50; i++) {
      const ti = (t * i) / 50;
      const px = toX(vx0 * ti);
      const py = toY(h0 + vy0 * ti - 0.5 * g * ti * ti);
      if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
    }
    ctx.stroke();

    // Ball
    const bx = toX(vx0 * t);
    const by = toY(Math.max(0, h0 + vy0 * t - 0.5 * g * t * t));
    const vy = vy0 - g * t;
    if (p.show_vectors) {
      drawArrow(bx, by, bx + vx0 * 2.2, by, '#34d399', 'vx');
      drawArrow(bx, by, bx, by - vy * 2.2, '#a78bfa', 'vy');
    }
    ctx.shadowColor = 'rgba(56, 189, 248, 0.8)';
    ctx.shadowBlur = 18;
    ctx.fillStyle = '#38bdf8';
    ctx.beginPath();
    ctx.arc(bx, by, 10, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();

    setTelemetry([
      { label: 'Tầm xa R', value: `${range.toFixed(1)} m` },
      { label: 'Hmax', value: `${maxH.toFixed(1)} m`, tone: 'violet' },
      { label: 't bay', value: `${tFlight.toFixed(2)} s`, tone: 'emerald' },
      { label: 't hiện tại', value: `${t.toFixed(2)} s`, tone: 'amber' },
    ]);
  }

  // --- SCENE 3: WAVE INTERFERENCE ---
  function stepWave(dt, w, h) {
    const p = appState.params;
    const a1 = Number(p.amp1 ?? 1.0), f1 = Number(p.freq1 ?? 1.2);
    const a2 = Number(p.amp2 ?? 0.8), f2 = Number(p.freq2 ?? 1.8);
    const phase = (Number(p.phase_deg ?? 0) * Math.PI) / 180;
    const speed = Number(p.speed ?? 1.0);
    if (!paused) sim.waveT += dt * speed;

    const usableW = controlsDrawer.classList.contains('collapsed') ? w : Math.max(360, w - 260);
    const midY = h * 0.52;
    const ampScale = Math.min(h * 0.14, 95);

    ctx.save();
    ctx.strokeStyle = 'rgba(148, 163, 184, 0.25)';
    ctx.beginPath();
    ctx.moveTo(28, midY);
    ctx.lineTo(usableW - 24, midY);
    ctx.stroke();

    const drawCurve = (fn, color, width, glow = false) => {
      ctx.save();
      ctx.strokeStyle = color;
      ctx.lineWidth = width;
      if (glow) {
        ctx.shadowColor = color;
        ctx.shadowBlur = 14;
      }
      ctx.beginPath();
      const steps = 240;
      for (let i = 0; i <= steps; i++) {
        const u = i / steps;
        const x = 28 + u * (usableW - 52);
        const y = midY - fn(u * Math.PI * 4) * ampScale;
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.stroke();
      ctx.restore();
    };

    drawCurve(k => a1 * Math.sin(k * f1 - sim.waveT * 2.5), 'rgba(56, 189, 248, 0.35)', 1.5);
    drawCurve(k => a2 * Math.sin(k * f2 - sim.waveT * 2.5 + phase), 'rgba(167, 139, 250, 0.35)', 1.5);
    drawCurve(
      k => a1 * Math.sin(k * f1 - sim.waveT * 2.5) + a2 * Math.sin(k * f2 - sim.waveT * 2.5 + phase),
      '#38bdf8',
      3.0,
      true
    );
    ctx.restore();

    setTelemetry([
      { label: 'y₁', value: `${a1.toFixed(1)}·sin(${f1.toFixed(1)}x)` },
      { label: 'y₂', value: `${a2.toFixed(1)}·sin(${f2.toFixed(1)}x + ${Number(p.phase_deg ?? 0).toFixed(0)}°)`, tone: 'violet' },
      { label: 'Δf', value: `${Math.abs(f1 - f2).toFixed(2)} Hz`, tone: 'emerald' },
    ]);
  }

  // --- SCENE 4: FUNCTION PLOT & TANGENT ---
  function stepFunctionPlot(w, h) {
    const p = appState.params;
    const expr = String(p.expression || 'sin(x) + 0.35*x');
    const fn = compileMathExpression(expr);
    const xmin = Number(p.xmin ?? -6), xmax = Number(p.xmax ?? 6);
    const x0 = Math.max(xmin, Math.min(xmax, Number(p.x0 ?? 1.2)));
    const usableW = controlsDrawer.classList.contains('collapsed') ? w : Math.max(360, w - 260);
    const left = 52, right = usableW - 26, top = 74, bottom = h - (socraticHud.hidden ? 48 : 148);
    const ymin = -4.5, ymax = 4.5;
    sim.plotBounds = { left, right, top, bottom, xmin, xmax, ymin, ymax };

    const toX = x => left + ((x - xmin) / (xmax - xmin)) * (right - left);
    const toY = y => top + ((ymax - y) / (ymax - ymin)) * (bottom - top);

    // Axes
    ctx.save();
    ctx.strokeStyle = 'rgba(148, 163, 184, 0.38)';
    ctx.lineWidth = 1.5;
    if (ymin < 0 && ymax > 0) {
      ctx.beginPath(); ctx.moveTo(left, toY(0)); ctx.lineTo(right, toY(0)); ctx.stroke();
    }
    if (xmin < 0 && xmax > 0) {
      ctx.beginPath(); ctx.moveTo(toX(0), top); ctx.lineTo(toX(0), bottom); ctx.stroke();
    }

    if (!fn) {
      ctx.fillStyle = '#fb7185';
      ctx.font = '13px "Cascadia Code", Consolas, monospace';
      ctx.fillText('Biểu thức chưa hợp lệ — thử: sin(x), x^2 - 2, cos(x)*exp(-0.2*x)', left + 12, top + 28);
      ctx.restore();
      return;
    }

    const deriv = x => (fn(x + 1e-4) - fn(x - 1e-4)) / 2e-4;

    // Derivative curve
    if (p.show_derivative) {
      ctx.strokeStyle = 'rgba(167, 139, 250, 0.45)';
      ctx.lineWidth = 1.8;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      let pen = false;
      for (let i = 0; i <= 260; i++) {
        const x = xmin + ((xmax - xmin) * i) / 260;
        const y = deriv(x);
        if (!Number.isFinite(y) || Math.abs(y) > 25) { pen = false; continue; }
        const px = toX(x), py = toY(y);
        if (!pen) { ctx.moveTo(px, py); pen = true; } else ctx.lineTo(px, py);
      }
      ctx.stroke();
      ctx.setLineDash([]);
    }

    // Main f(x) curve
    ctx.strokeStyle = '#38bdf8';
    ctx.lineWidth = 2.8;
    ctx.shadowColor = 'rgba(56, 189, 248, 0.65)';
    ctx.shadowBlur = 12;
    ctx.beginPath();
    let started = false;
    for (let i = 0; i <= 320; i++) {
      const x = xmin + ((xmax - xmin) * i) / 320;
      const y = fn(x);
      if (!Number.isFinite(y) || Math.abs(y) > 25) { started = false; continue; }
      const px = toX(x), py = toY(y);
      if (!started) { ctx.moveTo(px, py); started = true; } else ctx.lineTo(px, py);
    }
    ctx.stroke();
    ctx.shadowBlur = 0;

    // Tangent at x0
    const y0 = fn(x0);
    const slope = deriv(x0);
    if (Number.isFinite(y0) && Number.isFinite(slope)) {
      if (p.show_tangent) {
        const dx = (xmax - xmin) * 0.22;
        ctx.strokeStyle = '#34d399';
        ctx.lineWidth = 2.2;
        ctx.beginPath();
        ctx.moveTo(toX(x0 - dx), toY(y0 - slope * dx));
        ctx.lineTo(toX(x0 + dx), toY(y0 + slope * dx));
        ctx.stroke();
      }
      ctx.fillStyle = '#fbbf24';
      ctx.shadowColor = 'rgba(251, 191, 36, 0.8)';
      ctx.shadowBlur = 14;
      ctx.beginPath();
      ctx.arc(toX(x0), toY(y0), 7.5, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();

    setTelemetry([
      { label: 'x₀', value: x0.toFixed(2) },
      { label: 'f(x₀)', value: Number.isFinite(y0) ? y0.toFixed(3) : '—', tone: 'violet' },
      { label: "f'(x₀)", value: Number.isFinite(slope) ? slope.toFixed(3) : '—', tone: 'emerald' },
    ]);
  }

  // Pointer dragging on Canvas (Pendulum bob or Function x0)
  function getPointerPos(e) {
    const rect = canvas.getBoundingClientRect();
    return { x: e.clientX - rect.left, y: e.clientY - rect.top };
  }

  canvas.addEventListener('pointerdown', e => {
    const pos = getPointerPos(e);
    if (appState.scene === 'pendulum') {
      if (Math.hypot(pos.x - sim.bob.x, pos.y - sim.bob.y) < 36) {
        sim.draggingPendulum = true;
        sim.omega = 0;
        canvas.classList.add('dragging');
        canvas.setPointerCapture(e.pointerId);
      }
    } else if (appState.scene === 'function_plot') {
      sim.draggingX0 = true;
      canvas.classList.add('dragging');
      canvas.setPointerCapture(e.pointerId);
      updateDraggedX0(pos.x);
    }
  });

  function updateDraggedX0(px) {
    const b = sim.plotBounds;
    const t = Math.max(0, Math.min(1, (px - b.left) / Math.max(1, b.right - b.left)));
    const xVal = b.xmin + t * (b.xmax - b.xmin);
    appState.params.x0 = Number(xVal.toFixed(2));
    const slider = controlsList.querySelector('input[data-param-key="x0"]');
    if (slider) {
      slider.value = String(appState.params.x0);
      slider.previousElementSibling.querySelector('output').textContent = appState.params.x0.toFixed(2);
    }
  }

  canvas.addEventListener('pointermove', e => {
    const pos = getPointerPos(e);
    if (sim.draggingPendulum) {
      sim.theta = Math.atan2(pos.x - sim.pivot.x, pos.y - sim.pivot.y);
      sim.omega = 0;
      const deg = Number(((sim.theta * 180) / Math.PI).toFixed(1));
      appState.params.angle_deg = deg;
      const slider = controlsList.querySelector('input[data-param-key="angle_deg"]');
      if (slider) {
        slider.value = String(Math.max(-85, Math.min(85, deg)));
        slider.previousElementSibling.querySelector('output').textContent = `${deg.toFixed(0)} °`;
      }
    } else if (sim.draggingX0) {
      updateDraggedX0(pos.x);
    }
  });

  canvas.addEventListener('pointerup', () => {
    if (sim.draggingPendulum || sim.draggingX0) {
      sim.draggingPendulum = false;
      sim.draggingX0 = false;
      canvas.classList.remove('dragging');
      postInteract('drag_release');
    }
  });

  // Main 60fps animation loop
  let lastTs = performance.now();
  function frame(now) {
    const dt = Math.min(0.04, Math.max(0.001, (now - lastTs) / 1000));
    lastTs = now;
    const rect = canvas.getBoundingClientRect();
    const w = rect.width, h = rect.height;
    ctx.clearRect(0, 0, w, h);
    if (appState.scene !== 'custom_html' && appState.scene !== 'study_board') {
      drawGrid(w, h);
      if (appState.scene === 'pendulum') stepPendulum(dt, w, h);
      else if (appState.scene === 'projectile') stepProjectile(dt, w, h);
      else if (appState.scene === 'wave') stepWave(dt, w, h);
      else if (appState.scene === 'function_plot') stepFunctionPlot(w, h);
    }
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);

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

  function renderNotebookMarkdown(md) {
    const lines = String(md || '').replace(/\r\n/g, '\n').split('\n');
    const out = [];
    let i = 0;
    while (i < lines.length) {
      const ln = lines[i].trim();
      if (!ln) { i++; continue; }
      const h = /^(#{1,3})\s+(.+)$/.exec(ln);
      if (h) {
        out.push(`<h${h[1].length}>${renderInlineMd(h[2])}</h${h[1].length}>`);
        i++; continue;
      }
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
      if (/^[-*]\s+/.test(ln)) {
        const items = [];
        while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) items.push(lines[i++].trim().replace(/^[-*]\s+/, ''));
        out.push('<ul>' + items.map(it => `<li>${renderInlineMd(it)}</li>`).join('') + '</ul>');
        continue;
      }
      out.push(`<p>${renderInlineMd(ln)}</p>`);
      i++;
    }
    return out.join('\n');
  }

  async function refreshNotebookView() {
    try {
      const resp = await fetch('/api/study/notebook', { cache: 'no-store' });
      const data = await resp.json();
      nbPathLabel.textContent = data.path || 'Sổ tay sống tự cập nhật theo thời gian thực';
      nbArticle.innerHTML = renderNotebookMarkdown(data.markdown || '');
    } catch {}
  }

  // UI controls
  document.querySelectorAll('.scene-pills .pill').forEach(btn => {
    btn.addEventListener('click', () => {
      if (btn.dataset.scene === 'notebook_view') {
        notebookMode = true;
        lastAppliedRevision = -1;
        applyState({ ...appState, revision: (appState.revision || 0) + 0.001 });
        return;
      }
      notebookMode = false;
      fetch('/api/demo', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ scene: btn.dataset.scene }),
      }).catch(() => {});
    });
  });

  openNotebookViewBtn?.addEventListener('click', () => {
    notebookMode = true;
    applyState({ ...appState, revision: (appState.revision || 0) + 0.001 });
  });

  nbBackToStudyBtn?.addEventListener('click', () => {
    notebookMode = false;
    applyState({ ...appState, revision: (appState.revision || 0) + 0.001 });
  });

  nbPrintBtn?.addEventListener('click', () => window.print());
  nbDownloadBtn?.addEventListener('click', () => window.open('/api/study/export', '_blank'));

  pauseBtn.addEventListener('click', () => {
    paused = !paused;
    appState.params.paused = paused;
    pauseBtn.textContent = paused ? '▶' : '⏸';
  });

  resetBtn.addEventListener('click', () => resetSimulationState());
  controlsToggle.addEventListener('click', () => controlsDrawer.classList.toggle('collapsed'));
  hintToggle.addEventListener('click', () => { socraticHint.hidden = !socraticHint.hidden; });
  wakeBtn.addEventListener('click', () => {
    fetch('/api/demo', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ scene: appState.scene || 'pendulum' }),
    }).catch(() => {});
  });

  window.addEventListener('keydown', e => {
    if (e.code === 'Space' && !['INPUT', 'TEXTAREA'].includes(document.activeElement?.tagName)) {
      e.preventDefault();
      pauseBtn.click();
    }
  });

  goalSwitcher.querySelectorAll('button').forEach(btn => {
    btn.addEventListener('click', () => {
      fetch('/api/study/goal', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ goal_mode: btn.dataset.goal }),
      }).catch(() => {});
    });
  });

  nextAnchorBtn.addEventListener('click', () => {
    fetch('/api/study/next', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).catch(() => {});
  });

  submitDrillBtn.addEventListener('click', () => {
    const answer = (drillInput.value || '').trim();
    if (!answer) return;
    submitDrillBtn.disabled = true;
    drillFeedback.textContent = 'Worker đang chấm theo thang điểm…';
    fetch('/api/study/drill_answer', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ answer }),
    })
      .finally(() => { submitDrillBtn.disabled = false; });
  });

  exportNotesBtn.addEventListener('click', () => {
    window.open('/api/study/export', '_blank');
  });

  openIngestBtn.addEventListener('click', () => {
    ingestOverlay.hidden = false;
    ingestTopic.focus();
  });

  closeIngestBtn.addEventListener('click', () => {
    ingestOverlay.hidden = true;
  });

  ingestFilePicker.addEventListener('change', async () => {
    uploadedFiles = [];
    const list = Array.from(ingestFilePicker.files || []).slice(0, 8);
    for (const file of list) {
      try {
        const text = await file.text();
        uploadedFiles.push({ name: file.name, content: text.slice(0, 18000) });
      } catch {}
    }
    ingestFileStatus.textContent = uploadedFiles.length
      ? `Đã chọn ${uploadedFiles.length} file: ${uploadedFiles.map(f => f.name).join(', ')}`
      : 'Chưa chọn file thêm';
  });

  ingestForm.addEventListener('submit', async ev => {
    ev.preventDefault();
    const topic = (ingestTopic.value || '').trim();
    const sourcesText = (ingestSources.value || '').trim();
    if (!sourcesText && !uploadedFiles.length) {
      ingestHint.textContent = 'Hãy dán ít nhất 1 URL / đường dẫn file / ghi chú hoặc chọn file từ máy.';
      return;
    }
    ingestSubmitBtn.disabled = true;
    ingestHint.textContent = 'Đang gửi sang Worker tổng hợp đa nguồn…';
    try {
      const resp = await fetch('/api/study/synthesize', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          topic: topic || 'Tổng hợp đa nguồn',
          sources_text: sourcesText,
          files: uploadedFiles,
          goal_mode: ingestGoal.value || 'deep_mastery',
        }),
      });
      if (!resp.ok) throw new Error('failed');
      ingestOverlay.hidden = true;
      uploadedFiles = [];
      ingestFilePicker.value = '';
      ingestFileStatus.textContent = 'Chưa chọn file thêm';
      ingestHint.textContent = 'Worker sẽ đọc nguồn, tự cảnh báo trang bị paywall và nạp báo cáo nén lên Spotlight.';
    } catch {
      ingestHint.textContent = 'Chưa gửi được — kiểm tra server đang chạy.';
    } finally {
      ingestSubmitBtn.disabled = false;
    }
  });

  // Live SSE connection with automatic reconnect + server-restart recovery
  function connectSSE() {
    const es = new EventSource('/api/events');
    es.onopen = () => {
      liveOrb.classList.remove('offline');
      lastAppliedRevision = -1;
      fetch('/api/state', { cache: 'no-store' }).then(r => r.json()).then(applyState).catch(() => {});
    };
    es.addEventListener('state', ev => {
      liveOrb.classList.remove('offline');
      try { applyState(JSON.parse(ev.data)); } catch {}
    });
    es.onerror = () => {
      liveOrb.classList.add('offline');
    };
  }

  fetch('/api/state', { cache: 'no-store' }).then(r => r.json()).then(applyState).catch(() => {});
  connectSSE();
})();
