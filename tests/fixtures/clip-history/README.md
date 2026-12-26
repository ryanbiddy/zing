# Clip projects an older Zing saved

`whole-take-trimmed/`, `film/` and `film-answer.json` were written by Zing itself, not by hand. A checkout of commit
`8636bf66` ran them with:

```bash
python tests/clip_yardstick.py PATH_TO_THAT_CHECKOUT --write-old FOLDER
```

- `whole-take-trimmed`: one whole take, then `zing factory trim` to 1-5 seconds. That version did not record that it was trimmed.
- `film`: one clip made of two spans. That version saved the moved cut points over the picked ones.
- `film-answer.json`: the answer the person (or the agent) gave, with the picked times.

`source.json` is left out because it holds a machine path. The test fills it in.

`nasa.json` is a short excerpt of the two speech passes over a public-domain NASA broadcast. `said_out_loud` is what a person
hears in it, including the "Anne" that the careful pass missed.
