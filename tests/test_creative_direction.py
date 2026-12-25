import pytest

from myzing.creative import brainstorm


@pytest.mark.parametrize("key,note", [
    ("adapt", "Have your presenter give a vital rule, pause for the next one, then show the cost of forgetting the first."),
    ("adapt", "Put an accurate count beside your search. Follow it with three genuinely different examples that answer the same query."),
    ("why", "A long pause makes the jump feel bigger."),
    ("observation", "The finger lifts before the second click."),
])
def test_notes_never_become_spoken_lines(key, note):
    card = {key: note, "quote": ""}
    shots = [dict(line=part.upper(), action="", text="") for part in note.split(",")]
    with pytest.raises(ValueError, match="directing note"):
        brainstorm._check_dialogue(card, shots)


def test_common_words_do_not_block_dialogue():
    brainstorm._check_dialogue({"adapt": "Keep it short."}, [
        dict(line="Keep it short. I have a meeting.", action="", text="")
    ])
