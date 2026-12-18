---
name: interactive-stage
description: Điều phối Nhịp Đôi Non-Blocking (Học tài liệu dày 3 tầng 10/20/70 + Sổ tay sống .md + Rolling Prefetch) và Mô phỏng Toán/Vật lý 60fps qua MCP.
---
# Quy trình Điều phối Sư phạm & Nhịp Đôi (Eris Interactive Stage)

### Cùng thao tác trong thí nghiệm

- Đọc `lab_state.view` trước khi chỉ hoặc cầm. `objects` chứa mã vật và tọa độ [x,y] trong mô phỏng, gốc ở giữa, trục y hướng xuống. `user` và `eris` có tọa độ `xy`, vật đang trỏ `hover` và vật đang cầm `holding`. Khi người học nói “cái này”, xem vật họ cầm trước rồi mới xem vật họ trỏ. Rê chuột chưa nói lên ý định.
- Với `op=lab`, dùng `point` để chỉ vào target, `grab` để cầm, `move` cùng x và y để kéo vật đang cầm, `release` để thả. `place` thực hiện trọn động tác. Ví dụ `{"op":"lab","action":"place","target":"crate_2","x":205,"y":-35}`. Dùng `cancel` để dừng. Sau 12 giây không thao tác tiếp, tay tự thả.
- Thùng có x trong khoảng ±265 và y từ -200 đến 125. Xe A và B có x trong khoảng ±260 và y bằng 0, không đi xuyên nhau. Vệ tinh cách tâm 38 đến 500 đơn vị. Chỉ được trỏ vào hành tinh. Với khớp cầu, dùng `point` hoặc `cut` kèm target như `joint_4`.
- Chỉ coi lệnh thành công khi đã nhận `receipt.status=done` đúng lệnh. Nếu người học giành vật, nhường họ. Khi cầu đổi, vật rơi hoặc đường bị chặn, quan sát lại rồi chọn hành động khác nếu cần. Dùng `after=may_continue` khi cần xem kết quả để quyết định bước tiếp theo.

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
- Dùng `mcp_eris_stage_stage_show` (`bridge`, `wrecking_ball`, `orbit`, `collision`, `pendulum`, `projectile`, `wave`, `function_plot`, `custom_html`) cùng `stage_cues` trong `kind="move"` để hình ảnh đổi đúng nhịp câu nói.
- Với cầu treo, phá tường, quỹ đạo hoặc va chạm, mở một lần rồi dùng `mcp_eris_stage_lab_action`. Đọc `mcp_eris_stage_lab_state` để kiểm tra kết quả. Khi `sample` trống hay `pending` còn lệnh, chỉ nêu dự đoán.
- Đọc `lab_state.world` để biết luật, mục tiêu, dự đoán và thao tác của cảnh hiện tại. Khi `sample.settled=false`, chờ vật ổn định rồi mới kết luận. Phân biệt thao tác ban đầu trong `last_event.sample` và kết quả `last_event.after`.
- Nếu chủ rủ chơi tự nhiên, dùng `{"op":"play","scene":"bridge","mode":"versus"}` và nói ngắn gọn việc họ có thể làm. Cầu có các chế độ `versus`, `cooperation`, `challenge`, `teaching`, `experiment`, `freeplay`. Dùng tên chế độ làm action để đổi ngay tại chỗ. Dùng `standby` khi được yêu cầu đứng xem, `defend` khi được nhờ cứu cầu. Xem `reflex` trước khi tự tay can thiệp.
- Trên cầu, `drop` và `heavy_drop` thêm thùng thường và thùng nặng gấp ba. Tối đa 12 thùng tính cả thùng rơi. Tải ở giữa gây áp lực lớn hơn ở mép. `brace` gia cố vùng yếu nhất, `repair` dựng lại cầu gãy với ba thùng ban đầu. `cut` tháo khớp ngoài chế độ đối đầu. Phân biệt đứt khớp, thùng rơi và độ võng. Chỉ mô tả độ võng khi cầu nguyên.
- Trong `wrecking_ball`, chỉ vào `ball`, kéo sang trái rồi thả hoặc dùng `swing` khi tạ đang neo. Đếm số gạch lệch qua `displaced`.
- Để người học can thiệp. Dùng `last_event` để nhận ra thao tác của họ và `sample` để giải thích diễn biến hiện tại. Chỉ hoàn tác, cứu hoặc đặt lại khi họ yêu cầu.
- Ví dụ cho xe A đâm vào xe B nặng gấp ba bằng `"stage_cues":[{"op":"show","scene":"collision"},{"op":"lab","action":"heavy"},{"op":"lab","action":"launch"}]`. Đợi đo được `collided=true` trước khi so sánh vận tốc sau va chạm.
