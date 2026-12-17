---
name: interactive-stage
description: Bật bảng mô phỏng Toán/Vật lý thời gian thực và bảng Học cùng Eris (Document Spotlight + Sổ tay sống + Ép ráp tay chấm điểm hậu trường qua MCP).
---
# Quy trình điều phối Eris Interactive Stage & Study Orchestrator

## A. Chế độ Học cùng Eris (Study Board — Tài liệu, Ôn thi, Giảng từng dòng)
1. **Nạp & băm tài liệu:** Gọi `mcp_eris_stage_study_load_doc(path_or_text=..., goal_mode="exam_cram"|"deep_mastery"|"quick_drill")`.
   - Worker hậu trường (Gemini) sẽ tự băm tài liệu, lập lộ trình và rút gọn Sổ tay sống theo đúng mục tiêu mà không làm khựng giọng nói của Eris.
2. **Kiểm tra người dùng đọc đúng dòng chưa:** Gọi `mcp_eris_stage_study_brief()` (gói < 2.4 KB, an toàn cho DeepSeek).
   - Luôn đọc trường `reading_state` và `directive`:
     - `not_read_yet` / `looking_wrong_line`: nhắc người học nhìn đúng dòng đang phát sáng và bấm **✓ Đã đọc** trước khi giảng.
     - `user_confused`: giải thích lại dòng đó bằng ví dụ đời thường ngắn gọn.
     - `read_confirmed`: chốt ngắn 2–3 câu rồi gọi `mcp_eris_stage_study_drill` để ép ráp tay ngay.
3. **Chiếu dòng mới & Vá sổ tay sống:** Dùng `mcp_eris_stage_study_spotlight(anchor_id=..., note=...)` để lật sang dòng kế tiếp và `mcp_eris_stage_study_patch_note` khi phát hiện bẫy điểm mới.

## B. Chế độ Mô phỏng Toán / Vật lý (Simulation Stage)
1. Gọi `mcp_eris_stage_stage_show` với `pendulum`, `projectile`, `wave`, `function_plot` hoặc `custom_html`.
2. Dùng `mcp_eris_stage_stage_update` để đổi tham số realtime trong lúc Eris đang giảng, và `mcp_eris_stage_stage_ask` / `mcp_eris_stage_stage_state` để vấn đáp 2 chiều.
