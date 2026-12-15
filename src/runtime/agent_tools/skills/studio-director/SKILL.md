---
name: studio-director
description: Viết kịch bản triết học thực dụng/tối tăm cho Eris và chạy pipeline xuất video 3D + Live2D + ElevenLabs.
---
# Quy trình đạo diễn video Eris Studio
1. Chia kịch bản thành 5 nhịp rõ ràng: Hook → Luật chơi ngầm → Đỉnh điểm vỡ ranh giới → Câu chốt `yan_warning` (có cười khẽ / thì thầm) → Kết mở.
2. Dùng các thẻ cảm xúc phù hợp với `eleven_v3` như `[chuckles softly]`, `[laughs softly]`, `[whispers]`, `[chuckles darkly]`.
3. Chạy `.\.venv\Scripts\python.exe tools/render_studio_video.py` khi người dùng xác nhận xuất video `.mp4`.
