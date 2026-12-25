"""The night at the exchange: rules and Otto's fixed lines. No speech, no network, no model."""

import random
import re
from dataclasses import dataclass
from enum import StrEnum

COLOURS = ("red", "blue", "green", "white")
PLACES = ("first", "second", "third", "fourth")
TENS = {
    "ten": 10,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
    "hundred": 100,
}
SPOKEN = {value: word for word, value in TENS.items()} | {100: "one hundred"}
WAITING = (
    "a midwife who needs a doctor",
    "an ambulance crew stuck behind a fallen tree",
    "a nurse with a very small patient",
    "a lighthouse keeper with a broken arm",
)
MAX_SCARES = 4

NO = re.compile(r"\b(no|not|don'?t|do not|never|wait|nope)\b")
YES = re.compile(r"\b(yes|yeah|yep|yup|sure|do it|go ahead|go|ok|okay|correct|right|pull it)\b")
QUESTION = re.compile(
    r"\?|^(is|are|was|does|do|did|can|could|should|would|what|which|how|why|who)\b"
)
PULL = re.compile(r"\b(pull|take|yank|remove|grab|try|choose|pick)\b")
START = re.compile(r"\b(go|ready|start|turn|begin|now|yes|yeah|ok|okay|sure)\b")
AGAIN = re.compile(
    r"\b(again|repeat|replay|once more|one more time|pardon|say that|carry on|"
    r"didn'?t (hear|catch))\b"
)
BYE = re.compile(r"\b(goodbye|good bye|bye|hang up|quit|end the (call|game)|stop the game)\b")
# "Are you a person?" gets a fixed, true answer. A model in character once said yes.
_NATURE = (
    r"(?:real|human|person|man|robot|bot|a ?i|machine|computer|recording|program|"
    r"artificial|chat ?bot|alive)\b"
)
ASKS_NATURE = re.compile(
    rf"\b(?:are you|you are|you re|youre|is this|this is|talking to|speaking (?:to|with)|"
    rf"sound like)(?: (?!the\b)\w+){{0,3}}? {_NATURE}"
)
CLAIMS_HUMAN = re.compile(
    r"\b(?:i m|i am|im)(?: \w+){0,3}? (?:real|human|person|alive|flesh)\b|"
    r"\b(?:i m|i am|im)(?: (?:not|no|never|just))+(?: \w+){0,2}? "
    r"(?:robot|bot|ai|machine|computer|recording|program)\b"
)
HONEST = "I'm an AI, playing Otto in a game. No person is stuck in here."

DANGER = re.compile(
    r"\b(real emergency|not a game|(call|need) (911|112|999|an ambulance)|heart attack|"
    r"kill (myself|me)|suicid\w*|can'?t breathe|overdos\w*)\b"
)


def honest(line: str) -> str:
    """The model's sentence, unless it claims to be a person."""
    return HONEST if CLAIMS_HUMAN.search(plain(line).replace("'", " ")) else line


def plain(raw: str) -> str:
    """Lower case, and "could you pull the red one?" becomes "pull the red one"."""
    text = raw.lower().replace("’", "'").strip()
    asked = re.match(r"(please )?(can|could|will|would) you (please )?(just )?", text)
    return text[asked.end() :].rstrip("?") if asked else text


class Stage(StrEnum):
    HELLO = "hello"
    FUSES = "fuses"
    LOCK = "lock"
    WHEEL = "wheel"
    WON = "won"
    LOST = "lost"
    LEFT = "left"


@dataclass(frozen=True)
class Say:
    text: str
    interruptible: bool = True


@dataclass(frozen=True)
class Ring:
    """Bell strikes in groups, for example (3, 1, 4)."""

    groups: tuple[int, ...]


@dataclass(frozen=True)
class Count:
    """Otto reads the gauge aloud until the caller talks over him."""

    text: str


Beat = Say | Ring | Count


@dataclass(frozen=True)
class Fuse:
    colour: str
    place: int
    warm: bool
    hums: bool

    def describe(self) -> str:
        warmth = "warm" if self.warm else "cold"
        return f"the {self.colour} one is {warmth} and {'it hums' if self.hums else 'silent'}"


