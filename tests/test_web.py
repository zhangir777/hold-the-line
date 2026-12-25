import json
import re

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from twilio.request_validator import RequestValidator

from hold_the_line.brains import ModelBrain, Provider, providers_from_env, speakable
from hold_the_line.web import EXCHANGE, make_app

PUBLIC = "https://otto.example"
TOKEN = "test-token"


@pytest.fixture
async def client(monkeypatch):
    for name in ("GROQ_API_KEY", "GEMINI_API_KEY", "OTTO_BELLS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PUBLIC_URL", PUBLIC)
    monkeypatch.setenv("TWILIO_AUTH_TOKEN", TOKEN)
    async with TestClient(TestServer(make_app())) as client:
        yield client


def signed(path: str, form: dict) -> dict:
    signature = RequestValidator(TOKEN).compute_signature(PUBLIC + path, form)
    return {"X-Twilio-Signature": signature}


async def test_voice_webhook_returns_conversation_relay(client):
    form = {"CallSid": "CA1", "From": "+15550100"}
    answer = await client.post("/voice", data=form, headers=signed("/voice", form))
    text = await answer.text()
    assert answer.status == 200 and 'url="wss://otto.example/relay"' in text
    for part in (
        'dtmfDetection="true"',
        'interruptible="any"',
        'name="ticket"',
        "<Connect action=",
    ):
        assert part in text


async def test_unsigned_webhook_is_refused(client):
    assert (await client.post("/voice", data={"CallSid": "CA1"})).status == 403


async def test_without_a_token_the_phone_side_is_closed(client):
    client.app[EXCHANGE].token = ""
    assert (await client.post("/voice")).status == 503


async def test_relay_needs_a_fresh_ticket(client):
    form = {"CallSid": "CA1"}
    answer = await client.post("/voice", data=form, headers=signed("/voice", form))
    ticket = re.search(r'name="ticket" value="([^"]+)"', await answer.text())[1]
    setup = {"type": "setup", "customParameters": {"ticket": ticket}}
    async with client.ws_connect("/relay") as socket:
        await socket.send_json(setup)
        assert "Night Exchange" in (await socket.receive_json())["token"]
    for bad in (setup, {"type": "setup"}, ["setup"]):
        async with client.ws_connect("/relay") as socket:
            await socket.send_json(bad)
            assert (await socket.receive()).data == 1008


async def words(socket) -> dict:
    """The next message that is not a scene."""
    while (message := await socket.receive_json())["type"] == "scene":
        socket.scene = message
    return message


async def test_browser_line_plays_the_bell_and_forgets_it(client):
    origin = str(client.make_url("")).rstrip("/")
    async with client.ws_connect("/line", headers={"Origin": origin}) as socket:
        await words(socket)
        await socket.send_str("not json")
        await socket.send_json({"type": "prompt", "voicePrompt": "yes", "last": True})
        first = (await words(socket))["token"]
        assert "fuse box" in first
        for colour in ("red", "blue", "green", "white"):
            await socket.send_json({"type": "prompt", "voicePrompt": f"pull the {colour} one"})
            if "tone lock" in (await words(socket))["token"]:
                break
        play = await words(socket)
        assert socket.scene["stage"] == "lock"
        sound = await client.get(play["source"])
        assert sound.status == 200 and (await sound.read())[:4] == b"RIFF"
        await socket.send_json({"type": "dtmf", "digit": "9"})
        while (scene := await socket.receive_json(timeout=2)).get("pressed") != "9":
            pass
        assert scene["type"] == "scene"
    await client.get("/health")
    assert (await client.get(play["source"])).status == 404


async def test_browser_line_refuses_other_sites(client):
    answer = await client.get("/line", headers={"Origin": "https://evil.example"})
    assert answer.status == 403


def chunk(**delta) -> str:
    return f"data: {json.dumps({'choices': [{'delta': delta}]})}\n\n"


async def test_model_stream_becomes_sentences_and_one_action():
    from aiohttp import ClientSession

    from hold_the_line.game import Game

    seen = {}

    async def broken(_):
        raise web.HTTPTooManyRequests

    async def works(request):
        seen.update(await request.json())
        call = {"index": 0, "function": {"name": "begin", "arguments": ""}}
        more = {"index": 0, "function": {"arguments": "{}"}}
        body = (
            chunk(content="*sighs* Good")
            + chunk(content=". Stay ")
            + chunk(content="close")
            + chunk(tool_calls=[call])
            + chunk(tool_calls=[more])
            + "data: [DONE]\n\n"
        )
        return web.Response(text=body, content_type="text/event-stream")

    app = web.Application()
    app.router.add_post("/a", broken)
    app.router.add_post("/b", works)
    async with TestServer(app) as server, ClientSession() as http:
        brain = ModelBrain(
            [Provider(n, str(server.make_url(f"/{n}")), "k", "m") for n in ("a", "b")]
        )
        pieces = [p async for p in brain.reply(Game(), [{"role": "user", "content": "hi"}], http)]
    assert pieces[:2] == ["Good.", "Stay close"] and pieces[2].name == "begin"
    assert seen["tools"][0]["function"]["name"] == "begin"


def test_keys_do_not_show_up_in_logs(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "very-secret")
    assert "very-secret" not in repr(providers_from_env())


def test_speakable():
    assert speakable("**Listen.** (whispers) It `hums` [quietly]") == "Listen. It hums"
    assert speakable("It is silent.Your turn.") == "It is silent. Your turn."
