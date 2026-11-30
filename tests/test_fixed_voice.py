"""The narration and channel-intro voice is fixed to HoaiMy (spec §6)."""
import json
import tempfile
import unittest
from pathlib import Path

from config.settings import TTS_VOICE, Settings
from config.validation import validate_settings
from media.channel_intro import channel_intro_voice


class FixedVoiceTests(unittest.TestCase):
    def test_constant(self):
        self.assertEqual(TTS_VOICE, "vi-VN-HoaiMyNeural")

    def test_old_config_voice_is_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps({"tts_voice": "vi-VN-NamMinhNeural",
                                        "channel_intro_voice": "vi-VN-NamMinhNeural"}), encoding="utf-8")
            settings = Settings.load(path)
        self.assertEqual(channel_intro_voice(settings), TTS_VOICE)
        self.assertNotIn("tts_voice", settings.to_dict())
        self.assertNotIn("channel_intro_voice", settings.to_dict())

    def test_voice_settings_are_rejected(self):
        for key in ("tts_voice", "channel_intro_voice"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_settings({key: "vi-VN-NamMinhNeural"})

    def test_tts_processor_uses_fixed_voice(self):
        import inspect
        from pipeline import media_service
        source = inspect.getsource(media_service._processor)
        self.assertIn("voice=TTS_VOICE", source)


if __name__ == "__main__":
    unittest.main()