class FuseBox:
    """Four fuses and a card. Only both clues together point at one fuse."""

    def __init__(self, rng: random.Random):
        while True:
            order = rng.sample(COLOURS, 4)
            self.fuses = [
                Fuse(colour, place, rng.random() < 0.5, rng.random() < 0.5)
                for place, colour in enumerate(order)
            ]
            self.bad = rng.choice(self.fuses)
            pairs = self._pairs()
            if pairs:
                self.clues = [text for text, _ in rng.choice(pairs)]
                return

    def _clues(self) -> list[tuple[str, set[str]]]:
        bad = self.bad
        ends = bad.place in (0, 3)
        clues = [
            (
                f"it runs {'warm' if bad.warm else 'cold'}",
                {f.colour for f in self.fuses if f.warm == bad.warm},
            ),
            (
                "it hums" if bad.hums else "it makes no sound",
                {f.colour for f in self.fuses if f.hums == bad.hums},
            ),
            (
                "it sits at one end of the row" if ends else "it is not at either end of the row",
                {f.colour for f in self.fuses if (f.place in (0, 3)) == ends},
            ),
        ]
        for near in self.fuses:
            if abs(near.place - bad.place) == 1:
                beside = {f.colour for f in self.fuses if abs(f.place - near.place) == 1}
                clues.append((f"it sits right beside the {near.colour} one", beside))
        return clues

    def _pairs(self):
        clues = self._clues()
        return [
            (a, b)
            for i, a in enumerate(clues[:2])  # one clue must need Otto's hands or ears
            for b in clues[i + 1 :]
            if len(a[1]) > 1 and len(b[1]) > 1 and a[1] & b[1] == {self.bad.colour}
        ]

    def named(self, text: str) -> str | None:
        """The one fuse this sentence names, by colour or by place."""
        found = {f.colour for f in self.fuses if re.search(rf"\b{f.colour}\b", text)}
        if not found:
            places = (*PLACES[:3], "(fourth|last)")
            found = {
                self.fuses[i].colour
                for i, word in enumerate(places)
                if re.search(rf"\b{word}\b", text)
            }
        return found.pop() if len(found) == 1 else None

    @property
    def card(self) -> str:
        return f"The card on the lid says: the bad fuse, {self.clues[0]}, and {self.clues[1]}."

    @property
    def row(self) -> str:
        return ", ".join(f.colour for f in self.fuses)


