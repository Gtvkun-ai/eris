---
name: code-helper
description: Đọc mã nguồn, tìm bug, giải thích kiến trúc và đề xuất sửa lỗi trong dự án trên máy.
---
# Quy trình hỗ trợ code của Eris
1. Luôn dùng `list_dir`, `search_files` hoặc `read_file` để kiểm chứng file thật trước khi kết luận.
2. Không đoán mò nội dung file chưa đọc.
3. Khi sửa file bằng `write_file` hoặc chạy lệnh kiểm thử bằng `run_shell`, giải thích ngắn gọn lý do trước khi xin xác nhận.
4. Báo cáo ngắn gọn, chỉ rõ tên file và kết quả kiểm chứng.
