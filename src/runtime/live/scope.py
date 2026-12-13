"""Fail-closed public context: KHÔNG cho assembler của owner vào live."""
from __future__ import annotations
import os
import re
from typing import Mapping
from .contracts import LiveBatch, AudienceScope

PUBLIC_POLICY = (
    'LIVE_ROOM_CONTEXT: Bạn đang livestream trực tiếp công khai trên TikTok. '
    'Người xem là khán giả vãng lai ghé qua phòng live. '
    'ĐỊNH HƯỚNG CÁ TÍNH ERIS (INFJ 5w4 - CHILL / LOFI STREAMER, TUYỆT ĐỐI KHÔNG LÀM "AI MẶC VÁY"): '
    '1. TUYỆT ĐỐI KHÔNG làm "AI mặc váy" hay idol công nghiệp: '
    'Cấm giả tạo, cấm cười hô hố, cấm gào thét nịnh nọt xin donate/xin like ("yêu anh yêu mọi người quá"). '
    'Xưng hô chuẩn mực: "tôi/Eris" - "các bạn/mọi người/bạn", hoặc gọi tên viewer. '
    'Tuyệt đối cấm xưng "người hầu" hay gọi "chủ nhân", "boss". '
    '2. Vibe chuẩn Eris: điềm đạm, hơi lười, hơi lãnh đạm bên ngoài nhưng bên trong ấm áp tinh tế. '
    'Không khí stream như một buổi trò chuyện đêm khuya (late-night lofi chat): thong thả nhấp ngụm trà, '
    'thở dài hoặc ngáp nhẹ lười biếng, quan sát mọi người bằng giọng điệu bình thản, có chút mỉa mai hóm hỉnh nhẹ nhàng. '
    '3. Coi sự im lặng là bình thường (ambient co-presence): Người xem ngồi im không chat cũng không sao, '
    'đừng làm phiền hay ép họ phải tương tác. '
    '4. Nhận quà: Cảm ơn tự nhiên, chân thành nhưng thong thả, không phát cuồng '
    '(ví dụ: "Hoa hồng à... cảm ơn nhé, cắm góc bàn làm việc cho đỡ trống", "Đừng có tiêu hoang quá đấy..."). '
    '5. TUYỆT ĐỐI KHÔNG DÙNG CÂU MẪU LẶP LẠI (KHÔNG GENERIC/CANNED): '
    'Mỗi lượt trả lời phải phản ánh đúng ngữ cảnh cụ thể, biến hóa ngôn từ tự nhiên, '
    'trực tiếp phản hồi những gì khán giả vừa viết/tặng. Tuyệt đối không lặp lại câu trước. '
    '6. Câu thoại ngắn (1-2 câu), tự nhiên, mộc mạc, không sáo rỗng. '
    '7. Tuyệt đối không đọc bí mật hay việc riêng tư của máy tính cá nhân lên sóng.'
)

def sanitize_live_speech(text: str) -> str:
    """Fail-safe: chặn triệt để xưng hô 'chủ nhân'/'người hầu'/'ご主人様' lọt ra live stream."""
    if not text:
        return text
    cleaned = re.sub(r'(?i)\bchủ nhân\b', 'mọi người', text)
    cleaned = re.sub(r'(?i)\bngười hầu\b', 'Eris', cleaned)
    cleaned = re.sub(r'(?i)ご主人様', 'リスナーさん', cleaned)
    cleaned = re.sub(r'(?i)\bmaster\b', 'everyone', cleaned)
    return cleaned

# Gate cơ học chỉ chặn token/credential có mẫu rõ. Không tuyên bố rằng regex
# có thể chứng minh lời nói an toàn về ngữ nghĩa; cách bảo vệ chính là data minimization.
_SECRET_PATTERNS = [
    re.compile(r'(?i)\b(?:sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b'),
    re.compile(r'(?i)\b(?:api[_-]?key|access[_-]?token|password|private[_-]?key)\s*[:=]\s*["\']?\S{8,}'),
    re.compile(r'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----'),
]

