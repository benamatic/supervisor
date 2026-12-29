"""Offline, guest-local OCR and constrained file recognition for Sandbox."""
from pathlib import Path
import wave
import numpy as np


def recognize(image):
    import tesserocr
    with tesserocr.PyTessBaseAPI(path=str(Path(__file__).parent/"dependencies"), lang="eng",
                                psm=tesserocr.PSM.SINGLE_LINE) as api:
        api.SetImage(image)
        return api.GetUTF8Text().strip()


def transcribe(path, phrases):
    from pocketsphinx import Decoder
    with wave.open(str(path)) as wav:
        if wav.getsampwidth() != 2 or wav.getnchannels() != 1:
            raise ValueError("Expected a mono 16-bit speech sample")
        rate = wav.getframerate()
        data = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
    pcm = np.interp(np.arange(0, len(data), rate/16000), np.arange(len(data)), data).astype("<i2")
    decoder = Decoder(lm=None, loglevel="ERROR")
    grammar = "#JSGF V1.0; grammar phrases; public <word> = " + " | ".join(phrases) + ";"
    decoder.add_jsgf_string("phrases", grammar)
    decoder.activate_search("phrases")
    decoder.start_utt()
    decoder.process_raw(pcm.tobytes(), False, True)
    decoder.end_utt()
    result = decoder.hyp()
    if not result:
        raise ValueError("No speech recognized")
    return result.hypstr
