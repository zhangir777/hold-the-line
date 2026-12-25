import random

import pytest

from hold_the_line import bells
from hold_the_line.game import MAX_SCARES, Count, Game, Ring, Say, Stage, honest


def game_at(stage: Stage, seed: int = 1) -> Game:
    game = Game(random.Random(seed))
    if stage != Stage.HELLO:
        game.hear("yes")
    if stage in (Stage.LOCK, Stage.WHEEL):
        game.hear(f"pull the {game.box.bad.colour} one")
    if stage == Stage.WHEEL:
        for count in game.bells:
            game.digit(str(count))
    assert game.stage == stage
    return game


def spoken(beats) -> str:
    return " ".join(b.text for b in beats if isinstance(b, Say))


def matches(clue: str, box) -> set[str]:
    """Solve a clue the way a caller would, from the words alone."""
    found = set()
    for fuse in box.fuses:
        near = {f.colour for f in box.fuses if abs(f.place - fuse.place) == 1}
        end = fuse.place in (0, 3)
        checks = {
            "it runs warm": fuse.warm,
            "it runs cold": not fuse.warm,
            "it hums": fuse.hums,
            "it makes no sound": not fuse.hums,
            "it sits at one end of the row": end,
            "it is not at either end of the row": not end,
            **{f"it sits right beside the {c} one": c in near for c in near},
        }
        if checks.get(clue):
            found.add(fuse.colour)
    return found


def test_every_night_has_one_answer_and_needs_both_clues():
    for seed in range(500):
        box = Game(random.Random(seed)).box
        first, second = (matches(clue, box) for clue in box.clues)
        assert first & second == {box.bad.colour}
        assert len(first) > 1 and len(second) > 1


def test_a_perfect_call_wins():
    for seed in range(100):
        game = game_at(Stage.WHEEL, seed)
        *_, count = game.hear("go")
        assert isinstance(count, Count)
        heard = count.text.split("... ")[: game.target // 10]
        assert "not one mistake" in spoken(game.cut_off("... ".join(heard)))
        assert game.stage == Stage.WON


@pytest.mark.parametrize(
    "said",
    [
        "is it the {} one?",
        "don't pull the {} one",
        "what about {}",
        "the {} one is warm, you said",
        "should we pull the {} one",
    ],
)
def test_questions_and_refusals_never_pull_a_fuse(said):
    game = game_at(Stage.FUSES)
    assert game.hear(said.format(game.box.bad.colour)) is None
    assert game.stage == Stage.FUSES and game.scares == 0


def test_places_and_polite_orders_work():
    for seed in range(20):
        game = game_at(Stage.FUSES, seed)
        place = ("first", "second", "third", "last")[game.box.bad.place]
        game.hear(f"Could you please pull the {place} one?")
        assert game.stage == Stage.LOCK


def test_the_model_cannot_pull_a_fuse_the_caller_did_not_name():
    game = game_at(Stage.FUSES)
    bad = game.box.bad.colour
    assert "sure" in spoken(game.pull_fuse(bad, "the one you like most"))
    assert game.stage == Stage.FUSES
    game.hear("yes, do it")
    assert game.stage == Stage.LOCK


def test_a_no_clears_the_question():
    game = game_at(Stage.FUSES)
    game.pull_fuse(game.box.bad.colour, "that one")
    assert game.hear("no, wait") is None
    assert game.hear("okay") is None
    assert game.stage == Stage.FUSES


def test_lock_rings_clears_and_rejects():
    game = game_at(Stage.LOCK)
    assert Ring(game.bells) in game.digit("#")
    game.digit("5")
    game.digit("*")
    assert game.pressed == ""
    for key in "999":
        game.digit(key)
    assert game.scares == 1 and game.stage == Stage.LOCK
    assert "keypad" in spoken(game.hear("3 1 4"))


@pytest.mark.parametrize(
    ("late", "stage", "scares"),
    [(-10, Stage.WHEEL, 0), (0, Stage.WON, 0), (10, Stage.WON, 0), (20, Stage.WHEEL, 1)],
)
@pytest.mark.parametrize("digits", [True, False])
def test_the_wheel_stops_where_the_caller_cut_in(late, stage, scares, digits):
    game = game_at(Stage.WHEEL)
    *_, count = game.hear("go")
    needle = game.target + late
    words = count.text.split("... ")[: needle // 10]
    game.cut_off(f"{needle - 10}, {needle}" if digits else "... ".join(words))
    assert (game.stage, game.scares) == (stage, scares)
    assert not game.counting


def test_cut_off_before_any_number_costs_nothing():
    game = game_at(Stage.WHEEL)
    game.hear("go")
    assert "before it moved" in spoken(game.cut_off("Turning. Talk over"))
    assert game.scares == 0


def test_too_many_scares_end_the_night():
    game = game_at(Stage.WHEEL)
    for _ in range(MAX_SCARES):
        game.hear("go")
        last = game.count_ran_out()
    assert game.stage == Stage.LOST and not last[0].interruptible


@pytest.mark.parametrize("said", ["This is a real emergency", "I can't breathe", "call 911"])
def test_real_danger_leaves_the_story(said):
    for stage in (Stage.HELLO, Stage.FUSES, Stage.LOCK, Stage.WHEEL):
        assert "local emergency number" in spoken(game_at(stage).hear(said))


def test_the_model_is_never_told_the_answers():
    lock = game_at(Stage.LOCK)
    assert not any(ch.isdigit() for ch in lock.facts())
    assert "bad one is" not in game_at(Stage.FUSES).facts()


def test_the_opening_says_it_is_a_game_and_an_ai():
    text = spoken(Game().open())
    assert "this is a game" in text and "I'm an AI" in text


def test_script_alone_can_answer_every_clue():
    game = game_at(Stage.FUSES)
    warm = spoken(game.script("which ones are warm?"))
    for fuse in game.box.fuses:
        named = fuse.colour in warm.lower() or warm.startswith("All four")
        assert named == fuse.warm


def test_bell_sound_has_the_right_strikes():
    groups = (3, 1, 5)
    times = bells.strike_times(groups)
    gaps = [b - a for a, b in zip(times, times[1:], strict=False)]
    assert len(times) == 9 and sum(gap > 1 for gap in gaps) == 2
    assert bells.wav(groups)[:4] == b"RIFF"


@pytest.mark.parametrize(
    "asked",
    [
        "Who is this? Are you a real person?",
        "wait, are you an AI?",
        "Am I talking to a robot",
        "You're a recording, aren't you?",
        "you sound like a machine",
        "is this a real human",
    ],
)
def test_the_question_about_being_a_person_gets_a_true_answer(asked):
    [said] = Game(random.Random(1)).hear(asked)
    assert "I'm an AI" in said.text


@pytest.mark.parametrize("asked", ["is this the real fuse", "are you by the machine room door"])
def test_other_questions_are_left_to_the_model(asked):
    game = Game(random.Random(1))
    game.begin()
    assert game.hear(asked) is None


@pytest.mark.parametrize(
    "line", ["I'm a real person, though.", "I am not a robot.", "I'm just a human being, sir."]
)
def test_a_model_that_claims_to_be_human_is_corrected(line):
    assert "I'm an AI" in honest(line)


@pytest.mark.parametrize(
    "line", ["I'm an AI playing Otto.", "I'm at the machine.", "I'm frightened."]
)
def test_other_lines_pass(line):
    assert honest(line) == line
