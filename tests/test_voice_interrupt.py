"""Audio thread and cancellation tests with offline WAV data and a fake driver."""
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from runtime import voice_player as vp  # noqa: E402


def test_barge_in_skips_stale_synthesis_and_aborts_only_on_output_thread(monkeypatch):
    synth_started, finish_synth = threading.Event(), threading.Event()
    writing, release_write = threading.Event(), threading.Event()
    ready, calls = [], []
    wav = vp._pcm24k_to_wav(bytes(4800))

    def synth(text, **kwargs):
        if text == "slow":
            synth_started.set()
            finish_synth.wait(5)
        return wav

    class Stream:
        def __init__(self, **kwargs):
            calls.append(("open", threading.get_ident()))

        def start(self):
            calls.append(("start", threading.get_ident()))

        def write(self, pcm):
            assert pcm.shape[1] == 1
            if not writing.is_set():
                writing.set()
                release_write.wait(5)

        def abort(self):
            calls.append(("abort", threading.get_ident()))

        def stop(self):
            calls.append(("stop", threading.get_ident()))

        def close(self):
            calls.append(("close", threading.get_ident()))

    monkeypatch.setattr(vp, "synthesize_elevenlabs_wav", synth)
    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(OutputStream=Stream))
    player = vp.VoicePlayer()
    monkeypatch.setattr(player, "_send_udp", lambda *args: None)

    def speak(text, interrupt=True):
        player.speak_async(text, turn_id=text, on_audio_ready=lambda _: ready.append(text), interrupt=interrupt)

    try:
        speak("slow", interrupt=False)
        assert synth_started.wait(2)
        speak("interrupt")
        assert writing.wait(2)
        for i in range(80):
            speak(str(i))
        speak("latest")
        release_write.set()
        player._output.submit(lambda: None).result(timeout=3)
        assert ready == ["interrupt", "latest"]
        assert len({owner for _, owner in calls}) == 1
        assert calls[0][1] != threading.get_ident()
        assert [op for op, _ in calls] == ["open", "start", "abort", "close", "open", "start", "stop", "close"]
    finally:
        finish_synth.set()
        release_write.set()
        player._output.shutdown()
        player._synth.shutdown()


def test_queued_continuation_prefetches_but_never_plays_after_cancel(monkeypatch):
    started, gate = threading.Event(), threading.Event()
    player = vp.VoicePlayer()
    ready = []

    def synth(text, **kwargs):
        started.set()
        return vp._pcm24k_to_wav(bytes(4800))

    monkeypatch.setattr(vp, "synthesize_elevenlabs_wav", synth)
    monkeypatch.setattr(player, "_send_udp", lambda *args: None)
    try:
        player._output.submit(gate.wait, 5)
        player.speak_async("next", turn_id="2", interrupt=False, on_audio_ready=ready.append)
        assert started.wait(2)
        player.cancel_current()
    finally:
        gate.set()
        player._output.shutdown()
        player._synth.shutdown()
    assert not ready
