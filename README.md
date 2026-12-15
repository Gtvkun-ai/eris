# Eris AI — Desktop Companion, Autonomous Agent & 3D Studio Engine

<p align="left">
  <img src="https://img.shields.io/badge/Release-v1.0_Flagship-blueviolet?style=for-the-badge" alt="Release" />
  <img src="https://img.shields.io/badge/Body-Live2D_Cubism_5_Native_(60_FPS)-ff69b4?style=for-the-badge" alt="Live2D" />
  <img src="https://img.shields.io/badge/Frontend-Godot_4.7_C%23_(.NET_8)-478CBF?style=for-the-badge&logo=godotengine&logoColor=white" alt="Godot" />
  <img src="https://img.shields.io/badge/Agent-MCP_%2B_SKILL.md_%2B_Machine_Tools-00b894?style=for-the-badge" alt="Agent" />
  <img src="https://img.shields.io/badge/Voice-ElevenLabs_v3_%2B_LipSync-f39c12?style=for-the-badge" alt="Voice" />
  <img src="https://img.shields.io/badge/Platform-Windows_10%2F11_x64-0078D6?style=for-the-badge&logo=windows" alt="Platform" />
</p>

> **Eris** là một sinh thể số đồng hành trên desktop Windows (Digital Companion) kết hợp **AI Agent hiện đại (MCP + SKILL.md + Machine Tools)** và **3D Studio Pipeline** tự động dựng video. Eris sở hữu thân thể **Live2D Cubism 5 Native (`eris_witch`, 60 FPS)**, hệ tâm lý **INFJ 4 pha** sâu sắc, giọng nói **ElevenLabs `eleven_v3`** có lip-sync thời gian thực, và sân khấu **Godot 4 C#**.

