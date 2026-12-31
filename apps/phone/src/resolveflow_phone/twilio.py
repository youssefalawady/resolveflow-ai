"""A Twilio phone number answered by the assistant. No phone is connected to this PC.

Twilio asks POST /voice what to do with a call and is told to open a two-way audio stream to
/media. This small server is the only thing the tunnel exposes: the ResolveFlow API, whose demo
routes have no real sign-in, stays on this PC.

python -m resolveflow_phone.twilio                 answer calls to the number
python -m resolveflow_phone.twilio --dial NUMBER   also call an Egyptian mobile

While it runs, the store page on this PC can ask for a call too (build_desk, never tunnelled).
"""

import argparse
import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import logging
import os
import queue
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Annotated, Any
from urllib.parse import parse_qsl
from xml.sax.saxutils import quoteattr

import httpx2 as httpx
import numpy as np
import soxr
from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, ConfigDict, StringConstraints

from resolveflow_phone.api import Api
from resolveflow_phone.call import PhoneCall
from resolveflow_phone.mobile import egyptian_mobile

logger = logging.getLogger(__name__)

RATE = 8000
FRAME = 512
PORT = 8030
DESK_PORT = 8031
REDIAL_S = 30
MAX_CALL_S = 15 * 60  # calls cost money
MAX_CALLS = 2
TUNNEL_WAIT_S = 15 * 60
TWILIO = "https://api.twilio.com"
TUNNEL_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


# --- G.711 mu-law, the telephone network's sound format ---


def _mulaw_table() -> np.ndarray:
    code = ~np.arange(256, dtype=np.uint8)
    size = (((code & 0x0F).astype(np.int32) << 3) + 0x84) << ((code & 0x70) >> 4)
    return (np.where(code & 0x80, 0x84 - size, size - 0x84) / 32768).astype(np.float32)


DECODED = _mulaw_table()


def from_mulaw(data: bytes) -> np.ndarray:
    return DECODED[np.frombuffer(data, dtype=np.uint8)]


def to_mulaw(audio: np.ndarray) -> bytes:
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int32)
    size = np.minimum(np.abs(pcm), 32635) + 0x84
    exponent = np.floor(np.log2(size)).astype(np.int32) - 7
    mantissa = (size >> (exponent + 3)) & 0x0F
    sign = np.where(pcm < 0, 0x80, 0)
    return (~(sign | (exponent << 4) | mantissa) & 0xFF).astype(np.uint8).tobytes()


# --- one call ---


