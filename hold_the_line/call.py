"""One phone call: Conversation Relay messages in, Otto's voice out.

The same class serves Twilio and the browser page, because both speak the same protocol.
"""

import asyncio
import logging
import re
import time
from collections.abc import Awaitable, Callable

import aiohttp

from . import bells
from .brains import BrainError, ModelBrain, act
from .game import Beat, Count, Game, Ring, Say, honest

log = logging.getLogger(__name__)

QUIET = 12.0  # seconds of silence before Otto asks if you're there
MAX_SECONDS = 8 * 60
MAX_MODEL_TURNS = 60
ECHO = 6.0  # the "stop!" that cut the count arrives again as a sentence


def speech_seconds(text: str) -> float:
    pauses = len(re.findall(r"[.!?…]+", text))
    return len(text.split()) / 2.6 + 0.45 * pauses


class Call:
    def __init__(
        self,
        send: Callable[[dict], Awaitable[None]],
        game: Game,
        *,
        brain: ModelBrain | None = None,
        http: aiohttp.ClientSession | None = None,
        bell_url: Callable[[tuple[int, ...]], str] | None = None,
        pace: float = 1.0,
    ):
        self._send = send
        self.game = game
        self.brain = brain if http else None
        self.http = http
        self.bell_url = bell_url
        self.pace = pace  # tests shrink every wait with this
        self.history: list[dict] = []
        self.answer_ms: list[int] = []  # caller finished -> Otto's first words, model turns only
        self.done = asyncio.Event()
        self._thinking: asyncio.Task | None = None
        self._timer: asyncio.Task | None = None
        self._speaking_until = 0.0
        self._firm_until = 0.0  # a line that can't be talked over ends here
        self._open = False  # a sentence was sent that promised more to come
        self._quiet = 0
        self._model_turns = 0
        self._cut_at = -1e9
        self._started = time.monotonic()

    async def handle(self, message: dict) -> None:
        kind = message.get("type")
        if kind == "setup":
            await self._perform(self.game.open())
        elif self.done.is_set() or self.game.over:
            return
        elif kind == "prompt" and message.get("last", True):
            await self._heard(str(message.get("voicePrompt", ""))[:500])
        elif kind == "interrupt":
            await self._interrupted(str(message.get("utteranceUntilInterrupt", "")))
        elif kind == "dtmf" and str(message.get("digit", "")) in set("0123456789*#"):
            await self._pressed(str(message["digit"]))
        elif kind == "error":
            log.warning("relay error: %s", message.get("description"))

    async def close(self) -> None:
        self.done.set()
        for task in (self._thinking, self._timer):
            if task and task is not asyncio.current_task():
                task.cancel()

    # The caller's side

    async def _heard(self, text: str) -> None:
        if not text.strip():
            return
        self._quiet = 0
        if self.game.counting:  # talked, but not over the count
            self._cut_at = time.monotonic()
            await self._perform(self.game.count_ran_out())
            return
        just_cut = time.monotonic() - self._cut_at < ECHO * self.pace
        short = len(text.split()) <= 4 and "?" not in text
        if just_cut and short and not re.search(r"\bgo\b", text.lower()):
            return
        await self._stop_thinking()
        self._stopped_speaking()
        self._remember("user", text)
        if time.monotonic() - self._started > MAX_SECONDS:
            await self._perform(self.game.leave("They need this line back. Thank you for trying."))
            return
        beats = self.game.hear(text)
        if beats is not None:
            await self._perform(beats)
        elif self.brain and self._model_turns < MAX_MODEL_TURNS:
            self._model_turns += 1
            self._cancel_timer()
            self._thinking = asyncio.create_task(self._think(text))
        else:
            await self._perform(self.game.script(text))

    async def _interrupted(self, heard: str) -> None:
        self._speaking_until = time.monotonic()
        if self.game.counting:
            self._cut_at = time.monotonic()
            await self._perform(self.game.cut_off(heard))
            return
        await self._stop_thinking()
        if heard and self.history and self.history[-1]["role"] == "assistant":
            self.history[-1]["content"] = f"{heard} (the caller cut in here)"
        self._wait_for_caller()

    async def _pressed(self, key: str) -> None:
        self._quiet = 0
        if self.game.counting:
            return  # an interrupt, if the key caused one, comes as its own message
        await self._stop_thinking()
        self._stopped_speaking()
        await self._perform(self.game.digit(key))

    # Otto's side

    async def _think(self, said: str) -> None:
        asked, first = time.monotonic(), True
        try:
            async for piece in self.brain.reply(self.game, self.history, self.http):
                if first:
                    first = False
                    self.answer_ms.append(int((time.monotonic() - asked) * 1000))
                if isinstance(piece, str):
                    await self._say(honest(piece), last=False)
                else:
                    await self._finish()
                    await self._perform(act(self.game, piece, said))
                    return
            await self._finish()
            self._wait_for_caller()
        except BrainError:
            await self._perform(self.game.script(said))
        except ConnectionError:
            pass  # the caller hung up mid-sentence

    async def _stop_thinking(self) -> None:
        task, self._thinking = self._thinking, None
        if task and not task.done() and task is not asyncio.current_task():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            await self._finish()

    async def _finish(self) -> None:
        if self._open:
            self._open = False
            await self._send({"type": "text", "token": "", "last": True})

    async def _perform(self, beats: list[Beat]) -> None:
        for beat in beats:
            if isinstance(beat, Say):
                await self._say(beat.text, interruptible=beat.interruptible)
            elif isinstance(beat, Count):
                await self._say(beat.text)
            elif isinstance(beat, Ring):
                await self._ring(beat.groups)
        if self.game.over:
            self._after(self._still_speaking() + 1.5 * self.pace, self._hang_up)
        else:
            self._wait_for_caller()

    async def _say(self, text: str, *, last: bool = True, interruptible: bool = True) -> None:
        await self._send(
            {"type": "text", "token": f"{text} ", "last": last, "interruptible": interruptible}
        )
        self._open = not last
        self._remember("assistant", text)
        self._add_speech(speech_seconds(text))
        if not interruptible:
            self._firm_until = self._speaking_until

    async def _ring(self, groups: tuple[int, ...]) -> None:
        if self.bell_url:
            await self._send(
                {"type": "play", "source": self.bell_url(groups), "interruptible": True}
            )
            self._add_speech(bells.seconds(groups))
        else:
            spoken = "... ".join(" ".join(["Ding."] * n) for n in groups)
            await self._send({"type": "text", "token": f"{spoken} ", "last": True})
            self._add_speech(speech_seconds(spoken))

    def _remember(self, role: str, text: str) -> None:
        if role == "assistant" and self.history and self.history[-1]["role"] == role:
            self.history[-1]["content"] += f" {text}"
        else:
            self.history.append({"role": role, "content": text})

    # Time

    def _add_speech(self, seconds: float) -> None:
        self._speaking_until = max(self._speaking_until, time.monotonic()) + seconds * self.pace

    def _stopped_speaking(self) -> None:
        """An answer means Otto was done or was cut off, whatever the estimate said."""
        self._speaking_until = max(time.monotonic(), self._firm_until)

    def _still_speaking(self) -> float:
        return max(0.0, self._speaking_until - time.monotonic())

    def _wait_for_caller(self) -> None:
        if self.game.counting:
            self._after(self._still_speaking() + 4 * self.pace, self._count_ran_out)
        else:
            self._after(self._still_speaking() + QUIET * self.pace, self._silence)

    def _after(self, seconds: float, then: Callable[[], Awaitable[None]]) -> None:
        async def wait():
            await asyncio.sleep(seconds)
            try:
                await then()
            except ConnectionError:
                pass

        self._cancel_timer()
        self._timer = asyncio.create_task(wait())

    def _cancel_timer(self) -> None:
        if self._timer and self._timer is not asyncio.current_task():
            self._timer.cancel()
        self._timer = None

    async def _count_ran_out(self) -> None:
        await self._perform(self.game.count_ran_out())

    async def _silence(self) -> None:
        self._quiet += 1
        if self._quiet >= 3:
            line = "I think the line's gone dead. If you can hear me, call back. Good night."
            await self._perform(self.game.leave(line))
        else:
            await self._perform(self.game.nudge())

    async def _hang_up(self) -> None:
        await self._send({"type": "end", "handoffData": f'{{"ending": "{self.game.stage}"}}'})
        self.done.set()
