# -*- coding: utf-8 -*-
"""Eris · Standalone TikTok Live Simulator & NPC Emulator App.

Mở 1 khung cửa sổ máy tính (Native Desktop Window) độc lập để test live:
- Đóng vai NPC nhắn tùm bậy, thả quà (Rose, Galaxy, Lion...), thả tim, follow
- Thử nghiệm 20 NPC spam cùng lúc
- Tách biệt 100% với chat chính (RAM-only, cấm truy cập memory/diary)
- Giao tiếp với Eris Cortex qua loopback UDP 4243/4242
"""
from __future__ import annotations

import json
import os
import random
import socket
import sys
import threading
import time
import tkinter as tk
from tkinter import font, ttk
from typing import Any

NPC_NAMES = [
    'meo_beo_2k5', 'anh_hung_ban_phim', 'be_na_cute', 'donator_vip',
    'khach_qua_duong', 'fan_cung_eris', 'tra_sua_full_top', 'thanh_spam_99',
    'ca_phe_sua_da', 'hoang_tu_gio', 'banh_mi_sai_gon', 'cu_dem_3h',
    'chuyen_gia_cà_khia', 'nguoi_di_ngang', 'gai_anime_fan', 'top1_donate'
]

GIFT_ITEMS = [
    ('rose', '🌹 Rose', '1 xu', 1),
    ('finger_heart', '🫰 Heart', '5 xu', 5),
    ('doughnut', '🍩 Donut', '30 xu', 30),
    ('galaxy', '🌌 Galaxy', '1.000 xu', 1000),
    ('lion', '🦁 Lion', '30.000 xu', 30000),
    ('universe', '🪐 Universe', '45.000 xu', 45000),
]


class LiveEmulatorApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Eris · TikTok Live Simulator (Cửa sổ Test Độc Lập)")
        self.root.geometry("860x860")
        self.root.minsize(760, 720)
        self.root.configure(bg="#0c0f17")

        self.last_status_time = 0.0
        self.is_connected = False
        self.current_state: dict[str, Any] = {}
        self.seen_event_sigs: set[str] = set()

        # UDP Socket loopback
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(('127.0.0.1', 0))
        self.local_port = self.sock.getsockname()[1]
        self.cortex_port = 4243

        self._build_ui()

        # Background listener thread
        self.running = True
        self.listener_thread = threading.Thread(target=self._udp_listen_loop, daemon=True)
        self.listener_thread.start()

        # Heartbeat timer
        self.root.after(200, self._poll_tick)

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _build_ui(self) -> None:
        style = ttk.Style()
        style.theme_use('clam')
        style.configure('.', background="#0c0f17", foreground="#eef2fb")

        # ── 1. HEADER BAR ──
        header_frame = tk.Frame(self.root, bg="#131826", pady=8, padx=12, highlightthickness=1, highlightbackground="#222b3d")
        header_frame.pack(fill=tk.X, padx=10, pady=(10, 6))

        title_box = tk.Frame(header_frame, bg="#131826")
        title_box.pack(side=tk.LEFT)

        tk.Label(title_box, text="ERIS TIKTOK LIVE SIMULATOR", font=("Segoe UI", 9, "bold"), fg="#fe2c55", bg="#131826").pack(anchor="w")
        tk.Label(title_box, text="Phòng Thử Nghiệm Live Riêng Biệt (Không Đụng Chat Gốc)", font=("Segoe UI", 12, "bold"), fg="#ffffff", bg="#131826").pack(anchor="w")

        status_box = tk.Frame(header_frame, bg="#131826")
        status_box.pack(side=tk.RIGHT)

        self.lbl_cortex_dot = tk.Label(status_box, text="●", font=("Segoe UI", 14), fg="#7a8499", bg="#131826")
        self.lbl_cortex_dot.pack(side=tk.LEFT, padx=(0, 4))
        self.lbl_cortex = tk.Label(status_box, text="Đang dò Cortex...", font=("Segoe UI", 10), fg="#a0abbd", bg="#131826")
        self.lbl_cortex.pack(side=tk.LEFT, padx=(0, 10))

        self.lbl_mode_pill = tk.Label(status_box, text="OFFLINE", font=("Segoe UI", 9, "bold"), fg="#ffffff", bg="#323846", padx=8, pady=2)
        self.lbl_mode_pill.pack(side=tk.LEFT)

        # ── 2. LIVE CONTROL BAR ──
        ctrl_bar = tk.Frame(self.root, bg="#161c2a", pady=8, padx=12, highlightthickness=1, highlightbackground="#263147")
        ctrl_bar.pack(fill=tk.X, padx=10, pady=4)

        self.btn_start = tk.Button(ctrl_bar, text="▶ BẬT SIMULATOR LIVE", font=("Segoe UI", 10, "bold"), bg="#fe2c55", fg="#ffffff", activebackground="#ff486d", activeforeground="#ffffff", relief=tk.FLAT, padx=12, pady=4, cursor="hand2", command=self.action_start_simulator)
        self.btn_start.pack(side=tk.LEFT, padx=4)

        self.btn_tts_ja = tk.Button(ctrl_bar, text="🌸 Giọng JP (Anime)", font=("Segoe UI", 9, "bold"), bg="#be185d", fg="#ffffff", activebackground="#db2777", activeforeground="#ffffff", relief=tk.FLAT, padx=8, pady=4, cursor="hand2", command=self.action_switch_tts_ja)
        self.btn_tts_ja.pack(side=tk.LEFT, padx=3)

        self.btn_tts_vi = tk.Button(ctrl_bar, text="🇻🇳 Giọng VI", font=("Segoe UI", 9, "bold"), bg="#1e293b", fg="#cbd5e1", activebackground="#334155", activeforeground="#ffffff", relief=tk.FLAT, padx=8, pady=4, cursor="hand2", command=self.action_switch_tts_vi)
        self.btn_tts_vi.pack(side=tk.LEFT, padx=3)

        self.btn_stop = tk.Button(ctrl_bar, text="⏹ DỪNG LIVE", font=("Segoe UI", 10, "bold"), bg="#2d3548", fg="#dce3f2", activebackground="#3d4760", activeforeground="#ffffff", relief=tk.FLAT, padx=12, pady=4, cursor="hand2", command=self.action_stop_live, state=tk.DISABLED)
        self.btn_stop.pack(side=tk.LEFT, padx=4)

        self.btn_chaos = tk.Button(ctrl_bar, text="⚡ 20 NPC LOẠN (STRESS TEST)", font=("Segoe UI", 10, "bold"), bg="#8b5cf6", fg="#ffffff", activebackground="#a78bfa", activeforeground="#ffffff", relief=tk.FLAT, padx=12, pady=4, cursor="hand2", command=self.action_chaos, state=tk.DISABLED)
        self.btn_chaos.pack(side=tk.LEFT, padx=4)

        self.btn_layout_guide = tk.Button(ctrl_bar, text="📱 Bố Cục OBS Dọc (9:16)", font=("Segoe UI", 9, "bold"), bg="#0284c7", fg="#ffffff", activebackground="#38bdf8", activeforeground="#ffffff", relief=tk.FLAT, padx=10, pady=4, cursor="hand2", command=self.action_show_layout_guide)
        self.btn_layout_guide.pack(side=tk.LEFT, padx=4)

        # Stats info in control bar
        self.lbl_stats = tk.Label(ctrl_bar, text="Uptime: 00:00:00 | Queue: 0 | Đã phát: 0", font=("Segoe UI", 9), fg="#93a0b8", bg="#161c2a")
        self.lbl_stats.pack(side=tk.RIGHT, padx=4)

        # ── 3. LIVE STAGE & CHAT DISPLAY (TIKTOK STYLE) ──
        stage_frame = tk.Frame(self.root, bg="#0d111a", highlightthickness=1, highlightbackground="#222b3d")
        stage_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=4)

        # Stage top banner (Gift pop & Speaking caption)
        banner_box = tk.Frame(stage_frame, bg="#111624", pady=6, padx=10)
        banner_box.pack(fill=tk.X)

        self.lbl_gift_banner = tk.Label(banner_box, text="🎁 Chưa có quà tặng nào", font=("Segoe UI", 10, "bold"), fg="#ffd166", bg="#111624", anchor="w")
        self.lbl_gift_banner.pack(fill=tk.X)

        self.lbl_speaking_caption = tk.Label(banner_box, text="🎙 Eris: (Sẵn sàng phản hồi)", font=("Segoe UI", 10, "italic"), fg="#25f4ee", bg="#111624", anchor="w")
        self.lbl_speaking_caption.pack(fill=tk.X, pady=(3, 0))

        # Live chat scrolled list
        chat_box_frame = tk.Frame(stage_frame, bg="#0d111a")
        chat_box_frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=6)

        self.chat_list = tk.Text(chat_box_frame, bg="#090c14", fg="#dce4f5", font=("Consolas", 10), insertbackground="#ffffff", selectbackground="#303b54", relief=tk.FLAT, wrap=tk.WORD, height=12)
        scrollbar = tk.Scrollbar(chat_box_frame, command=self.chat_list.yview, bg="#151b28", troughcolor="#090c14", relief=tk.FLAT)
        self.chat_list.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.chat_list.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.chat_list.tag_configure("npc", foreground="#60a5fa", font=("Consolas", 10, "bold"))
        self.chat_list.tag_configure("gift", foreground="#f43f5e", font=("Consolas", 10, "bold"))
        self.chat_list.tag_configure("eris", foreground="#c084fc", font=("Consolas", 10, "bold"))
        self.chat_list.tag_configure("like", foreground="#fb7185")
        self.chat_list.tag_configure("follow", foreground="#34d399")
        self.chat_list.tag_configure("time", foreground="#64748b", font=("Consolas", 9))
        self.chat_list.tag_configure("sys", foreground="#94a3b8", font=("Consolas", 9, "italic"))

        self._log_chat("Hệ thống", "Live Simulator đã mở. Bấm [▶ BẬT SIMULATOR LIVE] để mở phòng demo.", "sys")

        # ── 4. NPC INTERACTION DOCK (ĐÓNG VAI NPC TÙM BẬY) ──
        npc_dock = tk.LabelFrame(self.root, text=" 🎭 ĐÓNG VAI NPC TƯƠNG TÁC (TÙM BẬY, THẢ QUÀ, SPAM) ", font=("Segoe UI", 9, "bold"), fg="#cbd5e1", bg="#141a29", padx=10, pady=8, highlightthickness=1, highlightbackground="#273248")
        npc_dock.pack(fill=tk.X, padx=10, pady=(4, 10))

        # Row 1: Identity & Burst
        r1 = tk.Frame(npc_dock, bg="#141a29")
        r1.pack(fill=tk.X, pady=(0, 6))

        tk.Label(r1, text="Tên NPC:", font=("Segoe UI", 9, "bold"), fg="#94a3b8", bg="#141a29").pack(side=tk.LEFT, padx=(0, 4))
        self.entry_npc = tk.Entry(r1, font=("Segoe UI", 10), bg="#0a0d17", fg="#ffffff", insertbackground="#ffffff", relief=tk.FLAT, width=18)
        self.entry_npc.insert(0, "meo_beo_2k5")
        self.entry_npc.pack(side=tk.LEFT, padx=(0, 4))

        tk.Button(r1, text="🎲 Random", font=("Segoe UI", 9), bg="#28324a", fg="#e2e8f0", relief=tk.FLAT, padx=6, pady=1, command=self.action_random_npc).pack(side=tk.LEFT, padx=(0, 14))

        tk.Label(r1, text="Số NPC gửi cùng lúc:", font=("Segoe UI", 9, "bold"), fg="#94a3b8", bg="#141a29").pack(side=tk.LEFT, padx=(0, 4))
        self.var_burst = tk.StringVar(value="1")
        burst_menu = ttk.Combobox(r1, textvariable=self.var_burst, values=["1", "5", "20", "50"], width=6, state="readonly")
        burst_menu.pack(side=tk.LEFT)

        tk.Button(r1, text="❤️ Thả 25 Tim", font=("Segoe UI", 9, "bold"), bg="#be123c", fg="#ffffff", activebackground="#e11d48", relief=tk.FLAT, padx=8, pady=2, command=self.action_like).pack(side=tk.RIGHT, padx=4)
        tk.Button(r1, text="➕ Follow", font=("Segoe UI", 9, "bold"), bg="#0f766e", fg="#ffffff", activebackground="#14b8a6", relief=tk.FLAT, padx=8, pady=2, command=self.action_follow).pack(side=tk.RIGHT, padx=4)

        # Row 2: Chat bar
        r2 = tk.Frame(npc_dock, bg="#141a29")
        r2.pack(fill=tk.X, pady=(0, 8))

        self.entry_comment = tk.Entry(r2, font=("Segoe UI", 11), bg="#0a0d17", fg="#ffffff", insertbackground="#ffffff", relief=tk.FLAT)
        self.entry_comment.insert(0, "Chào Eris nha, hôm nay múa bài gì thế?")
        self.entry_comment.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        self.entry_comment.bind("<Return>", lambda e: self.action_send_comment())

        # Row 2.5: Gợi ý bình luận chill (Quick Chill Chips)
        r_chips = tk.Frame(npc_dock, bg="#141a29")
        r_chips.pack(fill=tk.X, pady=(0, 6))
        tk.Label(r_chips, text="💡 Gợi ý chill:", font=("Segoe UI", 8), fg="#94a3b8", bg="#141a29").pack(side=tk.LEFT, padx=(0, 4))
        
        chill_chips = [
            ("🍵 Uống trà", "Eris vừa uống trà vừa live à, ngồi chill ghê"),
            ("🌙 Lười ngủ", "Đêm rồi lười ngủ ghê... Eris thức khuya thế"),
            ("🎧 Nhạc nền", "Bật live Eris để một góc làm nhạc nền làm việc nha"),
            ("☕ Mệt mỏi", "Hôm nay đi làm mệt quá, vào phòng Eris ngồi nghỉ tí"),
        ]
        for label, chip_text in chill_chips:
            b = tk.Button(r_chips, text=label, font=("Segoe UI", 8), bg="#1e293b", fg="#cbd5e1", activebackground="#334155", relief=tk.FLAT, padx=6, pady=1, cursor="hand2", command=lambda t=chip_text: self._send_quick_chip(t))
            b.pack(side=tk.LEFT, padx=2)

        # Row 3: Gift Tray
        r3 = tk.Frame(npc_dock, bg="#141a29")
        r3.pack(fill=tk.X)

        gift_controls_frame = tk.Frame(r3, bg="#141a29")
        gift_controls_frame.pack(fill=tk.X, pady=(0, 4))

        tk.Label(gift_controls_frame, text="🎁 KHAY QUÀ TIKTOK (BẤM LÀ THẢ NGAY):", font=("Segoe UI", 9, "bold"), fg="#f59e0b", bg="#141a29").pack(side=tk.LEFT)

        self.var_streak = tk.BooleanVar(value=True)
        tk.Checkbutton(gift_controls_frame, text="Mô phỏng Streak", variable=self.var_streak, bg="#141a29", fg="#cbd5e1", selectcolor="#0a0d17", activebackground="#141a29", activeforeground="#ffffff").pack(side=tk.RIGHT)

        self.var_gift_count = tk.StringVar(value="10")
        tk.Label(gift_controls_frame, text="Số lượng:", font=("Segoe UI", 9), fg="#94a3b8", bg="#141a29").pack(side=tk.RIGHT, padx=(8, 2))
        combo_count = ttk.Combobox(gift_controls_frame, textvariable=self.var_gift_count, values=["1", "5", "10", "50", "99", "520"], width=5, state="readonly")
        combo_count.pack(side=tk.RIGHT)

        # Gift buttons grid
        grid_frame = tk.Frame(r3, bg="#141a29")
        grid_frame.pack(fill=tk.X)

        for i, (g_id, g_name, g_cost, _) in enumerate(GIFT_ITEMS):
            btn = tk.Button(
                grid_frame,
                text=f"{g_name}\n({g_cost})",
                font=("Segoe UI", 9, "bold"),
                bg="#1f2738", fg="#f1f5f9", activebackground="#334155", activeforeground="#ffffff",
                relief=tk.FLAT, padx=8, pady=4, cursor="hand2",
                command=lambda gid=g_id: self.action_send_gift(gid)
            )
            btn.grid(row=0, column=i, sticky="nsew", padx=3)
            grid_frame.columnconfigure(i, weight=1)

    def _on_close(self) -> None:
        self.running = False
        try:
            self.sock.close()
        except Exception:
            pass
        self.root.destroy()

    def _send_command(self, action: str, **kwargs: Any) -> None:
        payload = {
            "type": "live_control",
            "action": action,
            "request_id": f"gui-{int(time.time()*1000)}-{random.randint(100, 999)}",
            "listener_port": self.local_port,
            "reply_port": self.local_port,
            **kwargs,
        }
        try:
            raw = json.dumps(payload, ensure_ascii=False).encode('utf-8')
            self.sock.sendto(raw, ('127.0.0.1', self.cortex_port))
        except Exception as exc:
            self._log_chat("Lỗi", f"Không gửi được tới Cortex (port {self.cortex_port}): {exc}", "sys")

    def _udp_listen_loop(self) -> None:
        while self.running:
            try:
                data, _ = self.sock.recvfrom(32768)
                if not data:
                    continue
                packet = json.loads(data.decode('utf-8'))
                if packet.get('type') == 'live_studio_status':
                    payload = packet.get('payload', {})
                    self.root.after(0, self._apply_status, payload)
            except Exception:
                pass

    def _poll_tick(self) -> None:
        # Request status from Cortex every 1.2 seconds
        self._send_command("status")
        now = time.time()
        if now - self.last_status_time > 3.0:
            self._set_connection_status(False)
        self.root.after(1200, self._poll_tick)

    def _set_connection_status(self, connected: bool) -> None:
        self.is_connected = connected
        if connected:
            self.lbl_cortex_dot.config(fg="#10b981")
            self.lbl_cortex.config(text="Cortex Đang Kết Nối", fg="#34d399")
        else:
            self.lbl_cortex_dot.config(fg="#ef4444")
            self.lbl_cortex.config(text="Chưa Thấy Cortex (Chạy Eris trước)", fg="#f87171")

    def _apply_status(self, status: dict[str, Any]) -> None:
        self.last_status_time = time.time()
        self._set_connection_status(True)
        self.current_state = status

        active = status.get('active', False)
        mode = status.get('mode', 'offline')

        if active:
            self.lbl_mode_pill.config(text="● SIMULATOR LIVE ĐANG BẬT", bg="#15803d", fg="#ffffff")
            self.btn_start.config(state=tk.DISABLED, bg="#334155")
            self.btn_stop.config(state=tk.NORMAL, bg="#be123c", fg="#ffffff")
            self.btn_chaos.config(state=tk.NORMAL, bg="#8b5cf6")
        else:
            self.lbl_mode_pill.config(text="OFFLINE", bg="#323846", fg="#94a3b8")
            self.btn_start.config(state=tk.NORMAL, bg="#fe2c55")
            self.btn_stop.config(state=tk.DISABLED, bg="#2d3548", fg="#64748b")
            self.btn_chaos.config(state=tk.DISABLED, bg="#3b2b5c")

        uptime = int(status.get('uptime_s', 0))
        h, m, s = uptime // 3600, (uptime % 3600) // 60, uptime % 60
        uptime_str = f"{h:02d}:{m:02d}:{s:02d}"
        q_depth = status.get('queue_depth', 0)
        delivered = status.get('audio_delivered', 0)
        tts_lang = (status.get('tts_language', 'ja') or 'ja').lower()

        if tts_lang == 'ja':
            self.lbl_stats.config(text=f"Uptime: {uptime_str} | Queue: {q_depth} | Audio: {delivered} | Giọng: JP Anime 🌸")
            self.btn_tts_ja.config(bg="#be185d", fg="#ffffff")
            self.btn_tts_vi.config(bg="#1e293b", fg="#94a3b8")
        else:
            self.lbl_stats.config(text=f"Uptime: {uptime_str} | Queue: {q_depth} | Audio: {delivered} | Giọng: Tiếng Việt 🇻🇳")
            self.btn_tts_ja.config(bg="#1e293b", fg="#94a3b8")
            self.btn_tts_vi.config(bg="#059669", fg="#ffffff")

        # Log any Cortex action errors
        last_action = status.get('last_action')
        if last_action and isinstance(last_action, dict):
            req_id = str(last_action.get('request_id', ''))
            ok = last_action.get('ok', True)
            action = str(last_action.get('action', ''))
            reason = str(last_action.get('reason', ''))
            if not ok and req_id:
                sig = f"err|{req_id}|{reason}"
                if sig not in self.seen_event_sigs:
                    self.seen_event_sigs.add(sig)
                    self._log_chat("Lỗi Cortex", f"Lệnh [{action}] thất bại: {reason}", "sys")

        # Speaking Caption
        speaking = status.get('audio_speaking', False)
        caption = status.get('caption', '')
        if speaking and caption:
            self.lbl_speaking_caption.config(text=f"🎙 ERIS ĐANG NÓI: \"{caption}\"", fg="#25f4ee")
        else:
            self.lbl_speaking_caption.config(text="🎙 Eris: (Sẵn sàng phản hồi)", fg="#64748b")

        # Events list processing
        events = status.get('events', [])
        for e in events:
            time_val = e.get('time', 0)
            sig = f"{e.get('kind')}|{e.get('viewer')}|{e.get('text')}|{e.get('gift')}|{e.get('count')}|{time_val}"
            if sig not in self.seen_event_sigs:
                self.seen_event_sigs.add(sig)
                kind = e.get('kind')
                viewer = e.get('viewer', 'Khán giả')
                if kind == 'comment':
                    self._log_chat(viewer, e.get('text', ''), "npc")
                elif kind == 'gift':
                    gift_id = e.get('gift', '')
                    count = e.get('count', 1)
                    self._log_chat(viewer, f"đã tặng {gift_id.upper()} × {count}!", "gift")
                    self.lbl_gift_banner.config(text=f"🎁 [GIFT] {viewer} đã tặng {gift_id.upper()} × {count}!", fg="#f43f5e")
                elif kind == 'like':
                    self._log_chat(viewer, f"đã thả {e.get('count', 1)} tim ❤️", "like")
                elif kind == 'follow':
                    self._log_chat(viewer, "đã follow chủ phòng ➕", "follow")

        # Public replies from Eris
        replies = status.get('public_replies', [])
        for r in replies:
            rid = r.get('id', '')
            text = r.get('text', '')
            sig = f"eris_reply|{rid}|{text}"
            if sig not in self.seen_event_sigs:
                self.seen_event_sigs.add(sig)
                self._log_chat("ERIS (Chủ phòng)", text, "eris")

    def _log_chat(self, sender: str, text: str, tag: str) -> None:
        t_str = time.strftime("%H:%M:%S")
        self.chat_list.insert(tk.END, f"[{t_str}] ", "time")
        if tag == "sys":
            self.chat_list.insert(tk.END, f"{sender}: {text}\n", "sys")
        elif tag == "eris":
            self.chat_list.insert(tk.END, f"👑 {sender}: ", "eris")
            self.chat_list.insert(tk.END, f"{text}\n")
        elif tag == "gift":
            self.chat_list.insert(tk.END, f"🎁 {sender}: ", "gift")
            self.chat_list.insert(tk.END, f"{text}\n")
        elif tag == "like":
            self.chat_list.insert(tk.END, f"❤️ {sender} ", "like")
            self.chat_list.insert(tk.END, f"{text}\n")
        elif tag == "follow":
            self.chat_list.insert(tk.END, f"➕ {sender} ", "follow")
            self.chat_list.insert(tk.END, f"{text}\n")
        else:
            self.chat_list.insert(tk.END, f"💬 {sender}: ", "npc")
            self.chat_list.insert(tk.END, f"{text}\n")
        self.chat_list.see(tk.END)

    # ── ACTION HANDLERS ──
    def action_start_simulator(self) -> None:
        self._send_command("enable_live")
        self._send_command("start_simulator")
        self._log_chat("Hệ thống", "Đang gửi lệnh [Bật Simulator Live] tới Cortex...", "sys")

    def action_switch_tts_ja(self) -> None:
        self._send_command("switch_tts_ja")
        self._log_chat("Hệ thống", "Đã gửi lệnh đổi sang Giọng Tiếng Nhật (JP Anime)...", "sys")

    def action_switch_tts_vi(self) -> None:
        self._send_command("switch_tts_vi")
        self._log_chat("Hệ thống", "Đã gửi lệnh đổi sang Giọng Tiếng Việt (VI)...", "sys")

    def action_stop_live(self) -> None:
        self._send_command("stop")
        self._log_chat("Hệ thống", "Đang gửi lệnh [Dừng Live] tới Cortex...", "sys")

    def action_random_npc(self) -> None:
        pick = random.choice(NPC_NAMES) + f"_{random.randint(10, 99)}"
        self.entry_npc.delete(0, tk.END)
        self.entry_npc.insert(0, pick)

    def action_send_comment(self) -> None:
        text = self.entry_comment.get().strip()
        if not text:
            return
        viewer = self.entry_npc.get().strip() or "npc_viewer"
        burst = int(self.var_burst.get() or "1")
        self._send_command("simulate", scenario="custom", event_kind="comment", viewer=viewer, comment=text, burst=burst)
        self.entry_comment.delete(0, tk.END)

    def _send_quick_chip(self, text: str) -> None:
        self.entry_comment.delete(0, tk.END)
        self.entry_comment.insert(0, text)
        self.action_send_comment()

    def action_like(self) -> None:
        viewer = self.entry_npc.get().strip() or "npc_viewer"
        burst = int(self.var_burst.get() or "1")
        self._send_command("simulate", scenario="custom", event_kind="like", viewer=viewer, count=25, burst=burst)

    def action_follow(self) -> None:
        viewer = self.entry_npc.get().strip() or "npc_viewer"
        burst = int(self.var_burst.get() or "1")
        self._send_command("simulate", scenario="custom", event_kind="follow", viewer=viewer, burst=burst)

    def action_send_gift(self, gift_id: str) -> None:
        viewer = self.entry_npc.get().strip() or "npc_viewer"
        count = int(self.var_gift_count.get() or "10")
        burst = int(self.var_burst.get() or "1")
        streaking = self.var_streak.get()
        self._send_command("simulate", scenario="custom", event_kind="gift", viewer=viewer, gift_id=gift_id, count=count, burst=burst, streaking=streaking)

    def action_chaos(self) -> None:
        self._send_command("simulate", scenario="chaos")
        self._log_chat("Hệ thống", "Đã bắn kịch bản ⚡ 20 NPC LOẠN (20 comment + 2 gift + like + follow)!", "sys")

    def action_show_layout_guide(self) -> None:
        win = tk.Toplevel(self.root)
        win.title("Hướng Dẫn Canh Bố Cục OBS / TikTok Live Studio Dọc (9:16)")
        win.geometry("640x700")
        win.configure(bg="#0c0f17")
        win.transient(self.root)

        head = tk.Label(win, text="📱 BỐ CỤC CHUẨN TIKTOK LIVE DỌC (1080 x 1920)", font=("Segoe UI", 12, "bold"), fg="#38bdf8", bg="#0c0f17", pady=12)
        head.pack(fill=tk.X)

        txt_frame = tk.Frame(win, bg="#111624", padx=14, pady=12, highlightthickness=1, highlightbackground="#222b3d")
        txt_frame.pack(fill=tk.BOTH, expand=True, padx=14, pady=8)

        guide_content = (
            "┌────────────────────────────────────────────────────────┐  0px (Top)\n"
            "│  [TOP BAR TIKTOK] Tên Phòng, Avatar, Mục Tiêu Quà       │  (Vùng app TikTok chiếm)\n"
            "├────────────────────────────────────────────────────────┤  150px\n"
            "│                                                        │\n"
            "│                   🌸 NHÂN VẬT ERIS 🌸                  │  150px -> 1150px\n"
            "│              (Live2D Cửa Sổ Trong Suốt)                │  (Nửa trên màn hình)\n"
            "│        Eris đứng ở đây: vẫy tay, biểu cảm, mắt chớp    │  Không bao giờ bị che!\n"
            "│                                                        │\n"
            "├────────────────────────────────────────────────────────┤  1150px\n"
            "│  ┌──────────────────────────────────────────────────┐  │\n"
            "│  │ 🎙️ KHUNG PHỤ ĐỀ REALTIME (SUBTITLE OVERLAY)      │  │  1150px -> 1320px\n"
            "│  │   「こんにちは！みんなさん、ありがとう！」         │  │  (Ngay dưới chân/ngực)\n"
            "│  └──────────────────────────────────────────────────┘  │\n"
            "├────────────────────────────────────────────────────────┤  1320px\n"
            "│                                                        │\n"
            "│        💬 VÙNG LUỒNG COMMENT TIKTOK LIVE DƯỚI ĐÁY      │  1320px -> 1920px (Bottom)\n"
            "│        - Bình luận của người xem đẩy từ dưới lên       │  (Vùng app TikTok trên\n"
            "│        - Hiệu ứng quà bay, nút thả tim, bàn phím gõ    │   điện thoại chiếm 35%)\n"
            "│                                                        │\n"
            "└────────────────────────────────────────────────────────┘  1920px\n\n"
            "💡 HƯỚNG DẪN 3 BƯỚC ĐƯA VÀO OBS / TIKTOK LIVE STUDIO:\n"
            "1. Canvas Size: Đổi Resolution sang 1080 x 1920 (Dọc - Portrait 9:16).\n"
            "2. Add Eris: Thêm Window Capture (hoặc Game Capture) chọn cửa sổ Eris Live2D.\n"
            "   -> Kéo Eris đặt ở nửa trên (từ đỉnh xuống khoảng 60% màn hình).\n"
            "3. Add Phụ đề: Thêm Browser Source với URL:\n"
            "   http://127.0.0.1:4242/live-overlay.html (Kích thước: 900 x 200, đặt dưới chân Eris).\n"
            "   -> Khi Eris nói tiếng Nhật, phụ đề sẽ tự động hiện nổi chữ trắng viền đẹp mắt!"
        )

        st = tk.Text(txt_frame, wrap=tk.WORD, font=("Consolas", 9), bg="#111624", fg="#cbd5e1", relief=tk.FLAT, padx=8, pady=8)
        st.insert(tk.END, guide_content)
        st.config(state=tk.DISABLED)
        st.pack(fill=tk.BOTH, expand=True)

        btn_close = tk.Button(win, text="Đã Hiểu & Đóng", font=("Segoe UI", 10, "bold"), bg="#334155", fg="#ffffff", relief=tk.FLAT, padx=16, pady=6, cursor="hand2", command=win.destroy)
        btn_close.pack(pady=10)


def main() -> None:
    root = tk.Tk()
    app = LiveEmulatorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
