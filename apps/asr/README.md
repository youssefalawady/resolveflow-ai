# ResolveFlow ASR (local GPU service)

Speech recognition for the voice channel, with
[NVIDIA Nemotron 3.5 ASR streaming 0.6B](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b)
(OpenMDW-1.1 license, Arabic `ar-AR` and English `en-US`).

`POST /transcribe` takes a WAV file (any sample rate, mono or stereo, at most 60 s) and returns:

```json
{"best": "...", "language": "ar", "arabic": "...", "english": "...", "seconds": 4.1, "ms": 180, "model": "..."}
```

The audio is transcribed twice, as Arabic and as English; the fuller reading is `best`. The model
writes a whole sentence in one script, so mixed Egyptian Arabic and English comes out with the
English words spelled in Arabic letters. Both readings go to the Intake agent, which reads them
together. Audio is not stored.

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

`pytest apps/asr/tests` covers the language choice and needs no GPU. CI does not run this package.
