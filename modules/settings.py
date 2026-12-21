import json
import os

DEFAULTS = {
    "output_folder": "",  # Empty for SimpleScreenRecorder in the Windows Videos folder
    "monitor": 0,  # 0 for the main one
    "brightness": 100,
    "show_cursor": True,
    "output_device": "",  # Name, because indexes change; empty for the Windows default
    "output_volume": 100,
    "output_muted": False,
    "input_device": "",
    "input_volume": 100,
    "input_muted": False,
    "audio_tracks": "combine",
    "format": "mp4",
    "video_codec": "h264",
    "audio_codec": "mp3",
    "fps": 30,
    "resolution": 0,  # Video height, 0 for the original
    "compress": False,
    "compress_quality": 50,
    "compress_resolution": 1080,
    "compress_codec": "h264",
    "compress_audio": 128,  # kbit/s
}
CHOICES = {
    "audio_tracks": ("combine", "mixed", "separate"),
    "format": ("mp4", "mkv"),
    "video_codec": ("h264", "h265", "mpeg4"),
    "audio_codec": ("mp3", "aac"),
    "fps": (30, 60),
    "resolution": (0, 1440, 1080, 720),
    "compress_quality": range(101),
    "compress_resolution": (0, 1440, 1080, 720, 480),
    "compress_codec": ("h264", "h265"),
    "compress_audio": (64, 96, 128, 192),
    "brightness": range(50, 151),
    "output_volume": range(101),
    "input_volume": range(101),
}


def load(path):
    """Return the saved settings, with defaults for anything missing or invalid."""
    settings = dict(DEFAULTS)
    try:
        with open(path, encoding="utf-8") as file:
            saved = json.load(file)
    except (OSError, ValueError):
        return settings
    if isinstance(saved, dict):
        for key, default in DEFAULTS.items():
            value = saved.get(key)
            if type(value) is type(default) and value in CHOICES.get(key, (value,)):
                settings[key] = value
    return settings


def save(path, settings):
    """Write the settings, never leaving a half-written file behind."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = f"{path}.tmp"
    with open(temporary, "w", encoding="utf-8") as file:
        json.dump(settings, file, indent=4, ensure_ascii=False)
    os.replace(temporary, path)
