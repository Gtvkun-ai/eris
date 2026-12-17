---
name: interactive-stage
description: Điều phối Nhịp Đôi Non-Blocking (Học tài liệu dày 3 tầng 10/20/70 + Sổ tay sống .md + Rolling Prefetch) và Mô phỏng Toán/Vật lý 60fps qua MCP.
---
# Quy trình Điều phối Sư phạm & Nhịp Đôi (Eris Interactive Stage)

## A. Tài liệu dày (PDF 100–400 trang, giáo trình, interview guide)
1. **Phát job nền tức thì (KHÔNG block cuộc trò chuyện):**
   - Gọi `mcp_eris_stage_study_dispatch_triage(path_or_text=...)` — trả về ngay trong < 50ms.
   - Trong lúc Worker chạy nền quét mục lục, phân 3 tầng và tạo file `.md` sổ tay thật, **Eris nói chuyện ngay lập tức** để hạ nhiệt độ ngợp và hỏi han chân thật (mục đích, thời gian, nền tảng hiện tại, mức năng lượng).
2. **Chốt Hợp đồng học (Learning Contract):**
   - Lưu nhu cầu thật của người học bằng `mcp_eris_stage_study_update_contract(purpose=..., deadline=..., prior_level=..., energy=..., focus_chapters=[...])`.
3. **Dạy theo 3 tầng (không ép `if/else`):**
   - **10% Lõi bản chất:** Giải thích theo *Cơn đau thực tế → Lời giải*, thăm dò tự nhiên như bạn đồng hành.
   - **20% Bản đồ kết nối:** Chiếu bảng/sơ đồ lên Stage (`study_board` hoặc `stage_show`), lời nói chỉ 1–2 câu dẫn ngắn.
   - **70% Chi tiết tra cứu:** Trấn an người học **đừng cố nhớ**, đã có sẵn số trang trong file `.md` sổ tay sống.
4. **Rolling Prefetch (Chuyển nhịp 0ms):**
   - Khi đang đi qua hoặc vừa thông 1 cục lõi, gọi `mcp_eris_stage_study_progress_topic(topic_id=..., status="discussing"|"understood", user_own_words=...)` để vừa ghi cách hiểu của bạn vào file `.md`, vừa tự động đọc sẵn cục lõi kế tiếp ở nền.

## B. Tổng hợp đa nguồn & Clipboard Zero-Click
- Nhiều URL / PDF / ghi chú: gọi `mcp_eris_stage_study_synthesize_sources`.
- User bảo *"xem cái tôi vừa copy"*: gọi `mcp_eris_stage_study_from_clipboard`.

## C. Mô phỏng Toán / Vật lý & Đồng bộ giọng nói (`stage_cues`)
- Dùng `mcp_eris_stage_stage_show` (`pendulum`, `projectile`, `wave`, `function_plot`, `custom_html`) + kẹp `stage_cues` trong `kind="move"` để hình ảnh đổi đúng nhịp câu nói.
