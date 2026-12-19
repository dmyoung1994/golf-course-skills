# Pacific Headlands

Three invented holes, from AI-generated pictures to course data with the
[concept-to-course](../../skills/concept-to-course/SKILL.md) skill.

- `pictures/`: a poster with a small plan of each hole, and a tee view of each
- `pictures.json`: what was read off them, in pixels
- `design.json`: the course that came of it, in metres

To rebuild it, copy this folder somewhere and use the copy as `WORK`, from the skill's
`scripts` folder:

```bash
python make-land.py --work WORK
python build-design.py --work WORK
python match-view.py --work WORK
```

Then open `WORK/review/match-1.jpg` to `match-3.jpg`. Run `trace-plan.py` first to start again from the
pictures; after it, `match-view.py --keep` puts back what only the tee views show, then
build again.

Where the pictures disagree: the poster's plan of hole 1 has bunkers along the right of the fairway where
its tee view shows cliff (the plan was followed), and the lagoon on hole 3 is only in the tee view
(the tee view was followed).

The shoreline was drawn by hand after the first build. The tee views are full of water that
the poster's plans do not show at the tees, so on holes 1 and 2 `land.coast.sea` brings the sea in to the tees, and
`land.spots` steps hole 1's tees down toward it. Without that the sea was in the data but out of sight.

On the last run, marked points landed a typical 3.3%, 0.2% and 1.1% of the picture's width from where the art puts them
(holes 1, 2 and 3). Hole 1 is the loosest because of that disagreement. `match-view.py` draws
plain shapes on purpose: it is for checking positions, not for looks. The engine pictures in the main README
are this data, loaded into a game engine. That engine moved seven of the fifteen trees 4 to 11 m, to keep
their crowns clear of tees, greens and fairways.