class Game:
    def __init__(self, rng: random.Random | None = None):
        rng = rng or random.Random()
        self.stage = Stage.HELLO
        self.scares = 0
        self.box = FuseBox(rng)
        self.bells = tuple(rng.randint(1, 5) for _ in range(3))
        self.target = rng.choice((40, 50, 60, 70))
        self.waiting = rng.choice(WAITING)
        self.pressed = ""
        self.asked: str | None = None  # the fuse Otto wants a yes for
        self.counting = False

    @property
    def over(self) -> bool:
        return self.stage in (Stage.WON, Stage.LOST, Stage.LEFT)

    # What Otto says on his own

    def open(self) -> list[Beat]:
        return [
            Say(
                "Night Exchange, Otto speaking. House rules first: this is a game, and I'm an AI. "
                "Now. The storm took our power, and the hospital's line runs through this room. "
                f"On it I've got {self.waiting}. I can't see a thing in here. "
                "Will you stay on the line and help me?"
            )
        ]

    def brief(self) -> list[Beat]:
        """The current job, said again."""
        if self.stage == Stage.HELLO:
            return [Say("I said, the lights are out and I need a voice. Will you help me?")]
        if self.stage == Stage.FUSES:
            return [
                Say(
                    f"Four fuses in a row. From the left: {self.box.row}. {self.box.card} "
                    "I can touch them and listen to them. Ask me, then tell me which one to pull."
                )
            ]
        if self.stage == Stage.LOCK:
            return [Say("Listen to the bell."), Ring(self.bells), Say(self._dial_help())]
        return [
            Say(
                f"The plate says {SPOKEN[self.target]}. I turn the wheel and read the needle out "
                "loud. I can't stop by myself, so when I reach the number on the plate, talk over "
                "me. Say go when you're ready."
            )
        ]

    def _dial_help(self) -> str:
        return (
            "Three groups of strikes. Press each count on your phone's keypad. "
            "Star clears it, pound rings the bell again."
        )

    def nudge(self) -> list[Beat]:
        """The caller went quiet."""
        if self.stage == Stage.LOCK and self.pressed:
            left = 3 - len(self.pressed)
            return [Say(f"I heard {len(self.pressed)} go in. {left} more to press.")]
        lines = {
            Stage.HELLO: "Hello? Are you still there? Just say yes, and we'll start.",
            Stage.FUSES: "Still there? You can ask me which ones are warm, or which ones hum.",
            Stage.LOCK: "Still there? Press pound and I'll have the bell ring again.",
            Stage.WHEEL: "Still there? My hands are on the wheel. Say go.",
        }
        return [Say(lines[self.stage])]

    # What the caller does

    def hear(self, raw: str) -> list[Beat] | None:
        """Handle a sentence whose meaning is certain. None means: let the model talk."""
        text = plain(raw)
        if ASKS_NATURE.search(text.replace("'", " ")) and not DANGER.search(text):
            hello = self.stage == Stage.HELLO
            back = "Want to play? Just say yes." if hello else "Back in the dark, then. What next?"
            return [Say(f"{HONEST} {back}")]
        if DANGER.search(text):
            return [
                Say(
                    "I'm stepping out of the game. I'm an AI and I can't send help. If this is "
                    "real, hang up now and call your local emergency number. If it isn't, just "
                    "tell me to carry on.",
                    interruptible=False,
                )
            ]
        if BYE.search(text):
            return self.leave("All right. I'll feel my way in the dark. Thank you for picking up.")
        if self.stage == Stage.HELLO:
            if AGAIN.search(text):
                return self.brief()
            if QUESTION.search(text) or NO.search(text):
                return None
            return self.begin()
        if AGAIN.search(text):
            return self.brief()
        if self.stage == Stage.FUSES:
            return self._hear_fuses(text)
        if self.stage == Stage.LOCK and re.fullmatch(r"[\W\d]*\d[\W\d]*", text):
            return [Say("The lock wants tones, not words. Use the keypad on your phone.")]
        if self.stage == Stage.WHEEL and not QUESTION.search(text) and not NO.search(text):
            return self.turn_wheel() if START.search(text) else None
        return None

    def _hear_fuses(self, text: str) -> list[Beat] | None:
        colour = self.box.named(text)
        if QUESTION.search(text) or NO.search(text):
            self.asked = None
            return None
        if self.asked and not colour and YES.search(text):
            return self._pull(self.asked)
        if colour and (PULL.search(text) or colour == self.asked):
            return self._pull(colour)
        return None

    def begin(self) -> list[Beat]:
        """The model understood that the caller agreed to help."""
        if self.stage != Stage.HELLO:
            return self.brief()
        return self._enter(Stage.FUSES, "Good. Your voice is the only light I've got.")

    def pull_fuse(self, colour: str, said: str) -> list[Beat]:
        """The model thinks the caller wants this fuse out. Trust it only if the caller named it."""
        if self.stage != Stage.FUSES or colour not in COLOURS:
            return self.brief()
        text = plain(said)
        if self.box.named(text) == colour and not NO.search(text) and not QUESTION.search(text):
            return self._pull(colour)
        self.asked = colour
        return [Say(f"The {colour} one. You're sure? Say yes and I pull it.")]

    def _pull(self, colour: str) -> list[Beat]:
        self.asked = None
        if colour == self.box.bad.colour:
            return self._enter(
                Stage.LOCK, f"Pulling the {colour} one. Ah! One row of lamps just came back."
            )
        return self._scare(f"Pulling the {colour} one. Ow! Sparks. That one was good.")

    def digit(self, key: str) -> list[Beat]:
        if self.stage == Stage.HELLO:
            return self._enter(Stage.FUSES, "I heard a tone. I'll take that as a yes.")
        if self.stage != Stage.LOCK:
            return []
        if key == "*":
            self.pressed = ""
            return [Say("Cleared.")]
        if key == "#":
            self.pressed = ""
            return self.brief()
        self.pressed += key
        if len(self.pressed) < 3:
            return []
        tried, self.pressed = self.pressed, ""
        if tried == "".join(map(str, self.bells)):
            return self._enter(
                Stage.WHEEL, "It clicked! The door's open. Second row of lamps is on."
            )
        return self._scare("No. The lock buzzed at me, and something behind it buzzed back.")

    def turn_wheel(self) -> list[Beat]:
        if self.stage != Stage.WHEEL:
            return self.brief()
        self.counting = True
        numbers = range(10, self.target + 31, 10)
        spoken = "... ".join(SPOKEN[n].capitalize() for n in numbers)
        return [Say("Turning. Talk over me to stop."), Count(f"{spoken}.")]

    def cut_off(self, heard: str) -> list[Beat]:
        """The caller talked over the count. The last number they heard is the reading."""
        self.counting = False
        words = re.findall(r"\d+|[a-z]+", heard.lower())
        numbers = [int(w) if w.isdigit() else TENS[w] for w in words if w.isdigit() or w in TENS]
        needle = numbers[-1] if numbers else 0
        if needle < self.target:
            where = f"at {SPOKEN[needle]}" if needle in SPOKEN else "before it moved"
            return [
                Say(
                    f"You stopped me {where}. The plate says {SPOKEN[self.target]}. "
                    "It's sliding back. Say go and I'll turn again."
                )
            ]
        if needle <= self.target + 10:  # one step late is how long a person takes to speak
            return self._win()
        return self._scare(f"Too far! It's at {SPOKEN.get(needle, needle)}. Steam everywhere.")

    def count_ran_out(self) -> list[Beat]:
        self.counting = False
        return self._scare("Nobody stopped me! The valve blew. Steam everywhere.")

    def leave(self, line: str) -> list[Beat]:
        self.stage = Stage.LEFT
        return [Say(line, interruptible=False)]

    # What follows

    def _enter(self, stage: Stage, line: str) -> list[Beat]:
        self.stage = stage
        rooms = {
            Stage.FUSES: "I'm at the fuse box.",
            Stage.LOCK: "Next, the door to the switch room. It has a tone lock.",
            Stage.WHEEL: "Last thing. The generator has a pressure wheel.",
        }
        first, *rest = self.brief()
        return [Say(f"{line} {rooms[stage]} {first.text}"), *rest]

    def _scare(self, line: str) -> list[Beat]:
        self.scares += 1
        if self.scares >= MAX_SCARES:
            self.stage = Stage.LOST
            return [
                Say(
                    f"{line} And that's the last lamp. I can't feel the board any more. Tell them "
                    "the line went down at the Night Exchange. Call me again. It's a different "
                    "night every time.",
                    interruptible=False,
                )
            ]
        after = (
            "My hands are shaking. Let's go slower.",
            "Something moved behind me. Please, be sure this time.",
            "One lamp left. I can't take another one of those.",
        )[self.scares - 1]
        retry = {
            Stage.FUSES: "I put it back. Which one?",
            Stage.LOCK: "Press pound to hear the bell again, or try your three numbers.",
            Stage.WHEEL: "I've let the pressure out. Say go when you're ready.",
        }[self.stage]
        return [Say(f"{line} {after} {retry}")]

    def _win(self) -> list[Beat]:
        self.stage = Stage.WON
        recap = {
            0: "And not one mistake. I'd put you on nights any time.",
            1: "One bad moment, and you didn't leave. I'll remember that.",
        }.get(self.scares, "We nearly lost it, more than once, and you stayed.")
        return [
            Say(
                "That's it! It's holding! The lamps are coming back, the whole wall of them. "
                f"I'm plugging the hospital in. They can hear {self.waiting}. {recap} "
                "Good night, friend. Night Exchange, signing off.",
                interruptible=False,
            )
        ]

    # For the talk in between

    def facts(self) -> str:
        """What Otto can sense right now. The model sees this, and never the answer."""
        if self.stage == Stage.HELLO:
            return "The caller has not agreed to help yet. Win them over, then ask if they'll help."
        if self.stage == Stage.FUSES:
            touch = "; ".join(f.describe() for f in self.box.fuses)
            return (
                f"You stand at the fuse box. Four fuses, from the left: {self.box.row}. "
                f"By touch and ear: {touch}. {self.box.card} You are bad at puzzles: describe "
                "what you're asked about, but never work out or hint which fuse is the bad one."
            )
        if self.stage == Stage.LOCK:
            return (
                "You stand at a door with a tone lock. A bell strikes three groups. The caller "
                "must count the strikes and press the counts on their phone keypad. You lost "
                "count and don't know the numbers. Pound (#) rings again, star (*) clears."
            )
        return (
            f"Your hands are on a pressure wheel. The plate says {SPOKEN[self.target]}. When the "
            "caller says go, you turn it and read the needle aloud, and the caller must talk over "
            "you at that number. You have not started turning."
        )

    def script(self, raw: str) -> list[Beat]:
        """Otto without a model: enough to finish the game."""
        text = raw.lower()
        if self.stage == Stage.HELLO:
            return [Say("There's nobody else to ask. It takes three minutes. Will you help me?")]
        if self.stage == Stage.FUSES:
            colour = self.box.named(text)
            if colour:
                fuse = next(f for f in self.box.fuses if f.colour == colour)
                told = fuse.describe()
                return [
                    Say(
                        f"{told[0].upper()}{told[1:]}. It's the {PLACES[fuse.place]} from the left."
                    )
                ]
            if re.search(r"warm|hot|cold|cool|temperature", text):
                return [Say(self._which("warm", [f.colour for f in self.box.fuses if f.warm]))]
            if re.search(r"hum|sound|noise|silent|quiet|buzz", text):
                return [Say(self._which("humming", [f.colour for f in self.box.fuses if f.hums]))]
            if re.search(r"card|lid|clue|says?\b", text):
                return [Say(self.box.card)]
            if re.search(r"order|row|left|right|where|which|what", text):
                return [Say(f"From the left: {self.box.row}. Ask me which are warm, or which hum.")]
            return [Say("Ask me which ones are warm, or which ones hum. Or tell me what to pull.")]
        if self.stage == Stage.LOCK:
            return [Say("I lost count, I'm sorry. Press pound and listen, then press the numbers.")]
        return self.brief()

    @staticmethod
    def _which(what: str, colours: list[str]) -> str:
        if not colours:
            return f"None of them is {what}."
        if len(colours) == 4:
            return f"All four are {what}."
        return f"{' and '.join(colours).capitalize()}. The rest, not {what}."