class TwilioLine:
    """The call's audio. The conversation runs in a thread; the socket stays with asyncio."""

    rate = RATE

    def __init__(self, stream: str, send: Callable[[dict[str, Any]], None]) -> None:
        self.stream = stream
        self.send = send
        self.heard: queue.Queue[np.ndarray | None] = queue.Queue()
        self.waiting = np.zeros(0, dtype=np.float32)  # heard, but not a whole frame yet
        self.ended = threading.Event()
        self.finished: dict[str, threading.Event] = {}
        self.until = time.monotonic() + MAX_CALL_S

    # From the socket
    def media(self, payload: str) -> None:
        self.heard.put(from_mulaw(base64.b64decode(payload)))

    def mark(self, name: str) -> None:
        if name in self.finished:
            self.finished[name].set()

    def end(self) -> None:
        self.ended.set()
        self.heard.put(None)
        for played in list(self.finished.values()):
            played.set()

    # From the conversation
    def active(self) -> bool:
        return not self.ended.is_set() and time.monotonic() < self.until

    @contextmanager
    def listen(self) -> Iterator[Iterator[np.ndarray]]:
        # What they say while the assistant thinks waits here too: it used to be thrown away.
        def frames() -> Iterator[np.ndarray]:
            while self.active():
                try:
                    piece = self.heard.get(timeout=1.0)
                except queue.Empty:
                    continue
                if piece is None:
                    return
                yield from self._frames(piece)

        yield frames()

    def _frames(self, piece: np.ndarray) -> Iterator[np.ndarray]:
        self.waiting = np.concatenate([self.waiting, piece])
        while len(self.waiting) >= FRAME:
            frame, self.waiting = self.waiting[:FRAME], self.waiting[FRAME:]
            yield frame

    def _talking(self, heard: Callable[[np.ndarray], bool]) -> bool:
        """Whether the caller has started to talk, from what came in since the last look."""
        with contextlib.suppress(queue.Empty):
            while (piece := self.heard.get_nowait()) is not None:
                # Every frame is passed on, so that none of their words is lost.
                if any([heard(frame) for frame in self._frames(piece)]):
                    return True
        return False

    def mutter(self, audio: np.ndarray, rate: int) -> None:
        """A short sound while a reply is being made; the reply follows it."""
        self._send_sound(soxr.resample(audio, rate, RATE))

    def play(
        self, pieces: Iterator[np.ndarray], rate: int, heard: Callable[[np.ndarray], bool]
    ) -> None:
        """Send each piece on as soon as it is made: the caller hears the start at once.

        Stops when heard, given what the caller sends meanwhile, says that they are talking.
        """
        if self._talking(heard):
            return self._send("clear")
        resampler = soxr.ResampleStream(rate, RATE, 1, dtype="float32")
        sent = 0
        for piece in pieces:
            sent += self._send_sound(resampler.resample_chunk(piece))
            if self._talking(heard):
                return self._send("clear")  # Twilio drops what it has not played yet
        sent += self._send_sound(resampler.resample_chunk(np.zeros(0, np.float32), last=True))
        name = f"reply-{len(self.finished)}"
        played = self.finished[name] = threading.Event()
        self._send("mark", mark={"name": name})  # comes back once the caller has heard it all
        until = time.monotonic() + sent / RATE + 5
        while self.active() and not played.wait(0.05) and time.monotonic() < until:
            if self._talking(heard):
                return self._send("clear")
        return None

    def _send_sound(self, audio: np.ndarray) -> int:
        sound = to_mulaw(audio)
        for start in range(0, len(sound), RATE):
            payload = base64.b64encode(sound[start : start + RATE]).decode()
            self._send("media", media={"payload": payload})
        return len(sound)

    def _send(self, event: str, **more: Any) -> None:
        if self.active():
            self.send({"event": event, "streamSid": self.stream, **more})


# --- the server Twilio talks to ---


def signature(token: str, url: str, form: dict[str, str]) -> str:
    text = url + "".join(key + form[key] for key in sorted(form))
    return base64.b64encode(hmac.new(token.encode(), text.encode(), hashlib.sha1).digest()).decode()


def build_app(
    auth_token: str,
    public_url: Callable[[], str],
    api: Callable[[str], Api],
    show: Callable[[str], None] = lambda text: None,
) -> FastAPI:
    """api gives the ResolveFlow client for one call, named by its Twilio call id."""
    app = FastAPI(title="ResolveFlow phone", docs_url=None, redoc_url=None, openapi_url=None)
    expected: dict[str, float] = {}  # calls Twilio announced whose audio has not come yet
    running: set[str] = set()

    @app.post("/voice")
    async def voice(request: Request) -> Response:
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > 20_000:
                raise HTTPException(status_code=413)
        form = dict(parse_qsl(body.decode(errors="replace"), keep_blank_values=True))
        given = request.headers.get("x-twilio-signature", "")
        wanted = signature(auth_token, f"{public_url()}/voice", form)
        if not hmac.compare_digest(given.encode(), wanted.encode()) or not form.get("CallSid"):
            raise HTTPException(status_code=403)
        if len(running) >= MAX_CALLS:
            reply = '<Response><Reject reason="busy"/></Response>'
        else:
            expected[form["CallSid"]] = time.monotonic()
            url = quoteattr(public_url().replace("https://", "wss://") + "/media")
            reply = f"<Response><Connect><Stream url={url}/></Connect></Response>"
        return Response(reply, media_type="text/xml")

    @app.websocket("/media")
    async def media(socket: WebSocket) -> None:
        await socket.accept()
        loop = asyncio.get_running_loop()
        line: TwilioLine | None = None
        talk: asyncio.Task[None] | None = None
        sid = ""

        def send(message: dict[str, Any]) -> None:
            with contextlib.suppress(Exception):  # the caller may have just hung up
                asyncio.run_coroutine_threadsafe(
                    socket.send_text(json.dumps(message)), loop
                ).result(10)

        async def converse(open_line: TwilioLine) -> None:
            try:
                await asyncio.to_thread(lambda: PhoneCall(open_line, api(sid), show=show).run())
            except Exception as error:  # noqa: BLE001 - the kind only, never the caller's words
                logger.warning("A call failed: %s", type(error).__name__)
            open_line.end()
            with contextlib.suppress(Exception):
                await socket.close()  # Twilio hangs up when the stream closes

        try:
            while True:
                message = json.loads(
                    await asyncio.wait_for(socket.receive_text(), None if line else 10)
                )
                event = message.get("event")
                if event == "start" and line is None:
                    # Only a call that Twilio just announced, with its signature, and only once.
                    announced = expected.pop(str(message["start"]["callSid"]), None)
                    if announced is None or time.monotonic() - announced > 60:
                        break
                    sid = message["start"]["callSid"]
                    running.add(sid)
                    line = TwilioLine(message["start"]["streamSid"], send)
                    talk = asyncio.create_task(converse(line))
                elif event == "media" and line:
                    line.media(message["media"]["payload"])
                elif event == "mark" and line:
                    line.mark(message["mark"]["name"])
                elif event == "stop":
                    break
        except (WebSocketDisconnect, RuntimeError, TimeoutError, KeyError, ValueError):
            pass
        finally:
            if line:
                line.end()
            if talk:
                await talk
            running.discard(sid)
            with contextlib.suppress(Exception):
                await socket.close()

    return app