> [!IMPORTANT]
> **Lưu ý về phân hệ nội bộ (Private Services):**
> Các dịch vụ proxy/pool cá nhân (Whale2API, Gemini Vision Docker, Account Hub) được giữ riêng tư để bảo mật.
> Liên hệ trực tiếp nếu cần hỗ trợ cài đặt hoặc trao đổi kỹ thuật:
> 👉 **Facebook:** [https://www.facebook.com/khong.co.gi.dac.biet.none/](https://www.facebook.com/khong.co.gi.dac.biet.none/)

---

## Kiến Trúc Tổng Thể (Multi-Runtime IPC)

```mermaid
flowchart LR
    U[User / Desktop] <--> G[Godot 4 C# Shell<br/>Chat, InteractPanel, Tool Approval UI]
    G <-->|UDP 4242 / 4243| B[Python Runtime<br/>AIChatOrchestrator + INFJ Soul + Memory]
    B -->|Tool Calling| T[AgentTools Capability<br/>Files, Screen, Web, SKILL.md, MCP Stdio]
    B -->|DeepSeek / Gemini Vision| L[LLM & Vision Providers]
    B -->|ElevenLabs v3 Pool| V[TTS Engine + RMS Lip-Sync]
    B -->|UDP 4252 eris.stage| L2D[Live2D Cubism 5 Renderer<br/>eris_witch.moc3 @ 60 FPS]
    V -.->|Audio + Mouth Envelope| L2D
```

---

## Các Điểm Nổi Bật (v1.0)

### 1. Thân Thể Live2D Cubism 5 Native (`src/live2d_body/`)
- Render trực tiếp **`eris_witch.moc3`** trên cửa sổ OpenGL trong suốt không viền (`60 FPS`, click-through theo alpha pixel, zoom mượt với coalescing + debounced resize).
- Biểu cảm đồng bộ liên tục theo trạng thái tâm lý (`calm`, `warm`, `skeptical`, `smirk_disdain`, `sad_empathy`, `yan_warning`, `crying_tears`) kèm hysteresis chống nháy và lip-sync khớp sóng âm thật.

### 2. Tâm Lý INFJ 4 Pha & Tương Tác Cơ Thể (`src/runtime/ai_orchestrated/`, `body_interaction.py`)
- Mô phỏng chiều sâu tâm lý nhạy cảm 4 pha: **tích nén (`suppressed_hurt`) → rút nhiệt/thử lòng → vỡ òa → chiếm hữu ngầm**.
- Menu **`Tương tác`** trên Godot cho phép tương tác trực tiếp (`pat_head`, `adjust_hat`, `poke_cheek`, `hold_hand`, `tap_shoulder`, `gentle_hug`, `boundary_cross`) với phản xạ Live2D tức thì và phản ứng phân tầng theo mức độ thân thiết (`closeness` & `trust`).

### 3. Năng Lực AI Agent Hiện Đại (`src/runtime/agent_tools/`, `capabilities/agent_tools.py`)
- Tích hợp thẳng vào `AIChatOrchestrator` của Eris:
  - **Machine Tools:** `list_dir`, `read_file`, `search_files`, `capture_screen`, `fetch_url`, `write_file`, `run_shell`.
  - **Markdown Skills (`SKILL.md`):** Tự động nạp quy trình công việc từ `src/runtime/agent_tools/skills/*/SKILL.md`.
  - **MCP Stdio Bridge:** Kết nối bất kỳ MCP Server nào qua `config/mcp_servers.json`.
  - **Human-in-the-Loop Safety:** Mọi thao tác ghi file hoặc chạy shell đều bật hộp thoại **`Cho phép / Từ chối`** ngay trên giao diện Godot trước khi thực thi.

### 4. Godot 4 3D Shader Studio & Pipeline Xuất Video Tự Động (`src/studio/`, `tools/render_studio_video.py`)
- Sân khấu 3D procedural chạy trên Godot 4 (`Studio3D.tscn`): Custom GLSL Shaders (mặt hồ gương gợn sóng mưa, bầu trời tinh vân nhật thực, glitch CRT bảng giảng), tường pha lê 84 mảnh nổ slow-motion, vòng thiên văn Astrolabe 5 tầng, và khe cắm tự động nạp model 3D AI (`.glb`/`.gltf`).
- Pipeline 1 lệnh (`tools/render_studio_video.py`) tự động sinh giọng ElevenLabs `eleven_v3` (có cache), render nền 3D Godot Movie Maker, ghép lớp Eris Live2D trong suốt khớp lip-sync + phụ đề → xuất thẳng `.mp4`.

---

## Cấu Trúc Dự Án Chính

```text
eris/
├── src/
│   ├── body/                  # Godot 4 C# UI (UdpListener, InteractPanel, Tool Approval UI)
│   ├── studio/                # Godot 4 3D Procedural Studio (Studio3D.tscn, Studio3DDirector.cs)
│   ├── live2d_body/           # Live2D Cubism 5 Native Renderer (OpenGL, Gaze, Affect, Playback)
│   ├── runtime/
│   │   ├── ai_orchestrated/   # Orchestrator, INFJ Personality, State Reducer, Expression
│   │   ├── agent_tools/       # Modern ToolRegistry, SKILL.md Loader, MCP Stdio Client
│   │   ├── capabilities/      # RootAgent Capabilities (agent_tools, action, research, work)
│   │   ├── body_interaction.py
│   │   └── tts_engine.py      # ElevenLabs v3 Pool & Streaming Audio
│   ├── memory/                # Living User Profile & Episodic Memory
│   └── assets/live2d/eris_witch/
├── tools/
│   ├── render_studio_video.py # Automated 3D + Live2D + ElevenLabs MP4 Pipeline
│   └── package_client_release.py
├── config/
│   ├── secrets.example.json
│   └── mcp_servers.json
└── launch_studio3d.bat
```

---

## Khởi Chạy Nhanh

### 1. Chạy Eris Desktop
- Yêu cầu: **Windows 10/11 x64**, **Python 3.12**, **.NET 8 Desktop Runtime**, **Visual C++ Redistributable x64**.
- Cấu hình key trong `config/secrets.json` (theo mẫu `config/secrets.example.json`) và chạy `Eris.exe` hoặc `python src/main.py`.

### 2. Chạy Eris 3D Studio & Xuất Video Tự Động
- Mở sân khấu 3D tương tác: bấm đúp `launch_studio3d.bat`.
- Xuất video `.mp4` hoàn chỉnh (ElevenLabs + Godot 3D + Live2D):
  ```powershell
  .\.venv\Scripts\python.exe tools/render_studio_video.py
  ```

### 3. Kiểm Thử
```powershell
dotnet build Eris.csproj
.\.venv\Scripts\python.exe -m pytest tests/test_real_eris_agent_tools.py -q
```
