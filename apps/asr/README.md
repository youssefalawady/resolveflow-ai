# ResolveFlow ASR (local GPU service)

Speech recognition for the voice channel, with
[NVIDIA Nemotron 3.5 ASR streaming 0.6B](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b)
(OpenMDW-1.1 license, Arabic `ar-AR` and English `en-US`).

`POST /transcribe` takes a WAV file (any sample rate, mono or stereo, at most 60 s) and returns:

```json
{"best": "...", "language": "ar", "arabic": "...", "english": "...", "seconds": 4.1, "ms": 180, "voice": "female", "model": "..."}
```

The audio is transcribed twice, as Arabic and as English; the fuller reading is `best`. The model
writes a whole sentence in one script, so mixed Egyptian Arabic and English comes out with the
English words spelled in Arabic letters. Both readings go to the Intake agent, which reads them
together. Audio is not stored.

`voice` is `"male"`, `"female"` or `null` (unsure), from the pitch of the voice (`pitch.py`; numpy,
no model). The assistant uses it only to pick Arabic word forms, such as تحب or تحبي. It is a guess:
the customer's own words come first, and between 150 and 180 Hz it says nothing.

## Run it (WSL2 Ubuntu with an NVIDIA GPU)

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh          # once
uv venv --python 3.12 ~/rf-asr && source ~/rf-asr/bin/activate
uv pip install --index-url https://download.pytorch.org/whl/cu128 torch   # CUDA 12.8 (Blackwell)
uv pip install -e "apps/asr[dev]"
python -m resolveflow_asr.app        # downloads the model once (~5 GB), listens on 127.0.0.1:8766
```

Then start the API with `ASR_URL=http://127.0.0.1:8766`. It listens on localhost only and has no
authentication, so never expose the port.

Measured on an RTX 5080 Laptop GPU: about 1.2 GB of VRAM; 0.1 to 0.5 s per sentence for both
readings. Accuracy notes are in `docs/STATUS.md`.

## Tests

`pytest apps/asr/tests` covers the language choice and the pitch check, and needs no GPU. CI does not run this package.

## Spoken replies (TTS)

`resolveflow_asr.tts` serves `POST /speak` (`{"text": "...", "language": "ar"|"en"}` -> WAV,
22.05 kHz) with [NVIDIA Magpie TTS Multilingual 357M](https://huggingface.co/nvidia/magpie_tts_multilingual_357m)
(NVIDIA Open Model License), speaker Leo, on 127.0.0.1:8767. It needs NeMo, so it runs in its own
environment:

```bash
sudo apt install -y build-essential cmake      # NeMo builds C/C++ extensions
uv venv --python 3.12 ~/rf-tts && source ~/rf-tts/bin/activate
uv pip install --index-url https://download.pytorch.org/whl/cu128 torch torchaudio
uv pip install "nemo_toolkit[tts] @ git+https://github.com/NVIDIA/NeMo.git@main" kaldialign peft num2words fastapi "uvicorn[standard]" soundfile
python -m resolveflow_asr.tts                 # downloads the model once
```

Notes from trying it (17 December 2026, RTX 5080 Laptop):
- NeMo's language table has no `ar` entry, so Arabic fell back to the English tokenizer and came
  out as silence or noise. The service maps `ar` to the checkpoint's `arabic_MSA_chartokenizer`.
- Arabic replies that name English products are spoken piece by piece in each language; numbers
  become words first (long ones digit by digit); case references are not read out.
- NeMo text normalization made Arabic slightly worse, so it is off.
- Speed is about real time (a 10 s reply takes about 10 s); about 3.3 GB of VRAM. Clients should
  request one sentence at a time and play each as it arrives.
- Checked by sending the audio back through the ASR: the words come back nearly intact. The
  Arabic is Modern Standard, not Egyptian.

`pytest apps/asr/tests` runs the text preparation tests only where `num2words` is installed.