# --- the Twilio account ---


class NotPlaced(RuntimeError):
    """Twilio refused to place a call. Its message can hold the number: never log it."""


class Account:
    def __init__(self, sid: str, token: str, transport: httpx.BaseTransport | None = None) -> None:
        self.base = f"/2010-04-01/Accounts/{sid}"
        self.http = httpx.Client(
            base_url=TWILIO, auth=(sid, token), timeout=20, transport=transport
        )

    def number(self, wanted: str | None) -> dict[str, Any]:
        response = self.http.get(f"{self.base}/IncomingPhoneNumbers.json")
        if response.status_code == 401:
            raise SystemExit("Twilio refused the Account SID or Auth Token.")
        response.raise_for_status()
        numbers = response.json()["incoming_phone_numbers"]
        if wanted:
            numbers = [n for n in numbers if n["phone_number"] == wanted]
        if not numbers:
            raise SystemExit("No phone number on this Twilio account. Buy one with Voice first.")
        if len(numbers) > 1:
            listed = ", ".join(n["phone_number"] for n in numbers)
            raise SystemExit(f"Several numbers: {listed}. Set TWILIO_NUMBER to one of them.")
        return dict(numbers[0])

    def answer_at(self, number_sid: str, url: str) -> None:
        self.http.post(
            f"{self.base}/IncomingPhoneNumbers/{number_sid}.json",
            data={"VoiceUrl": url, "VoiceMethod": "POST"},
        ).raise_for_status()

    def dial(self, source: str, to: str, url: str) -> str:
        """Place a call and return its id."""
        response = self.http.post(
            f"{self.base}/Calls.json",
            data={"From": source, "To": egyptian_mobile(to), "Url": url, "TimeLimit": MAX_CALL_S},
        )
        if response.status_code >= 400:
            error = response.json()
            raise NotPlaced(f"Twilio error {error.get('code')}: {error.get('message')}")
        return str(response.json()["sid"])


