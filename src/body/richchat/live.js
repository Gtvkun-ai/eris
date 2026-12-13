'use strict';
// Standalone TikTok Live Studio panel (same-origin, token-protected, public-only).
(() => {
  const el = id => document.getElementById(id);
  const set = (id, value) => { const node = el(id); if (node) node.textContent = String(value); };
  let lastRevision = 0, pendingId = '', previousAction = '', started = false;
  let mostRecent = null;
  let lastSeenGiftSig = '';
  const NPC_NAMES = [
    'meo_beo_2k5', 'anh_hung_ban_phim', 'be_na_cute', 'donator_vip',
    'khach_qua_duong', 'fan_cung_eris', 'tra_sua_full_top', 'thanh_spam_99',
    'ca_phe_sua_da', 'hoang_tu_gio', 'banh_mi_sai_gon', 'cu_dem_3h'
  ];
  const GIFT_META = {
    rose: { icon: '🌹', label: 'Rose', big: false },
    finger_heart: { icon: '🫰', label: 'Finger Heart', big: false },
    doughnut: { icon: '🍩', label: 'Doughnut', big: false },
    galaxy: { icon: '🌌', label: 'Galaxy', big: true },
    lion: { icon: '🦁', label: 'Lion', big: true },
    universe: { icon: '🪐', label: 'TikTok Universe', big: true },
  };

  const number = n => Number.isFinite(Number(n)) ? Number(n).toLocaleString('vi-VN') : '0';
  const stamp = x => Number.isFinite(Number(x))
    ? new Date(Number(x) * 1000).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit', second: '2-digit' })
    : '';
  const duration = seconds => {
    const x = Math.max(0, Math.round(Number(seconds) || 0));
    return `${String(Math.floor(x / 3600)).padStart(2, '0')}:${String(Math.floor(x % 3600 / 60)).padStart(2, '0')}:${String(x % 60).padStart(2, '0')}`;
  };
  const notice = (message, type = '') => {
    set('controlMessage', message);
    const node = el('controlMessage');
    if (node) node.className = 'notice' + (type ? ' ' + type : '');
  };

  function showGiftBanner(viewer, giftId, count) {
    const tray = el('giftBannerTray');
    if (!tray) return;
    const key = String(giftId || 'rose').toLowerCase();
    const meta = GIFT_META[key] || { icon: '🎁', label: String(giftId || 'Gift'), big: Number(count) >= 20 };
    const card = document.createElement('div');
    card.className = 'gift-banner' + (meta.big || Number(count) >= 20 ? ' big' : '');
    const ico = document.createElement('span');
    ico.className = 'gb-ico';
    ico.textContent = meta.icon;
    const info = document.createElement('div');
    info.className = 'gb-info';
    const who = document.createElement('div');
    who.className = 'gb-who';
    who.textContent = String(viewer || 'Khán giả').slice(0, 32);
    const what = document.createElement('div');
    what.className = 'gb-what';
    what.textContent = `đã gửi ${meta.label}`;
    info.append(who, what);
    const combo = document.createElement('span');
    combo.className = 'gb-combo';
    combo.textContent = `×${number(count || 1)}`;
    card.append(ico, info, combo);
    tray.append(card);
    while (tray.children.length > 3) tray.firstElementChild.remove();
    window.setTimeout(() => { card.remove(); }, 4200);
  }

  function popHearts(n = 4) {
    const stage = el('heartFloatStage');
    if (!stage) return;
    const icons = ['❤️', '🩷', '💜', '✨'];
    for (let i = 0; i < Math.min(8, n); i++) {
      const h = document.createElement('span');
      h.className = 'heart-pop';
      h.textContent = icons[Math.floor(Math.random() * icons.length)];
      h.style.left = `${Math.floor(Math.random() * 24)}px`;
      h.style.animationDelay = `${i * 0.1}s`;
      stage.append(h);
      window.setTimeout(() => h.remove(), 1600);
    }
  }

  function toggleButtons(state) {
    const enabled = state?.enabled === true, active = state?.active === true;
    const ready = enabled && state?.tts_ready === true && state?.root_available === true;
    const simOff = !active || state.mode !== 'simulator';
    el('startLive').disabled = !ready || active || !state.tiktok_sdk_installed || !!pendingId;
    el('startSimulator').disabled = !ready || active || !!pendingId;
    el('stopLive').disabled = !active || !!pendingId;
    el('emergencyStop').disabled = !active;
    document.querySelectorAll('.scenario').forEach(x => { x.disabled = simOff || !!pendingId; });
    document.querySelectorAll('.gift-card').forEach(x => { x.disabled = simOff || !!pendingId; });
    ['customComment', 'npcViewer', 'npcBurst', 'giftCountSelect', 'npcStreak', 'randomNpc'].forEach(id => {
      const node = el(id);
      if (node) node.disabled = simOff;
    });
    ['npcSubmit', 'quickLike', 'quickFollow'].forEach(id => {
      const node = el(id);
      if (node) node.disabled = simOff || !!pendingId;
    });
  }

  async function send(action, payload = {}) {
    if (pendingId && action !== 'emergency_stop') return;
    const requestId = `${Date.now()}-${Math.floor(Math.random() * 1e9)}`;
    pendingId = requestId;
    toggleButtons(mostRecent || {});
    notice('Đã gửi lệnh, đang chờ Cortex xác nhận…');
    try {
      const res = await fetch('api/live/control', {
        method: 'POST', cache: 'no-store', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action, request_id: requestId, ...payload })
      });
      if (!res.ok) throw Error('Portal không nhận lệnh (' + res.status + ')');
      setTimeout(() => {
        if (pendingId === requestId) {
          pendingId = '';
          notice('Chưa nhận ACK từ Cortex. Kiểm tra app Eris có đang chạy.', 'error');
          toggleButtons(mostRecent || {});
        }
      }, 8000);
    } catch (err) {
      pendingId = '';
      notice(String(err?.message || err), 'error');
      toggleButtons(mostRecent || {});
    }
  }

  const currentViewer = () => (el('npcViewer')?.value || '').trim() || 'npc_viewer';
  const currentBurst = () => Math.max(1, Math.min(50, Number(el('npcBurst')?.value || 1) || 1));

  el('validateLive').addEventListener('click', () => send('validate'));
  el('copyOverlayUrl').addEventListener('click', async () => {
    const url = new URL('live-overlay.html', location.href).href;
    try {
      await navigator.clipboard.writeText(url);
      notice('Đã sao chép URL phụ đề. Dán vào OBS Browser Source (máy này), không chia sẻ URL có token.', 'success');
    } catch (_) {
      notice('Clipboard bị chặn. Mở trang phụ đề và sao chép URL trên thanh địa chỉ.', 'error');
    }
  });
  el('startLive').addEventListener('click', () => send('start_live', { room: el('tiktokRoom').value.trim() }));
  el('startSimulator').addEventListener('click', () => send('start_simulator'));
  el('stopLive').addEventListener('click', () => send('stop'));
  el('emergencyStop').addEventListener('click', () => {
    if (!window.confirm('Dừng phiên live của Eris ngay? Phòng TikTok ngoài ứng dụng có thể vẫn phát qua OBS.')) return;
    send('emergency_stop');
  });

  document.querySelectorAll('.scenario').forEach(btn =>
    btn.addEventListener('click', () => send('simulate', { scenario: btn.dataset.scenario }))
  );

  el('randomNpc')?.addEventListener('click', () => {
    const pick = NPC_NAMES[Math.floor(Math.random() * NPC_NAMES.length)] + '_' + Math.floor(10 + Math.random() * 89);
    if (el('npcViewer')) el('npcViewer').value = pick;
  });

  el('customForm').addEventListener('submit', e => {
    e.preventDefault();
    const comment = el('customComment').value.trim();
    if (!comment) return;
    send('simulate', {
      scenario: 'custom', event_kind: 'comment',
      viewer: currentViewer(), comment, burst: currentBurst()
    });
    el('customComment').value = '';
  });

  el('quickLike')?.addEventListener('click', () => {
    popHearts(6);
    send('simulate', {
      scenario: 'custom', event_kind: 'like',
      viewer: currentViewer(), count: 25, burst: currentBurst()
    });
  });

  el('quickFollow')?.addEventListener('click', () => {
    send('simulate', {
      scenario: 'custom', event_kind: 'follow',
      viewer: currentViewer(), burst: currentBurst()
    });
  });

  document.querySelectorAll('.gift-card').forEach(btn => {
    btn.addEventListener('click', () => {
      const giftId = btn.dataset.gift || 'rose';
      const count = Math.max(1, Math.min(999, Number(el('giftCountSelect')?.value || 1) || 1));
      const streaking = !!el('npcStreak')?.checked;
      const viewer = currentViewer();
      showGiftBanner(viewer, giftId, count);
      send('simulate', {
        scenario: 'custom', event_kind: 'gift',
        viewer, gift_id: giftId, count, burst: currentBurst(), streaking
      });
    });
  });

  function renderChat(events, replies) {
    const container = el('eventFeed');
    container.replaceChildren();
    set('eventCount', `${events.length} sự kiện gần nhất`);
    if (!events.length && !replies.length) {
      const p = document.createElement('p');
      p.className = 'empty';
      p.textContent = 'Phòng đang yên ắng. Bật Simulator rồi nhắn thử hoặc bấm thả quà bên dưới…';
      container.append(p);
      return;
    }

    let totalHearts = 0;
    let latestGift = null;
    for (const e of events) {
      const row = document.createElement('div');
      const time = document.createElement('span');
      time.className = 'chat-time';
      time.textContent = stamp(e.time);

      if (e.kind === 'comment') {
        row.className = 'chat-line';
        const badge = document.createElement('span');
        badge.className = 'badge npc';
        badge.textContent = String(e.viewer || 'Khán giả').slice(0, 32);
        const text = document.createTextNode(String(e.text || '').slice(0, 180));
        row.append(time, badge, text);
      } else if (e.kind === 'gift') {
        latestGift = e;
        const meta = GIFT_META[String(e.gift || '').toLowerCase()] || { icon: '🎁', label: String(e.gift || 'Gift') };
        row.className = 'chat-line gift';
        const badge = document.createElement('span');
        badge.className = 'badge gift';
        badge.textContent = `${meta.icon} QUÀ`;
        const text = document.createTextNode(`${String(e.viewer || 'Khán giả').slice(0, 32)} đã tặng ${meta.label} × ${number(e.count)}`);
        row.append(time, badge, text);
      } else if (e.kind === 'like') {
        totalHearts += Number(e.count || 1);
        row.className = 'chat-line meta';
        row.textContent = `❤️ ${String(e.viewer || 'Khán giả').slice(0, 32)} đã thả ${number(e.count)} tim`;
        row.prepend(time);
      } else {
        row.className = 'chat-line meta';
        row.textContent = `+ ${String(e.viewer || 'Khán giả').slice(0, 32)} đã follow chủ phòng`;
        row.prepend(time);
      }
      container.append(row);
    }

    for (const r of replies) {
      const row = document.createElement('div');
      row.className = 'chat-line eris';
      const badge = document.createElement('span');
      badge.className = 'badge host';
      badge.textContent = 'ERIS · CHỦ PHÒNG';
      row.append(badge, document.createTextNode(String(r.text || '').slice(0, 260)));
      container.append(row);
    }

    set('ttHearts', `❤️ ${number(totalHearts)}`);
    if (latestGift) {
      const sig = `${latestGift.viewer}|${latestGift.gift}|${latestGift.count}|${latestGift.time}`;
      if (lastSeenGiftSig && sig !== lastSeenGiftSig) {
        showGiftBanner(latestGift.viewer, latestGift.gift, latestGift.count);
      }
      lastSeenGiftSig = sig;
    }
    container.scrollTop = container.scrollHeight;
  }

  function renderLearning(state) {
    set('learningStatus', state.learning_enabled ? 'Opt-in · On' : 'Off');
    const list = el('learningSessions');
    list.replaceChildren();
    const sessions = Array.isArray(state.learning_summary) ? state.learning_summary : [];
    set('learningDescription', state.learning_enabled
      ? 'Chỉ lưu thống kê tổng hợp sau buổi live. Không lưu comment hay tên khán giả.'
      : 'Chưa lưu bền vững. Bật ERIS_LIVE_LEARNING_ENABLED=1 nếu muốn lưu thống kê tổng hợp.');
    if (!sessions.length) {
      const p = document.createElement('p');
      p.className = 'empty';
      p.textContent = 'Chưa có buổi live đã chốt hoặc chưa bật lưu.';
      list.append(p);
      return;
    }
    for (const s of [...sessions].reverse()) {
      const row = document.createElement('div');
      row.textContent = `${s.date || 'N/A'} · ${duration(s.duration_s)} · ${number(s.batches)} batch · ${number(s.root_attempts)} lượt Root · ${number(s.no_reply)} lần im lặng`;
      list.append(row);
    }
  }

  const check = (id, yes) => {
    const target = el(id);
    if (!target) return;
    target.className = 'check ' + (yes ? 'ok' : 'fail');
    target.textContent = yes ? '✓' : '○';
  };

  function render(state) {
    mostRecent = state;
    set('hostConnection', 'Cortex đang phản hồi');
    el('hostDot')?.classList.add('connected');
    const mode = state.active
      ? (state.mode === 'simulator' ? 'Simulator LIVE' : state.mode === 'tiktok' ? 'TikTok LIVE' : 'Đang khởi động')
      : 'Offline';
    set('modeChip', mode);
    set('connectionChip', state.connection || 'disconnected');
    set('stageUptime', duration(state.uptime_s));
    set('ttRoomName', state.room ? `@${String(state.room).replace(/^@/, '')}` : '@eris_live');
    const liveBadge = el('liveDotBadge');
    if (liveBadge) {
      liveBadge.textContent = state.active ? 'LIVE' : 'OFF';
      liveBadge.className = 'live-pill' + (state.active ? ' on' : '');
    }
    const events = Array.isArray(state.events) ? state.events : [];
    const replies = Array.isArray(state.public_replies) ? state.public_replies : [];
    const uniqueViewers = new Set(events.map(e => e.viewer).filter(Boolean)).size;
    set('ttViewers', `👁 ${state.active ? Math.max(1, uniqueViewers) : 0}`);

    set('stageLabel', state.active
      ? (state.mode === 'tiktok' ? (state.connection === 'connected' ? 'Đang phát trực tiếp TikTok' : 'Đang kết nối TikTok…') : 'Phòng Demo TikTok Live đang mở')
      : 'Chưa bắt đầu phiên live');
    const error = state.blocked_reason || (state.enabled === false ? 'ERIS_LIVE_ENABLED=1 chưa bật' : '');
    set('stageDescription', error || (state.active
      ? 'Đóng vai NPC nhắn tin hoặc bấm thả quà bên dưới — Eris sẽ tự nghe, phản hồi bằng giọng nói và hiện phụ đề ở đây.'
      : 'Bấm "◈ Bật Simulator" ở cột phải để bắt đầu demo phòng TikTok Live.'));

    set('rootBadge', state.root_available ? 'Root · Ready' : 'Root · Unavailable');
    set('voiceBadge', state.tts_ready ? 'Voice · VI' : 'Voice · Cần đổi VI');
    set('privacyBadge', state.privacy === 'public_live_isolated' ? 'Private Memory · Isolated' : 'Privacy · Unknown');

    const capWrap = el('erisLiveCaption');
    if (capWrap) {
      const speaking = state.active && state.audio_speaking && Boolean(state.caption);
      capWrap.classList.toggle('hidden', !speaking);
      if (speaking) set('erisCaptionText', state.caption);
    }

    set('metricAccepted', number(state.accepted));
    set('metricBatches', number(state.batches));
    set('metricRoot', number(state.root_attempts));
    set('metricDelivery', number(state.audio_delivered));
    set('metricSilence', number(state.no_reply));
    set('metricDropped', number((state.expired || 0) + (state.overflow || 0) + (state.duplicate || 0) + (state.stale || 0)));
    set('queueStatus', number(state.queue_depth));
    set('providerStatus', state.connection || 'disconnected');
    set('ttsStatus', (state.tts_language || 'unknown') + (state.tts_ready ? ' · OK' : ' · Blocked'));
    set('privacyStatus', state.privacy || 'unknown');

    check('checkKernel', state.root_available);
    check('checkLanguage', state.tts_ready);
    check('checkSDK', state.tiktok_sdk_installed);
    check('checkSession', state.active);

    renderChat(events, replies);
    renderLearning(state);

    if (state.validation) {
      set('validationResult', `Offline: ${state.validation.passed}/${state.validation.total} checks · ${state.validation.scope}`);
    }
    const ack = state.last_action;
    if (ack && ack.request_id && ack.request_id !== previousAction && ack.action !== 'status') {
      previousAction = ack.request_id;
      if (ack.request_id === pendingId) pendingId = '';
      notice(
        ack.ok
          ? `Cortex xác nhận: ${ack.status || ack.action}${ack.accepted_events !== undefined ? ' · ' + ack.accepted_events + ' events' : ''}`
          : `Lệnh thất bại: ${ack.reason || 'unknown'}`,
        ack.ok ? 'success' : 'error'
      );
    }
    toggleButtons(state);
  }

  async function poll() {
    try {
      const res = await fetch('api/live/state', { cache: 'no-store', credentials: 'same-origin' });
      if (!res.ok) throw Error(`HTTP ${res.status}`);
      const state = await res.json();
      if (!state || typeof state !== 'object') throw Error('invalid state');
      if (state.status_version !== 1) throw Error('waiting for Cortex');
      if (Number(state.server_time || 0) < lastRevision) return;
      lastRevision = Number(state.server_time || 0);
      if (Date.now() / 1000 - lastRevision > 8) throw Error('Cortex status is stale');
      render(state);
    } catch (_) {
      el('hostDot')?.classList.remove('connected');
      set('hostConnection', 'Chưa nhận Cortex');
      set('connectionChip', 'Mất kết nối');
      if (!started) notice('Mở Eris bằng run_live_simulator.bat để sử dụng panel.', 'error');
    }
    started = true;
  }

  poll();
  window.setInterval(poll, 1000);
})();
