"""The web server: Twilio's webhook and websocket, and the page for trying it in a browser."""

import asyncio
import contextlib
import logging
import os
import secrets
import time
from importlib.resources import files
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import ClientSession, WSMsgType, web
from dotenv import load_dotenv
from twilio.request_validator import RequestValidator
from twilio.twiml.voice_response import Connect, VoiceResponse

from . import bells
from .brains import ModelBrain, providers_from_env
from .call import Call
from .game import COLOURS, Game

log = logging.getLogger(__name__)

STATIC = Path(str(files(__package__) / "static"))
MAX_CALLS = 20
TICKET_SECONDS = 60
HINTS = ",".join([*COLOURS, "fuse", "pull", "warm", "hum", "stop", "go", "Otto"])


class Exchange:
    """Everything shared between calls."""

    def __init__(self):
        self.public_url = os.getenv("PUBLIC_URL", "").rstrip("/")
        self.token = os.getenv("TWILIO_AUTH_TOKEN", "")
        self.voice = os.getenv("OTTO_VOICE", "en-US-Chirp3-HD-Charon")
        self.spoken_bells = os.getenv("OTTO_BELLS") == "spoken"
        providers = providers_from_env()
        self.brain = ModelBrain(providers) if providers else None
        self.http: ClientSession | None = None
        self.calls = 0
        self.tickets: dict[str, float] = {}
        self.sounds: dict[str, bytes] = {}

    def new_ticket(self) -> str:
        now = time.monotonic()
        self.tickets = {t: at for t, at in self.tickets.items() if now - at < TICKET_SECONDS}
        ticket = secrets.token_urlsafe(24)
        self.tickets[ticket] = now
        return ticket

    def use_ticket(self, ticket: str) -> bool:
        issued = self.tickets.pop(ticket, None)
        return issued is not None and time.monotonic() - issued < TICKET_SECONDS


EXCHANGE = web.AppKey("exchange", Exchange)
routes = web.RouteTableDef()


@routes.get("/")
async def page(_: web.Request) -> web.FileResponse:
    return web.FileResponse(STATIC / "index.html")


@routes.get("/health")
async def health(request: web.Request) -> web.Response:
    ex = request.app[EXCHANGE]
    phone = bool(ex.token and ex.public_url)
    return web.json_response(
        {"ok": True, "calls": ex.calls, "model": bool(ex.brain), "phone": phone}
    )


@routes.get("/bells/{key}.wav")
async def bell(request: web.Request) -> web.Response:
    sound = request.app[EXCHANGE].sounds.get(request.match_info["key"])
    if sound is None:
        raise web.HTTPNotFound
    return web.Response(body=sound, content_type="audio/wav")


async def _from_twilio(request: web.Request) -> Exchange:
    """Refuse webhooks that Twilio did not sign."""
    ex = request.app[EXCHANGE]
    if not (ex.token and ex.public_url):
        raise web.HTTPServiceUnavailable(text="Set TWILIO_AUTH_TOKEN and PUBLIC_URL first.")
    form = dict(await request.post())
    signature = request.headers.get("X-Twilio-Signature", "")
    if not RequestValidator(ex.token).validate(ex.public_url + request.path_qs, form, signature):
        raise web.HTTPForbidden(text="Bad signature.")
    return ex


def _twiml(response: VoiceResponse) -> web.Response:
    return web.Response(text=str(response), content_type="text/xml")


@routes.post("/voice")
async def voice(request: web.Request) -> web.Response:
    ex = await _from_twilio(request)
    response = VoiceResponse()
    if ex.calls >= MAX_CALLS:
        response.say("Every line at the Night Exchange is busy. Please call again in a minute.")
        return _twiml(response)
    connect = Connect(action=f"{ex.public_url}/after")
    relay = connect.conversation_relay(
        url=f"wss://{urlsplit(ex.public_url).netloc}/relay",
        interruptible="any",
        report_input_during_agent_speech="any",
        dtmf_detection=True,
        ignore_backchannel=True,
        hints=HINTS,
        language="en-US",
        tts_provider="Google",
        voice=ex.voice,
    )
    relay.parameter(name="ticket", value=ex.new_ticket())
    response.append(connect)
    return _twiml(response)


