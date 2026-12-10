# -*- coding: utf-8 -*-
"""Голосовой ввод: faster-whisper (small, язык ru, CPU int8) поверх PCM 16 кГц mono.

Аудио приходит УЖЕ декодированным, путь к файлу в transcribe() не скармливаем:
на этом питоне свежий PyAV несовместим с декодером faster-whisper (TypeError в
av.open). Источники:
  - webui: браузер сам декодирует запись (decodeAudioData -> OfflineAudioContext
    16 кГц) и шлёт сырые little-endian float32 байты в POST /api/stt;
  - Telegram: голосовое (.ogg/opus) конвертируется ffmpeg в wav 16 кГц mono и
    читается стандартным wave (см. transcribe_voice).

Модель ленивая: первый вызов грузит small (~секунды, она уже в HF-кэше),
дальше переиспользуется. Транскрипция под замком — модель не потокобезопасна.
"""
import os, shutil, subprocess, tempfile, threading, wave

import numpy as np

from .config import cfg

SR = 16000
_lock = threading.Lock()
_model = None


def _get_model():
    global _model
    with _lock:
        if _model is None:
            from faster_whisper import WhisperModel
            _model = WhisperModel(cfg("stt_model", "small"), device="cpu",
                                  compute_type="int8")
    return _model


def _transcribe(audio: np.ndarray) -> str:
    if audio.size < SR // 4:            # короче 0.25 с — нечего распознавать
        return ""
    model = _get_model()
    with _lock:
        segs, _info = model.transcribe(audio, language="ru", vad_filter=True,
                                       beam_size=1)
        return "".join(s.text for s in segs).strip()


def transcribe_pcm(pcm_bytes: bytes) -> str:
    """Сырые little-endian float32 mono 16 кГц (из браузера) -> текст."""
    audio = np.frombuffer(pcm_bytes, dtype="<f4").astype(np.float32)
    return _transcribe(audio)


def transcribe_wav(path: str) -> str:
    """wav 16 кГц mono (после ffmpeg) -> текст. Ширина сэмпла любая."""
    with wave.open(path, "rb") as w:
        if w.getframerate() != SR or w.getnchannels() != 1:
            raise ValueError("нужен wav %d Гц mono, получен %d Гц x%d" %
                             (SR, w.getframerate(), w.getnchannels()))
        raw = w.readframes(w.getnframes())
        sw = w.getsampwidth()
    if sw == 2:
        audio = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif sw == 4:
        audio = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        audio = np.frombuffer(raw, dtype=np.uint8).astype(np.float32) / 128.0 - 1.0
    return _transcribe(audio)


def _ffmpeg() -> str:
    for cand in (cfg("ffmpeg", ""), shutil.which("ffmpeg"),
                 os.path.expandvars(r"%LOCALAPPDATA%\hermes\tools\ffmpeg-9.0.1-win32-x64\bin\ffmpeg.exe")):
        if cand and os.path.isfile(cand):
            return cand
    return "ffmpeg"


def transcribe_voice(ogg_path: str) -> str:
    """Голосовое из Telegram (.ogg/opus) -> wav 16к mono -> текст."""
    fd, wav = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    try:
        r = subprocess.run([_ffmpeg(), "-y", "-loglevel", "error", "-i", ogg_path,
                            "-ac", "1", "-ar", str(SR), wav],
                           capture_output=True, timeout=120)
        if r.returncode != 0 or not os.path.getsize(wav):
            raise RuntimeError("ffmpeg не смог конвертировать: %s" %
                               r.stderr.decode("utf-8", "replace")[-300:])
        return transcribe_wav(wav)
    finally:
        try:
            os.remove(wav)
        except OSError:
            pass
