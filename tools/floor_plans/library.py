"""Every floor of every building with a plan: fitted to the map, split into spaces, and cached.

One floor of each building is fitted to the building's mapped outline (sheet.fit): the `main` one,
or the `fitted` one if the main floor hasn't the shape that's mapped. The others are laid over it
wall for wall (stack.py), or over the floor their settings say they're `on`, and then settled one on
the next, from that floor up and down (settle.py).
"""

from __future__ import annotations

import hashlib
import json
import pickle
from collections.abc import Callable
from concurrent.futures import Executor
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import numpy as np
from settle import Ground, settle
from sheet import METERS_PER_POINT, Fit, Sheet, fit
from shapely.ops import unary_union
from spaces import Spaces, split
from stack import stack, wall_points

HERE = Path(__file__).resolve().parent
SPACING = 0.3  # meters between the points a fitted floor's walls are kept as


@dataclass(frozen=True)
class Floor:
    code: str
    name: str

    def __str__(self) -> str:
        return f"{self.code} {self.name}"


class Library:
    def __init__(self, folder: Path, cache: Path, outlines: dict):
        self.folder, self.cache, self.outlines = folder, cache, outlines
        self.settings = json.loads((folder / "halls.json").read_text())["buildings"]
        groups = json.loads((folder / "halls.json").read_text())["together"]
        self.groups = {code: group for group in groups for code in group}

    def floors(self) -> list[Floor]:
        return [Floor(code, name) for code, own in self.settings.items() for name in own["floors"]]

    def fitted(self, code: str) -> str:
        """The floor that's laid on the map, for the others to be laid over."""
        return self.settings[code].get("fitted", self.settings[code]["main"])

    def of(self, floor: Floor) -> dict:
        return self.settings[floor.code]["floors"][floor.name]

    def load(self, pool: Executor, chosen: list[Floor]) -> dict[Floor, Spaces]:
        """The spaces of some floors, reading only the sheets that changed since last time."""
        codes = sorted({f.code for f in chosen})
        wanted = [f for f in self.floors() if f.code in codes]
        mains = {c: Floor(c, self.fitted(c)) for c in codes}
        first = {self.of(f)["sheet"]: f for f in mains.values()}
        placed = dict(zip(first, pool.map(partial(self.fit_main), first.values())))
        others = {self.of(f)["sheet"]: f for f in wanted if self.of(f)["sheet"] not in placed}
        jobs = [(f, *placed[self.of(mains[f.code])["sheet"]]) for f in others.values()]
        placed.update(zip(others, pool.map(self.fit_other, jobs)))
        jobs = [(c, {f.name: placed[self.of(f)["sheet"]][0] for f in wanted if f.code == c}) for c in codes]
        settled = {Floor(c, name): fit for c, found in zip(codes, pool.map(self.settled, jobs)) for name, fit in found.items()}
        return dict(zip(chosen, pool.map(self.split, [(f, settled[f]) for f in chosen])))

    def settled(self, job: tuple[str, dict[str, Fit]]) -> dict[str, Fit]:
        """A building's floors, each lined up with the next one towards the fitted floor."""
        code, placed = job
        names, main = list(placed), self.fitted(code)
        inputs = [self.outlines[code].wkb, json.dumps([names, main]).encode()]
        inputs += [array.tobytes() for fit in placed.values() for array in (fit.matrix, fit.shift)]

        def make():
            ground, middle, found = Ground(self.outlines[code]), names.index(main), {main: placed[main]}
            sheet = lambda name: self.sheet(self.of(Floor(code, name)))
            first = ground.walls(sheet(main), placed[main])
            for side in (names[middle + 1 :], names[:middle][::-1]):
                below = first
                for name in side:
                    found[name], below = settle(sheet(name), placed[name], below, ground)
            return {name: found[name] for name in names}

        return self.kept(f"settled-{code}", inputs, ("sheet", "settle"), make)

    def kept(self, name: str, inputs: list[bytes], sources: tuple[str, ...], make: Callable):
        """What `make` returned last time, if nothing it depends on has changed."""
        code = [(HERE / f"{source}.py").read_bytes() for source in sources]
        key = hashlib.sha256(b"|".join([*inputs, *code])).hexdigest()[:16]
        path = self.cache / f"{name}-{key}.pickle"
        if path.exists():
            return pickle.loads(path.read_bytes())
        made = make()
        self.cache.mkdir(parents=True, exist_ok=True)
        for old in self.cache.glob(f"{name}-????????????????.pickle"):
            old.unlink()
        path.write_bytes(pickle.dumps(made))
        return made

    def sheet(self, own: dict) -> Sheet:
        """A floor's sheet, stretched if its building is mapped a little out of shape: halls that
        stopped short of the mapped walls, or ran past them, wouldn't line up with anything."""
        sheet = Sheet(self.folder / f"{own['sheet']}.pdf", own.get("crop"))
        if "stretch" in own:
            sheet.size = tuple(np.array(sheet.size) * own["stretch"])
            for stroke in sheet.strokes:
                stroke.points = [tuple(point) for point in np.array(stroke.points) * own["stretch"]]
        return sheet

    def inputs(self, own: dict, keys: tuple[str, ...]) -> list[bytes]:
        pdf = (self.folder / f"{own['sheet']}.pdf").read_bytes()
        stretch = [json.dumps(own["stretch"]).encode()] if "stretch" in own else []
        return [pdf, json.dumps({k: own.get(k) for k in ("crop", *keys)}).encode(), *stretch]

    def fit_main(self, floor: Floor) -> tuple[Fit, np.ndarray]:
        """The fit, and points along the floor's walls on the map, to lay the others over."""
        own = self.of(floor)
        together = [*self.groups.get(floor.code, [floor.code]), *self.settings[floor.code].get("with", [])]
        target = unary_union([self.outlines[c].buffer(0.3) for c in together])

        def make():
            sheet = self.sheet(own)
            found = fit(sheet, target, own.get("scale"), own.get("angle"))
            return found, found(wall_points(sheet, SPACING / (found.scale * METERS_PER_POINT)))

        return self.kept(f"fit-{own['sheet']}", [*self.inputs(own, ("scale", "angle")), target.wkb], ("sheet", "stack"), make)

    def fit_other(self, job: tuple[Floor, Fit, np.ndarray]) -> tuple[Fit, np.ndarray]:
        floor, reference, below = job
        own = self.of(floor)
        if "on" in own:
            under = Floor(floor.code, own["on"])
            reference, below = self.fit_other((under, reference, below))
        inputs = [*self.inputs(own, ("scale", "angle")), reference.matrix.tobytes(), reference.shift.tobytes()]

        def make():
            sheet = self.sheet(own)
            found, agreement = stack(sheet, below, reference, own.get("scale"), own.get("angle"))
            print(f"{own['sheet']}: agrees {agreement:.2f}, scale {found.scale:.0f}, angle {found.angle:.1f}", flush=True)
            return found, found(wall_points(sheet, SPACING / (found.scale * METERS_PER_POINT)))

        return self.kept(f"fit-{own['sheet']}", inputs, ("sheet", "stack"), make)

    def split(self, job: tuple[Floor, Fit]) -> Spaces:
        floor, placed = job
        own, outline = self.of(floor), self.outlines[floor.code]
        inputs = [*self.inputs(own, ("doorway", "gaps", "cuts")), placed.matrix.tobytes(), placed.shift.tobytes(), outline.wkb]

        def make():
            return split(self.sheet(own), placed, outline, own.get("cuts") or (), own.get("doorway"), own.get("gaps"))

        return self.kept(f"spaces-{floor.code}-{floor.name}", inputs, ("sheet", "spaces", "tidy", "treads"), make)
