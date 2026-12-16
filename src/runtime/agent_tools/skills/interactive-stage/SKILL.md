---
name: interactive-stage
description: Bật bảng mô phỏng Toán/Vật lý tương tác thời gian thực (con lắc, ném xiên, sóng, đồ thị, hoặc HTML5/Canvas tùy biến) tự động hiện lúc Eris đang giảng và vấn đáp 2 chiều.
---
# Quy trình dùng Eris Interactive Stage (MCP)

Khi người dùng hỏi về Toán, Vật lý, đồ thị, dao động hoặc cần hình dung trực quan:
1. Gọi `mcp_eris_stage_stage_show` ngay trước hoặc song song khi giải thích:
   - Dùng template có sẵn (`pendulum`, `projectile`, `wave`, `function_plot`) khi khớp chủ đề — chạy mượt 60fps và cho phép người dùng kéo trực tiếp.
   - Dùng `scene="custom_html"` kèm đoạn HTML5/Canvas/SVG tự chứa (tối ưu nền tối `#060913`, màu nhấn `#38bdf8`/`#a78bfa`) cho các bài lạ ngoài template.
   - Có thể truyền luôn `question`, `choices`, `hint` để hiện thanh vấn đáp ngay dưới mô phỏng.
2. Khi dẫn dắt từng bước ("giờ thử tăng chiều dài dây lên 2.8m xem chu kỳ đổi thế nào"), gọi `mcp_eris_stage_stage_update` để thay đổi thông số trực tiếp trên màn hình không cần reload.
3. Khi cần hỏi ngược người dùng, gọi `mcp_eris_stage_stage_ask` và sau đó gọi `mcp_eris_stage_stage_state(clear_events=true)` ở lượt kế tiếp để đọc xem người dùng vừa kéo thanh trượt tới đâu hoặc chọn đáp án nào.
4. Khi chuyển hẳn sang chủ đề trò chuyện thường ngày không còn cần minh họa, gọi `mcp_eris_stage_stage_hide`.
