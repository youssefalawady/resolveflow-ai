"""Does a voice sound male or female, from a small speech model instead of pitch alone.

The network is ECAPA-TDNN with a two-way output, as published by JaesungHuh/voice-gender-classifier
(MIT; 62 MB; based on TaoRuijie/ECAPA-TDNN). Only its weights are loaded, from a local folder. It
runs on the CPU so the speech recogniser keeps the GPU. Like pitch.py it is a guess used only to
pick Arabic word forms: it must never decide who somebody is.
"""

from pathlib import Path

import numpy as np
import torch
from safetensors.torch import load_file
from torch import Tensor, nn

from resolveflow_asr.pitch import Voice

RATE = 16000
MIN_SECONDS, MAX_SECONDS = 0.4, 8.0  # of speech, pauses not counted
SURE = 0.8  # below this the answer is "unsure"


class _Squeeze(nn.Module):
    def __init__(self, channels: int) -> None:
        super().__init__()
        self.se = nn.Sequential(
            nn.AdaptiveAvgPool1d(1),
            nn.Conv1d(channels, 128, 1),
            nn.ReLU(),
            nn.Conv1d(128, channels, 1),
            nn.Sigmoid(),
        )

    def forward(self, x: Tensor) -> Tensor:
        return x * self.se(x)


class _Block(nn.Module):
    def __init__(self, channels: int, dilation: int) -> None:
        super().__init__()
        self.width = channels // 8
        self.conv1 = nn.Conv1d(channels, channels, 1)
        self.bn1 = nn.BatchNorm1d(channels)
        self.convs = nn.ModuleList(
            nn.Conv1d(self.width, self.width, 3, dilation=dilation, padding=dilation)
            for _ in range(7)
        )
        self.bns = nn.ModuleList(nn.BatchNorm1d(self.width) for _ in range(7))
        self.conv3 = nn.Conv1d(channels, channels, 1)
        self.bn3 = nn.BatchNorm1d(channels)
        self.se = _Squeeze(channels)

    def forward(self, x: Tensor) -> Tensor:
        parts = torch.split(self.bn1(torch.relu(self.conv1(x))), self.width, 1)
        done: list[Tensor] = []
        for part, conv, norm in zip(parts, self.convs, self.bns, strict=False):
            done.append(norm(torch.relu(conv(done[-1] + part if done else part))))
        out = self.bn3(torch.relu(self.conv3(torch.cat([*done, parts[7]], 1))))
        return self.se(out) + x


class _Network(nn.Module):
    def __init__(self, channels: int = 1024) -> None:
        super().__init__()
        self.conv1 = nn.Conv1d(80, channels, 5, padding=2)
        self.bn1 = nn.BatchNorm1d(channels)
        self.layer1 = _Block(channels, 2)
        self.layer2 = _Block(channels, 3)
        self.layer3 = _Block(channels, 4)
        self.layer4 = nn.Conv1d(3 * channels, 1536, 1)
        self.attention = nn.Sequential(
            nn.Conv1d(4608, 256, 1),
            nn.ReLU(),
            nn.BatchNorm1d(256),
            nn.Tanh(),
            nn.Conv1d(256, 1536, 1),
            nn.Softmax(dim=2),
        )
        self.bn5 = nn.BatchNorm1d(3072)
        self.fc6 = nn.Linear(3072, 192)
        self.bn6 = nn.BatchNorm1d(192)
        self.fc7 = nn.Linear(192, 2)

    def forward(self, bands: Tensor) -> Tensor:
        x = self.bn1(torch.relu(self.conv1(bands)))
        x1 = self.layer1(x)
        x2 = self.layer2(x + x1)
        x3 = self.layer3(x + x1 + x2)
        x = torch.relu(self.layer4(torch.cat((x1, x2, x3), 1)))
        spread = torch.sqrt(torch.var(x, dim=2, keepdim=True).clamp(min=1e-4))
        whole = torch.cat((x, x.mean(2, keepdim=True).expand_as(x), spread.expand_as(x)), 1)
        weight = self.attention(whole)
        mean = (x * weight).sum(2)
        deviation = torch.sqrt(((x**2 * weight).sum(2) - mean**2).clamp(min=1e-4))
        x = self.fc6(self.bn5(torch.cat((mean, deviation), 1)))
        result: Tensor = self.fc7(torch.relu(self.bn6(x)))
        return result


def mel_filters() -> np.ndarray:
    """80 triangles, evenly spaced on the HTK mel scale from 20 to 7600 Hz, over 257 FFT bins."""
    low, high = (2595 * np.log10(1 + hertz / 700) for hertz in (20.0, 7600.0))
    edges = 700 * (10 ** (np.linspace(low, high, 82) / 2595) - 1)
    bins = np.linspace(0, RATE / 2, 257)[:, None]
    up = (bins - edges[:-2]) / (edges[1:-1] - edges[:-2])
    down = (edges[2:] - bins) / (edges[2:] - edges[1:-1])
    return np.maximum(0, np.minimum(up, down)).T.astype(np.float32)


def speech(audio: np.ndarray) -> np.ndarray:
    """The audio without its silent parts, in pieces of 20 ms."""
    pieces = audio[: len(audio) // 320 * 320].reshape(-1, 320)
    if not len(pieces):
        return audio[:0]
    level = np.sqrt((pieces.astype(np.float64) ** 2).mean(axis=1))
    loud = level > max(0.05 * float(np.percentile(level, 95)), 1e-3)
    # Keep a little around each loud piece, so that quiet consonants stay.
    near = np.convolve(loud, np.ones(5), "same") > 0
    return pieces[near].reshape(-1) if loud.sum() * 0.02 >= MIN_SECONDS else audio[:0]


class VoiceModel:
    def __init__(self, folder: Path) -> None:
        self.network = _Network()
        self.network.load_state_dict(load_file(folder / "model.safetensors"))
        self.network.eval()
        self.filters = torch.from_numpy(mel_filters())
        self.window = torch.hamming_window(400)

    def female(self, audio: np.ndarray) -> float | None:
        """How likely (0 to 1) the voice sounds female; None for too little speech."""
        audio = speech(audio)[: int(MAX_SECONDS * RATE)]
        if not len(audio):
            return None
        x = torch.from_numpy(np.ascontiguousarray(audio, np.float32))
        x = torch.cat((x[:1], x[1:] - 0.97 * x[:-1]))
        with torch.inference_mode():
            spectrum = torch.stft(
                x, 512, 160, 400, self.window, center=True, pad_mode="reflect", return_complex=True
            )
            bands = (self.filters @ spectrum.abs() ** 2 + 1e-6).log()
            bands = bands - bands.mean(-1, keepdim=True)
            return float(torch.softmax(self.network(bands[None]), 1)[0, 1])

    def voice(self, audio: np.ndarray) -> Voice | None:
        female = self.female(audio)
        if female is None or 1 - SURE < female < SURE:
            return None
        return "female" if female >= SURE else "male"
