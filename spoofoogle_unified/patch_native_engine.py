#!/usr/bin/env python3
"""Apply the pinned HA Assist adapter integration to upstream native_engine.py.

The script is intentionally strict: if upstream changes, it stops instead of
silently producing a half-patched voice engine.
"""
from pathlib import Path
import sys

def replace_once(source: str, old: str, new: str, label: str) -> str:
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"Cannot patch {label}: expected one anchor, found {count}")
    return source.replace(old, new, 1)

def patch(source: str) -> str:
    source = replace_once(
        source,
        "from faster_whisper import WhisperModel\n",
        "from faster_whisper import WhisperModel\nfrom ha_assist_native import process_pcm as ha_process_pcm\n",
        "HA Assist adapter import",
    )

    old_init = """        self.lock = threading.Lock()
        from speech_worker import SpeechWorker
        self.speech_worker=SpeechWorker()
        self.speech_worker.warm()
        from ha_local_assist import warm as warm_local_assist
        warm_local_assist(ROOT)
        backend_file=ROOT/'assistant_backend.json'
        if backend_file.exists() and json.loads(backend_file.read_text(encoding='utf-8-sig')).get('backend')=='codex':
            from codex_session import warm
            warm()
        self.header = (SOURCE / 'mic_flac_header.bin').read_bytes()
        self.whisper_model_name=load_speech_preferences(ROOT)['whisper_model']
        model_path=ROOT.parent/'models'/('whisper-'+self.whisper_model_name)
        self.model = WhisperModel(str(model_path), device='cpu', compute_type='int8',
                                  local_files_only=True, cpu_threads=max(1,min(4,os.cpu_count() or 1)))
        # Load inference kernels and the local VAD before accepting voice turns.
        import numpy as np
        silence=np.zeros(16000,dtype='float32')
        warm_segments,_=self.model.transcribe(silence,language=transcription_language(load_speech_preferences(ROOT)),beam_size=1,
            max_new_tokens=1,temperature=0,compression_ratio_threshold=None,
            log_prob_threshold=None,vad_filter=False)
        list(warm_segments)
        get_speech_timestamps(silence,sampling_rate=16000)
"""
    new_init = """        self.lock = threading.Lock()
        self.ha_assist_mode = os.environ.get('SPOOFOOGLE_HA_ASSIST', '0') == '1'
        self.ha_conversation_id = None
        self.header = (SOURCE / 'mic_flac_header.bin').read_bytes()
        if self.ha_assist_mode:
            # HA owns STT, conversation and TTS. Do not initialize local Whisper/Piper.
            self.speech_worker = None
            self.model = None
        else:
            from speech_worker import SpeechWorker
            self.speech_worker=SpeechWorker()
            self.speech_worker.warm()
            from ha_local_assist import warm as warm_local_assist
            warm_local_assist(ROOT)
            backend_file=ROOT/'assistant_backend.json'
            if backend_file.exists() and json.loads(backend_file.read_text(encoding='utf-8-sig')).get('backend')=='codex':
                from codex_session import warm
                warm()
            self.whisper_model_name=load_speech_preferences(ROOT)['whisper_model']
            model_path=ROOT.parent/'models'/('whisper-'+self.whisper_model_name)
            self.model = WhisperModel(str(model_path), device='cpu', compute_type='int8',
                                      local_files_only=True, cpu_threads=max(1,min(4,os.cpu_count() or 1)))
        # Keep the native VAD warm; HA Assist performs speech recognition itself.
        import numpy as np
        silence=np.zeros(16000,dtype='float32')
        if not self.ha_assist_mode:
            warm_segments,_=self.model.transcribe(silence,language=transcription_language(load_speech_preferences(ROOT)),beam_size=1,
                max_new_tokens=1,temperature=0,compression_ratio_threshold=None,
                log_prob_threshold=None,vad_filter=False)
            list(warm_segments)
        get_speech_timestamps(silence,sampling_rate=16000)
"""
    source = replace_once(source, old_init, new_init, "Engine.__init__ HA mode")

    old_stt = """                with ProcessingHeartbeat(tracked,stream) as heartbeat:
                    segments, _ = self.model.transcribe(pcm, language=transcription_language(load_speech_preferences(ROOT)), beam_size=load_speech_preferences(ROOT)['whisper_beam_size'],
                        temperature=0, max_new_tokens=128, condition_on_previous_text=False,
                        initial_prompt=load_speech_preferences(ROOT)['whisper_prompt'],
                        vad_filter=False)
                    segments = list(segments)
                    check_cancelled()
"""
    new_stt = """                ha_result = None
                with ProcessingHeartbeat(tracked,stream) as heartbeat:
                    if self.ha_assist_mode:
                        ha_result = ha_process_pcm(pcm, sample_rate=16000,
                                                   conversation_id=self.ha_conversation_id)
                        self.ha_conversation_id = ha_result.get('conversation_id') or self.ha_conversation_id
                        segments = []
                    else:
                        segments, _ = self.model.transcribe(pcm, language=transcription_language(load_speech_preferences(ROOT)), beam_size=load_speech_preferences(ROOT)['whisper_beam_size'],
                            temperature=0, max_new_tokens=128, condition_on_previous_text=False,
                            initial_prompt=load_speech_preferences(ROOT)['whisper_prompt'],
                            vad_filter=False)
                        segments = list(segments)
                    check_cancelled()
"""
    source = replace_once(source, old_stt, new_stt, "native STT dispatch")

    source = replace_once(
        source,
        "                    recognized_text = ' '.join(segment.text for segment in segments).strip()\n",
        "                    recognized_text = ha_result['transcript'] if ha_result else ' '.join(segment.text for segment in segments).strip()\n",
        "recognized transcript source",
    )
    source = replace_once(
        source,
        "                    native_probe=consume_native_timer_probe(question,ROOT) if not uncertain else None\n",
        "                    native_probe=consume_native_timer_probe(question,ROOT) if not uncertain and not ha_result else None\n",
        "disable duplicate native timer action in HA mode",
    )
    source = replace_once(
        source,
        "                            response = answer(question, history=history,retry_transcription=retry_transcription)\n",
        "                            response = ha_result['text'] if ha_result else answer(question, history=history,retry_transcription=retry_transcription)\n",
        "HA response dispatch",
    )
    source = replace_once(
        source,
        """                    if getattr(self,'speech_worker',None) is not None:
                        self.speech_worker.speak(text_path,wav_path)
                    else:
""",
        """                    if ha_result:
                        wav_path.write_bytes(ha_result['wav_audio'])
                    elif getattr(self,'speech_worker',None) is not None:
                        self.speech_worker.speak(text_path,wav_path)
                    else:
""",
        "HA TTS WAV delivery",
    )
    source = replace_once(
        source,
        "                    report['tts_voice']=getattr(getattr(self,'speech_worker',None),'voice_id',None)\n",
        "                    report['tts_voice']='Home Assistant Assist pipeline' if ha_result else getattr(getattr(self,'speech_worker',None),'voice_id',None)\n",
        "HA TTS diagnostics",
    )
    return source


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: patch_native_engine.py /path/to/app/native_engine.py")
    path = Path(sys.argv[1])
    original = path.read_text(encoding="utf-8")
    updated = patch(original)
    path.write_text(updated, encoding="utf-8")
    print("Patched native_engine.py for HA Assist STT/agent/TTS.")

if __name__ == "__main__":
    main()