@routes.post("/after")
async def after(request: web.Request) -> web.Response:
    await _from_twilio(request)
    response = VoiceResponse()
    response.hangup()
    return _twiml(response)


@routes.get("/relay")
async def relay(request: web.Request) -> web.WebSocketResponse:
    """Twilio's side. The first message must carry the ticket from our own signed webhook."""
    ex = request.app[EXCHANGE]
    socket = web.WebSocketResponse(heartbeat=20, max_msg_size=64 * 1024)
    await socket.prepare(request)
    try:
        setup = await socket.receive_json(timeout=10)
        ticket = str((setup.get("customParameters") or {}).get("ticket", ""))
        admitted = setup.get("type") == "setup" and ex.use_ticket(ticket)
    except (TimeoutError, TypeError, ValueError, AttributeError):
        admitted = False
    if not admitted:
        await socket.close(code=1008, message=b"no ticket")
        return socket
    await _talk(ex, socket, setup, ex.public_url)
    return socket


@routes.get("/line")
async def line(request: web.Request) -> web.WebSocketResponse:
    """The browser's side: the same messages, sent by our own page."""
    if urlsplit(request.headers.get("Origin", "")).netloc != request.host:
        raise web.HTTPForbidden(text="Open the page and call from there.")
    ex = request.app[EXCHANGE]
    if ex.calls >= MAX_CALLS:
        raise web.HTTPServiceUnavailable(text="Every line is busy.")
    socket = web.WebSocketResponse(heartbeat=20, max_msg_size=64 * 1024)
    await socket.prepare(request)
    await _talk(ex, socket, {"type": "setup"}, "", scenes=True)
    return socket


async def _talk(
    ex: Exchange, socket: web.WebSocketResponse, setup: dict, base: str, *, scenes: bool = False
) -> None:
    keys: list[str] = []
    game, shown = Game(), None

    def bell_url(groups: tuple[int, ...]) -> str:
        if not keys:  # the strikes stay the same for the whole call
            keys.append(secrets.token_urlsafe(16))
            ex.sounds[keys[0]] = bells.wav(groups)
        return f"{base}/bells/{keys[0]}.wav"

    async def light_board() -> None:
        """Our page also hears where the story is."""
        nonlocal shown
        scene = {
            "type": "scene",
            "stage": game.stage,
            "scares": game.scares,
            "counting": game.counting,
            "pressed": game.pressed,
        }
        if scenes and scene != shown:
            shown = scene
            await socket.send_json(scene)

    async def send(message: dict) -> None:
        await light_board()
        await socket.send_json(message)

    async def hang_up_when_done():
        await call.done.wait()
        await socket.close()

    call = Call(
        send,
        game,
        brain=ex.brain,
        http=ex.http,
        bell_url=None if ex.spoken_bells else bell_url,
    )
    ex.calls += 1
    closer = asyncio.create_task(hang_up_when_done())
    try:
        await call.handle(setup)
        async for message in socket:
            if message.type != WSMsgType.TEXT:
                continue
            with contextlib.suppress(ValueError):
                data = message.json()
                if isinstance(data, dict):
                    await call.handle(data)
                    await light_board()  # a digit can change it without a word from Otto
    except ConnectionError:
        pass  # the caller hung up while Otto was speaking
    finally:
        closer.cancel()
        await call.close()
        ex.calls -= 1
        for key in keys:
            ex.sounds.pop(key, None)
        waits = sorted(call.answer_ms)
        middle = f", model answers in {waits[len(waits) // 2]} ms (median)" if waits else ""
        log.info("call over: %s, %d scares%s", call.game.stage, call.game.scares, middle)


async def _http(app: web.Application):
    async with ClientSession() as session:
        app[EXCHANGE].http = session
        yield


def make_app(exchange: Exchange | None = None) -> web.Application:
    app = web.Application()
    app[EXCHANGE] = exchange or Exchange()
    app.cleanup_ctx.append(_http)
    app.add_routes(routes)
    app.router.add_static("/static", STATIC)
    return app


def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    host, port = os.getenv("HOST", "127.0.0.1"), int(os.getenv("PORT", "8080"))
    print(f"The Night Exchange is open: http://{host}:{port}")
    web.run_app(make_app(), host=host, port=port, print=None, access_log=None)
