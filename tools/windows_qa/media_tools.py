"""Reusable local media tools. All speech input comes from explicit files."""

import subprocess, asyncio, time, winsound
from pathlib import Path
import numpy as np

BASE = Path(__file__).parent


def child(args):
    p = subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=15,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if p.returncode:
        raise RuntimeError(p.stderr[-1200:])
    return p.stdout.strip()


def speech(mode, path, phrase="", rate=0):
    return child(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-File",
            str(BASE / "speech.ps1"),
            mode,
            str(path),
            phrase,
            str(rate),
        ]
    )


def speak(path, phrase, rate=0):
    if path.exists():
        raise FileExistsError(path)
    speech("speak", path, phrase, rate)


def transcribe(path):
    return speech("listen", path, "unused")


def clipboard_roundtrip(text):
    from system_clip import roundtrip

    return roundtrip(text)


async def ocr(image):
    from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.globalization import Language
    import winrt.windows.foundation.collections
    bmp = SoftwareBitmap.create_copy_from_buffer(
        image.convert("RGBA").tobytes("raw", "BGRA"),
        BitmapPixelFormat.BGRA8,
        *image.size,
    )
    try:
        return (
            await OcrEngine.try_create_from_language(Language("en-US")).recognize_async(
                bmp
            )
        ).text
    finally:
        bmp.close()


def match(image, patch):
    # Exact pixel template search, including duplicate rejection.
    a, b = np.array(image.convert("RGB")), np.array(patch.convert("RGB"))
    h, w = b.shape[:2]
    y, x = np.where(np.all(a == b[0, 0], axis=2))
    matches = [
        (int(j), int(i))
        for i, j in zip(y, x)
        if np.array_equal(a[i : i + h, j : j + w], b)
    ]
    if len(matches) != 1:
        raise ValueError(len(matches))
    return matches[0]


def play(path):
    winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_NODEFAULT)


async def record_private(source, dest):
    from winrt.windows.media.audio import AudioGraph, AudioGraphSettings
    from winrt.windows.media.render import AudioRenderCategory
    from winrt.windows.media.mediaproperties import (
        MediaEncodingProfile,
        AudioEncodingQuality,
    )
    from winrt.windows.storage import StorageFile
    import winrt.windows.media.transcoding
    import winrt.windows.foundation.collections
    """Capture the private graph's PCM mix. No microphone or desktop loopback."""
    dest.touch(exist_ok=False)
    graph = (
        await AudioGraph.create_async(AudioGraphSettings(AudioRenderCategory.MEDIA))
    ).graph
    if not graph:
        raise RuntimeError("audio graph unavailable")
    try:
        inp = (
            await graph.create_file_input_node_async(
                await StorageFile.get_file_from_path_async(str(source))
            )
        ).file_input_node
        profile = MediaEncodingProfile.create_wav(AudioEncodingQuality.HIGH)
        out = (
            await graph.create_file_output_node_async(
                await StorageFile.get_file_from_path_async(str(dest)), profile
            )
        ).file_output_node
        inp.add_outgoing_connection(out)
        graph.start()
        await asyncio.sleep(0.01)
        graph.stop()
        result = await out.finalize_async()
        if int(result):
            raise RuntimeError(str(result))
    finally:
        graph.close()
    limit_recording(dest, source)


def limit_recording(dest, source):
    import wave

    with wave.open(str(source)) as wav:
        seconds = wav.getnframes() / wav.getframerate()
    with wave.open(str(dest)) as wav:
        data = wav.readframes(round(seconds * wav.getframerate()))
        params = wav.getparams()
    with wave.open(str(dest), "wb") as wav:
        wav.setparams(params)
        wav.writeframes(data)


async def private_transfer(text):
    import winrt.windows.foundation.collections
    from winrt.windows.applicationmodel.datatransfer import DataPackage

    package = DataPackage()
    package.set_text(text)
    return await package.get_view().get_text_async()

def capture_guest_output(source, destination, *, sandbox=False):
    """Record only the private test VM's virtual speaker endpoint."""
    import pyaudiowpatch as pa
    import wave
    frames=[]
    def capture(data, count, timing, flags):
        frames.append(data)
        return None, pa.paContinue
    with pa.PyAudio() as api:
        endpoint=api.get_default_wasapi_loopback()
        expected = "Remote Audio" if sandbox else "High Definition Audio Device"
        if not endpoint["isLoopbackDevice"] or expected not in endpoint["name"]:
            raise RuntimeError("Expected the lab speaker loopback")
        channels=endpoint["maxInputChannels"]
        rate=int(endpoint["defaultSampleRate"])
        with api.open(format=pa.paInt16, channels=channels, rate=rate, input=True,
                      input_device_index=endpoint["index"],frames_per_buffer=512,
                      stream_callback=capture):
            time.sleep(.15)
            play(source)
            time.sleep(.18)
    if not frames:
        raise RuntimeError("No loopback frames")
    with wave.open(str(destination),"wb") as output:
        output.setparams((channels,2,rate,0,"NONE",""))
        output.writeframes(b"".join(frames))
    return endpoint["name"]