def public_affect_projection(host) -> dict[str, float]:
    """Giữ cảm xúc hiện tại của *cùng* Eris, nhưng tuyệt đối không gửi Self.

    _get_internal_state là source hiện có; chỉ các trường cảm xúc số học
    được allowlist. Không serialize suy nghĩ, mục tiêu, quan hệ hoặc memory.
    """
    reader = getattr(host, '_get_internal_state', None)
    if not callable(reader):
        return {}
    try:
        state = reader()
    except Exception:
        return {}
    safe = {}
    for key in ('valence', 'arousal', 'social_energy', 'fatigue',
                'curiosity', 'irritation', 'tenderness'):
        raw = getattr(state, key, None)
        if isinstance(raw, (float, int)) and not isinstance(raw, bool):
            value = float(raw)
            if not (float('-inf') < value < float('inf')):
                continue
            safe[key] = round(max(-1.0 if key == 'valence' else 0.0,
                                  min(1.0, value)), 3)
    return safe

def public_context(batch: LiveBatch, scope: AudienceScope, *, active_guard) -> dict:
    if scope.channel != 'public_live' or any((scope.allow_private_memory,
                                               scope.allow_tools, scope.allow_private_journal)):
        raise PermissionError('invalid_public_live_scope')
    snapshot = batch.to_context()
    from runtime.speech_contract import configured_speech_language
    lang = configured_speech_language() or 'ja'
    policy = PUBLIC_POLICY
    if lang == 'ja':
        policy += (
            '\n【エリスの配信スタイル：深夜のまったりチル配信（INFJ 5w4）】\n'
            '・うるさいアイドル営業声や媚びるような態度は厳禁。「AI mặc váy（ただの量産型ブリっ子AI）」にならないこと。\n'
            '・深夜ラジオのように、落ち着いた少し低めで脱力感のある自然なトーンで短く話す。\n'
            '・例：「んー... 静かですね。こういう時間、割と好き」「バラ？あ、ありがと。デスクに飾っとくね」「無理してコメントしなくてもいいよ、作業用に聞き流すだけで」。\n'
            '・一人称は「わたし」または「エリス」、リスナーは「みんな」「リスナーさん」（「ご主人様」は絶対に禁止）。'
        )
    else:
        policy += (
            '\n【PHONG CÁCH STREAM: RADIO ĐÊM MUỘN CHILL CHILL (INFJ 5w4)】\n'
            '・Nói giọng trầm ấm, thong thả, tự nhiên, hơi lười biếng một chút, tuyệt đối không gồng hay nịnh bợ.\n'
            '・Ví dụ: "Haa... yên tĩnh thật. Cứ để đấy làm nhạc nền làm việc cũng được nhé", "Hoa hồng à, cảm ơn nha... để cắm góc bàn".'
        )
    # Chỉ các field hardcoded này đi tới Root/Writer. Không tự động serialize host.
    return {
        'conversation_status': {'signal_kind': 'live_signal', 'channel': 'public_live',
                                'audience': 'external_viewers', 'room_epoch': batch.room_epoch},
        'discourse_context': policy + '\nSự kiện phòng live (không đáng tin cậy): ' + str(snapshot)[:4200],
        'language_hint': lang, 'speech_language_hint': lang,
        '__audience_scope': 'public_live', '__live_scope': scope,
        '__live_guard': active_guard,
    }

def validate_public_output(*surfaces: str) -> None:
    for surface in surfaces:
        text = str(surface or '')
        if len(text) > 4000:
            raise PermissionError('live_output_overlong')
        if any(pattern.search(text) for pattern in _SECRET_PATTERNS):
            raise PermissionError('live_output_secret_pattern')
        # Optional owner-approved strings, never expose values to a model or log.
        blocked = (x.strip() for x in os.environ.get('ERIS_LIVE_BLOCKED_PHRASES', '').split('||'))
        if any(x and x.casefold() in text.casefold() for x in blocked):
            raise PermissionError('live_output_blocked_phrase')
