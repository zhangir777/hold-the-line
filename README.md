# Hold the Line

[![CI](https://github.com/zhangir777/hold-the-line/actions/workflows/ci.yml/badge.svg)](https://github.com/zhangir777/hold-the-line/actions/workflows/ci.yml)

A phone game played only by voice. Otto, a night operator, is alone in a dark telephone exchange. He can hear, touch and count, but he can't see. You have the clues, he has the hands.

![A call in the browser: Otto says the white fuse is warm and silent, and the caller has the clue card](docs/call.jpg)

Built for the Twilio Voice AI Hackathon, track "The Voice-First NPC".

## The night

1. **The fuse.** Four fuses, one is bad. You hear the clue, Otto tells you what he feels and hears when you ask about each one. Tell him which one to pull.
2. **The lock.** Otto rings a row of bells. Count the strikes in each group and press the three digits on your keypad.
3. **The wheel.** Otto turns a heavy wheel and counts out loud: ten, twenty, thirty... He can't stop by himself. Talk over him at the right number.

Each mistake scares him. After four scares he runs, and the night is lost.

The wheel is the reason this game needs a phone: the winning move is an interruption. The server reads what the caller had heard at the moment they cut in, not when the text arrived.

## How it works

1. Twilio answers the number and opens a Conversation Relay websocket to this server. Relay does the speech recognition and the voice.
2. `game.py` holds the rules and the true state of the night. It handles clear moves ("pull the red one", a digit, a "stop") with no model at all.
3. Everything else goes to a language model. It gets only what Otto can sense, and it can act only through the tools that the current stage offers. The rules check every action.
4. The answer is streamed and spoken sentence by sentence. If you cut in, the model's answer is cancelled and the history keeps only what you heard.
5. If one model fails, the next one answers. If all fail, Otto uses his written lines, so the call goes on.

The browser page speaks the same websocket protocol as Twilio, so one `Call` class serves both.

Safety: if you ask Otto whether he is a person, he says he is an AI in a game. If a caller mentions a real emergency, the game steps out of character. The Twilio webhook signature is checked, and each phone websocket needs a one-time ticket.

Stack: Python 3.12, aiohttp, Twilio Conversation Relay, Groq or Gemini, plain HTML and JavaScript.

## Run in the browser

```
uv sync
uv run hold-the-line                # no keys needed, open http://127.0.0.1:8080
```

Without a key, Otto uses only his written lines. For free conversation, copy `.env.example` to `.env` and fill `GROQ_API_KEY` or `GEMINI_API_KEY`.

Speech input needs a browser with the Web Speech API, for example Chrome. In other browsers you can type.

With Docker: `docker build -t hold-the-line .`, then `docker run -p 8080:8080 --env-file .env hold-the-line`.

## Run on a phone number

1. In the Twilio console, open Voice > Settings > Privacy & Security and accept the Predictive and Generative AI/ML Features Addendum. Conversation Relay needs it.
2. Put the server on a public HTTPS address. Set `PUBLIC_URL` to that address and `TWILIO_AUTH_TOKEN` to your account's token.
3. Set the number's Voice webhook to `https://your-host/voice`, method POST.
4. Call the number.

## Tests

```
uv run pytest -q
```

They cover the rules, the call logic with a fake model, and the HTTP and websocket routes, including the signature check.

## What is measured, and what is not

- Model answer time (request to first sentence, `gpt-oss-120b` on Groq, two scripted calls from one PC): 172 to 312 ms. This is the model only. Speech recognition, voice and the phone network come on top.
- The browser version was played with a live model and typed text: a win, a loss, and a missed count on the wheel.
- Not tested yet: a real phone call through Twilio, a real microphone, and the Docker image.

## Licence

MIT. The font is [Familjen Grotesk](https://github.com/Familjen/Familjen-Grotesk), SIL Open Font License 1.1.
