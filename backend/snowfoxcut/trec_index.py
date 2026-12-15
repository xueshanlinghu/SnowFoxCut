"""Read the common Camtasia MP4 layout without starting a decoder.

Only accept unedited AVC/AAC sample tables with an unambiguous clock. Other
layouts still go through ffprobe for validation, never a video conversion.
"""

import io
import struct
from itertools import islice

from .cursor import boxes


def _children(data):
    with io.BytesIO(data) as f:
        for kind, start, end in boxes(f, 0, len(data)):
            yield kind, memoryview(data)[start:end]


def _one(data, tag):
    (item,) = (payload for key, payload in _children(data) if key == tag)
    return item


def _duration(mdhd):
    version = mdhd[0]
    if version == 1:
        rate, duration = struct.unpack_from(">IQ", mdhd, 20)
    elif version == 0:
        rate, duration = struct.unpack_from(">II", mdhd, 12)
    else:
        raise ValueError
    if not rate or not duration:
        raise ValueError
    return duration / rate


def _track(trak, index):
    if any(kind == b"edts" for kind, _ in _children(trak)):
        raise ValueError
    media = _one(trak, b"mdia")
    handler = _one(media, b"hdlr")[8:12]
    table = _one(_one(media, b"minf"), b"stbl")
    if any(kind == b"ctts" for kind, _ in _children(table)):
        raise ValueError
    entry = _one(table, b"stsd")
    if struct.unpack_from(">I", entry, 4)[0] != 1:
        raise ValueError
    stream = {
        "index": index,
        "start_time": 0,
        "duration": round(_duration(_one(media, b"mdhd")), 6),
    }
    if handler == b"vide":
        avc = _one(entry[8:], b"avc1")
        config = _one(avc[78:], b"avcC")
        # AVC High profile, one SPS with 4:2:0 chroma and 8-bit luma/chroma.
        if not (
            len(config) > 14
            and config[0:2] == b"\x01\x64"
            and config[5] & 31 == 1
            and config[8] & 31 == 7
            and config[9] == 100
            and config[12] & 0xFC == 0xAC
        ):
            raise ValueError
        stream.update(
            codec_type="video", codec_name="h264", pix_fmt="yuv420p", profile="High"
        )
    elif handler == b"soun":
        audio = _one(entry[8:], b"mp4a")
        esds = _one(audio[28:], b"esds")
        # Camtasia's MPEG-4 AudioSpecificConfig for AAC-LC, 44.1 kHz stereo.
        if not (
            esds[17:19] == b"\x40\x15"
            and esds[30:37] == b"\x05\x80\x80\x80\x02\x12\x10"
        ):
            raise ValueError
        stream.update(codec_type="audio", codec_name="aac", profile="LC")
    else:
        raise ValueError
    return stream


def inspect(path):
    try:
        with path.open("rb") as f:
            size = path.stat().st_size
            top = list(islice(boxes(f, 0, size), 8))
            if [k for k, _, _ in top] != [
                b"ftyp",
                b"free",
                b"mdat",
                b"moov",
                b"free",
                b"TSCR",
                b"TSCM",
            ]:
                return None
            _, start, end = top[3]
            if end - start > 16 * 1024 * 1024:
                return None
            f.seek(start)
            header = f.read(end - start)
        tracks = [v for key, v in _children(header) if key == b"trak"]
        if len(tracks) != 2:
            return None
        streams = [_track(t, i) for i, t in enumerate(tracks)]
        if [s["codec_type"] for s in streams] != ["video", "audio"]:
            return None
        return {
            "path": str(path),
            "video": True,
            "audio": [1],
            "streams": streams,
            "duration": max(s["duration"] for s in streams),
            "videoBytes": end,
        }
    except (ValueError, IndexError, struct.error):
        return None
