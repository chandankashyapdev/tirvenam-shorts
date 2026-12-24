import os
import sys
from pathlib import Path


def _add_windows_cuda_dlls():
    """Make the DLLs from the nvidia-cublas-cu12 / nvidia-cudnn-cu12 wheels visible."""
    if os.name != "nt":
        return
    for base in sys.path:
        for sub in ("cublas", "cudnn"):
            d = Path(base) / "nvidia" / sub / "bin"
            if d.is_dir():
                os.add_dll_directory(str(d))
                os.environ["PATH"] = f"{d}{os.pathsep}{os.environ['PATH']}"


def _run(path, model_name, device, language):
    from faster_whisper import WhisperModel
    model = WhisperModel(model_name, device=device,
                         compute_type="int8_float16" if device == "cuda" else "int8")
    segments, _ = model.transcribe(str(path), word_timestamps=True, vad_filter=True,
                                   language=language or None, condition_on_previous_text=False)
    return [{"start": s.start, "end": s.end, "text": s.text,
             "words": [{"start": w.start, "end": w.end, "word": w.word} for w in (s.words or [])]}
            for s in segments]


def transcribe(path, cfg, language=""):
    _add_windows_cuda_dlls()
    device = cfg["device"]
    if device == "auto":
        import ctranslate2
        device = "cuda" if ctranslate2.get_cuda_device_count() else "cpu"
    try:
        return _run(path, cfg["model"], device, language)
    except Exception as exc:
        if device == "cpu":
            raise
        print(f"[warn] GPU transcription failed ({exc}); retrying on CPU")
        return _run(path, cfg["model"], "cpu", language)