class Dial(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: str
    account: Annotated[str, StringConstraints(pattern=r"^[A-Z0-9-]{1,40}$")] | None = None


def build_desk(dial: Callable[[str, str | None], None]) -> FastAPI:
    """What the store page on this PC uses to ask for a call. A call costs money, so this has its
    own port, which the tunnel never reaches, and it does not take one call after another."""
    desk = FastAPI(title="ResolveFlow phone desk", docs_url=None, redoc_url=None, openapi_url=None)
    last = [-float(REDIAL_S)]
    placing = threading.Lock()

    @desk.get("/status")
    def status() -> dict[str, bool]:
        return {"ready": True}

    @desk.post("/dial", status_code=202)
    def call(body: Dial, request: Request) -> dict[str, bool]:
        # Another site open in the browser cannot send JSON here without permission it won't get.
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            raise HTTPException(status_code=415)
        try:
            number = egyptian_mobile(body.number)
        except ValueError as error:
            raise HTTPException(status_code=422, detail="bad_number") from error
        with placing:
            if time.monotonic() - last[0] < REDIAL_S:
                raise HTTPException(status_code=429, detail="too_soon")
            try:
                dial(number, body.account)
            except (NotPlaced, httpx.HTTPError) as error:
                code = re.search(r"Twilio error (\d+)", str(error))
                logger.warning("A call was not placed: %s", code.group() if code else "no answer")
                raise HTTPException(status_code=502, detail="not_placed") from error
            last[0] = time.monotonic()
        return {"calling": True}

    return desk


def serve(app: FastAPI, port: int) -> tuple[Any, threading.Thread]:
    import uvicorn

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    serving = threading.Thread(target=server.run, daemon=True)
    serving.start()
    while serving.is_alive() and not server.started:
        time.sleep(0.1)
    if not server.started:
        raise SystemExit(f"Port {port} is taken: is the phone line already running?")
    return server, serving


def open_tunnel(program: str) -> tuple[subprocess.Popen[str], str]:
    tunnel = subprocess.Popen(
        [program, "tunnel", "--url", f"http://127.0.0.1:{PORT}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert tunnel.stderr
    for text in tunnel.stderr:
        if found := TUNNEL_URL.search(text):
            # Keep reading, or the full pipe would stop the tunnel.
            threading.Thread(target=lambda: list(tunnel.stderr or ()), daemon=True).start()
            return tunnel, found.group()
    raise SystemExit("The tunnel did not start.")


def reachable(url: str, http: httpx.Client) -> bool:
    """Whether the tunnel's address reaches this server yet.

    Cloudflare can take minutes to publish a new address. Its edge is asked directly, by name but
    without looking the name up, because DNS servers remember a "no such name" answer.
    """
    host = url.removeprefix("https://")
    try:
        response = http.get(
            "https://trycloudflare.com/voice",
            headers={"Host": host},
            extensions={"sni_hostname": host},
        )
    except httpx.HTTPError:
        return False
    return response.status_code == 405  # our own answer: /voice takes POST only


def wait_until_reachable(url: str, seconds: float = TUNNEL_WAIT_S) -> bool:
    end = time.monotonic() + seconds
    with httpx.Client(timeout=8) as http:
        while time.monotonic() < end:
            if reachable(url, http):
                return True
            time.sleep(5)
    return False


def main() -> None:
    parser = argparse.ArgumentParser(prog="resolveflow_phone.twilio")
    parser.add_argument("--dial", metavar="NUMBER", help="call this Egyptian mobile")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    try:
        to = egyptian_mobile(args.dial) if args.dial else None
    except ValueError as error:
        parser.error(str(error))
    sid, token = os.environ.get("TWILIO_ACCOUNT_SID"), os.environ.get("TWILIO_AUTH_TOKEN")
    if not sid or not token:
        raise SystemExit("Set TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN.")
    account = Account(sid, token)
    number = account.number(os.environ.get("TWILIO_NUMBER"))
    program = shutil.which("cloudflared")
    if not program:
        raise SystemExit("cloudflared is not installed (see README.md).")

    api_url = os.environ.get("RESOLVEFLOW_API", "http://127.0.0.1:8010")
    public = {"url": ""}
    accounts: dict[str, str | None] = {}  # who asked for each call placed from the store page
    # Off unless asked for: it puts what callers say on the screen (nothing is saved).
    show = print if os.environ.get("PHONE_SHOW") == "1" else lambda text: None
    app = build_app(
        token,
        lambda: public["url"],
        lambda call: Api(api_url, account=accounts.get(call)),
        show,
    )
    server, serving = serve(app, PORT)
    tunnel, public["url"] = open_tunnel(program)
    try:
        print("Opening the line. Cloudflare can take up to 15 minutes...")
        if not wait_until_reachable(public["url"]):
            raise SystemExit("The tunnel's address never started working: start again.")
        account.answer_at(number["sid"], f"{public['url']}/voice")
        print(f"Mostafa answers on {number['phone_number']}. Ctrl+C stops.")

        def dial(mobile: str, asked_by: str | None = None) -> None:
            call = account.dial(number["phone_number"], mobile, f"{public['url']}/voice")
            accounts[call] = asked_by

        serve(build_desk(dial), DESK_PORT)
        print("The store page can now ask for a call.")
        if to:
            try:
                dial(to)
                print("Calling...")
            except NotPlaced as error:
                print(error)
        while serving.is_alive() and tunnel.poll() is None:
            time.sleep(1)
        print("The line went down: start again.")
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        tunnel.terminate()
        server.should_exit = True


if __name__ == "__main__":
    main()
