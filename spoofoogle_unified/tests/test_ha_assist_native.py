import unittest
from unittest.mock import patch
from types import SimpleNamespace

from ha_assist_native import AssistError, float_pcm_to_s16le, _to_native_wav


class NativeAssistAdapterTests(unittest.TestCase):
    def test_float_pcm_conversion_clamps_and_uses_little_endian(self):
        data = float_pcm_to_s16le([-2.0, -1.0, 0.0, 1.0, 2.0])
        self.assertEqual(len(data), 10)
        self.assertEqual(int.from_bytes(data[0:2], "little", signed=True), -32768)
        self.assertEqual(int.from_bytes(data[2:4], "little", signed=True), -32768)
        self.assertEqual(int.from_bytes(data[6:8], "little", signed=True), 32767)
        self.assertEqual(int.from_bytes(data[8:10], "little", signed=True), 32767)

    def test_empty_pcm_is_rejected(self):
        with self.assertRaises(AssistError):
            float_pcm_to_s16le([])

    @patch("ha_assist_native.subprocess.run")
    def test_tts_is_normalized_to_wav(self, run):
        wav = b"RIFF" + b"\x00" * 4 + b"WAVE" + b"\x00" * 64
        run.return_value = SimpleNamespace(returncode=0, stdout=wav, stderr=b"")
        self.assertEqual(_to_native_wav(b"mp3data"), wav)
        self.assertEqual(run.call_args.kwargs["timeout"], 35)

    @patch("ha_assist_native.subprocess.run")
    def test_invalid_tts_container_is_rejected(self, run):
        run.return_value = SimpleNamespace(returncode=0, stdout=b"not wav" * 10, stderr=b"")
        with self.assertRaises(AssistError):
            _to_native_wav(b"bad")

if __name__ == "__main__":
    unittest.main()
