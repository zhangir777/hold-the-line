import asyncio
import random
import time

import pytest

from hold_the_line.brains import Act, BrainError
from hold_the_line.call import Call
from hold_the_line.game import Count, Game, Stage


class FakeBrain:
    """Plays back prepared turns. An item can be a sentence, an Act, a wait or an error."""

    def __init__(self, *turns):
        self.turns = list(turns)

    async def reply(self, game, history, http):
        self.history = [dict(m) for m in history]
        for item in self.turns.pop(0):
            if isinstance(item, Exception):
                raise item
            if isinstance(item, float):
                await asyncio.sleep(item)
            else:
                yield item


class Line:
    """The caller's end of the line."""

    def __init__(self, brain=None, pace=0.0, seed=1, bell_url=None):
        self.sent = []
        self.game = Game(random.Random(seed))
        self.call = Call(
            self._send, self.game, brain=brain, http=object(), pace=pace, bell_url=bell_url
        )

    async def _send(self, message):
        self.sent.append(message)

    async def say(self, text):
        self.sent.clear()
        await self.call.handle({"type": "prompt", "voicePrompt": text, "last": True})

    async def cut(self, heard):
        await self.call.handle({"type": "interrupt", "utteranceUntilInterrupt": heard})

    async def think(self):
        await asyncio.wait_for(asyncio.shield(self.call._thinking), 2)

    @property
    def text(self):
        return "".join(m.get("token", "") for m in self.sent)


@pytest.fixture
async def line():
    line = Line(pace=1.0)
    await line.call.handle({"type": "setup"})
    yield line
    await line.call.close()


async def to_wheel(line):
    await line.say("yes")
    await line.say(f"pull the {line.game.box.bad.colour} one")
    for count in line.game.bells:
        await line.call.handle({"type": "dtmf", "digit": str(count)})
    assert line.game.stage == Stage.WHEEL


async def test_whole_call_without_a_model():
    line = Line(pace=0.01)
    await line.call.handle({"type": "setup"})
    await to_wheel(line)
    await line.say("go")
    count = next(b for b in line.game.turn_wheel() if isinstance(b, Count)).text
    line.sent.clear()
    await line.cut(
        count[: count.lower().index({40: "fifty", 50: "sixty"}.get(line.game.target, "eighty"))]
    )
    assert line.game.stage == Stage.WON
    await asyncio.wait_for(line.call.done.wait(), 3)
    assert line.sent[-1]["type"] == "end" and "won" in line.sent[-1]["handoffData"]


async def test_the_stop_that_cut_the_count_is_not_heard_twice(line):
    await to_wheel(line)
    await line.say("go")
    await line.cut("Turning. Talk over me to stop. Ten... Twenty")
    await line.say("Stop! Stop!")
    assert line.sent == []
    await line.say("go")
    assert line.game.counting


async def test_talking_after_the_count_is_too_late(line):
    await to_wheel(line)
    await line.say("go")
    await line.say("stop")
    assert line.game.scares == 1


async def test_nobody_cuts_in_and_the_valve_blows():
    line = Line(pace=0.001)
    await to_wheel(line)
    await line.say("go")
    for _ in range(100):
        await asyncio.sleep(0.01)
        if line.game.scares:
            break
    assert "Nobody stopped me" in line.text
    await line.call.close()


async def test_model_sentences_stream_and_close(line):
    line.call.brain = FakeBrain(["Red is warm.", "Blue is cold."])
    await line.say("yes")
    await line.say("tell me about them")
    await line.think()
    assert [m["last"] for m in line.sent] == [False, False, True]
    assert line.call.history[-1]["content"] == "Red is warm. Blue is cold."


async def test_an_interrupted_model_stops_and_remembers_what_was_heard(line):
    line.call.brain = FakeBrain(["I can smell smoke.", 5.0, "Never said."], ["Yes?"])
    await line.say("yes")
    await line.say("how are you holding up?")
    await asyncio.sleep(0.02)
    await line.cut("I can smell")
    assert "Never said" not in line.text and line.sent[-1]["last"] is True
    await line.say("what do you smell?")
    await line.think()
    assert "I can smell (the caller cut in here)" in str(line.call.brain.history)


async def test_a_second_sentence_replaces_the_answer_in_progress(line):
    line.call.brain = FakeBrain([5.0, "Old."], ["New."])
    await line.say("yes")
    await line.say("which ones are")
    await asyncio.sleep(0.02)
    await line.say("sorry, which ones are warm?")
    await line.think()
    assert line.text.strip() == "New."


async def test_model_action_goes_through_the_rules(line):
    await line.say("yes")
    line.call.brain = FakeBrain([Act("pull_fuse", {"colour": line.game.box.bad.colour})])
    await line.say("the one we talked about")
    await line.think()
    assert "sure" in line.text and line.game.stage == Stage.FUSES


async def test_a_dead_model_falls_back_to_the_script(line):
    line.call.brain = FakeBrain([BrainError("down")])
    await line.say("yes")
    await line.say("which ones are warm?")
    await line.think()
    assert "warm" in line.text


async def test_three_silences_end_the_call():
    line = Line(pace=0.001)
    await line.call.handle({"type": "setup"})
    await asyncio.wait_for(line.call.done.wait(), 3)
    assert line.game.stage == Stage.LEFT and "Are you still there" in line.text


async def test_bell_is_played_as_a_sound_when_there_is_a_url():
    line = Line(pace=1.0, bell_url=lambda groups: "https://x/bells/k.wav")
    await line.say("yes")
    await line.say(f"pull the {line.game.box.bad.colour} one")
    assert [m["type"] for m in line.sent] == ["text", "play", "text"]
    assert not any(str(n) in line.text for n in range(10))
    await line.call.close()


async def test_junk_messages_change_nothing(line):
    line.sent.clear()
    for junk in ({}, {"type": "dtmf", "digit": "12"}, {"type": "prompt"}, {"type": "x"}):
        await line.call.handle(junk)
    assert line.sent == []


async def test_a_short_question_after_the_count_is_answered():
    line = Line(FakeBrain(["Terrified, dear."]), pace=1.0)
    await to_wheel(line)
    await line.say("go")
    await line.cut("Turning. Talk over me to stop. Ten")
    await line.say("Are you scared, Otto?")
    await asyncio.sleep(0.02)
    assert "Terrified" in line.text
    await line.call.close()


@pytest.mark.parametrize(
    ("said", "turns"), [("What number do you stop at?", False), ("Could you turn it?", True)]
)
async def test_a_question_does_not_start_the_wheel(said, turns):
    line = Line(FakeBrain([Act("turn_wheel", {})]))
    await to_wheel(line)
    await line.call._think(said)
    assert line.game.counting is turns
    await line.call.close()


async def test_an_answer_ends_the_guess_of_how_long_otto_talks():
    line = Line(pace=0.01)
    await line.call.handle({"type": "setup"})
    guessed = time.monotonic() + 60
    line.call._speaking_until = guessed
    await line.say("yes")
    assert line.call._speaking_until < guessed
    await line.call.close()


async def test_a_line_that_cannot_be_talked_over_keeps_its_time():
    line = Line(pace=0.01)
    await line.call.handle({"type": "setup"})
    firm = time.monotonic() + 60
    line.call._speaking_until = line.call._firm_until = firm
    await line.say("yes")
    assert line.call._speaking_until >= firm
    await line.call.close()
