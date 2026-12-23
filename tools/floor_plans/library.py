"""Every floor of every building with a plan: fitted to the map, split into spaces, and cached.

One floor of each building, the `main` one, is fitted to the building's mapped outline (sheet.fit).
The others are laid over it wall for wall (stack.py), or over the floor their settings say they're
`on`.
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

    def of(self, floor: Floor) -> dict:
        return self.settings[floor.code]["floors"][floor.name]

    def load(self, pool: Executor, chosen: list[Floor]) -> dict[Floor, Spaces]:
        """The spaces of some floors, reading only the sheets that changed since last time."""
        codes = sorted({f.code for f in chosen})
        mains = {c: Floor(c, self.settings[c]["main"]) for c in codes}
        first = {self.of(f)["sheet"]: f for f in mains.values()}
        fitted = dict(zip(first, pool.map(partial(self.fit_main), first.values())))
        others = {self.of(f)["sheet"]: f for f in chosen if self.of(f)["sheet"] not in fitted}
        jobs = [(f, *fitted[self.of(mains[f.code])["sheet"]]) for f in others.values()]
        placed = {**{name: found[0] for name, found in fitted.items()}, **dict(zip(others, pool.map(self.fit_other, jobs)))}
        jobs = [(f, placed[self.of(f)["sheet"]]) for f in chosen]
        return dict(zip(chosen, pool.map(self.split, jobs)))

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
        return Sheet(self.folder / f"{own['sheet']}.pdf", own.get("crop"))

    def inputs(self, own: dict, keys: tuple[str, ...]) -> list[bytes]:
        pdf = (self.folder / f"{own['sheet']}.pdf").read_bytes()
        return [pdf, json.dumps({k: own.get(k) for k in ("crop", *keys)}).encode()]

    def fit_main(self, floor: Floor) -> tuple[Fit, np.ndarray]:
        """The fit, and points along the floor's walls to lay the others over."""
        own = self.of(floor)
        together = [*self.groups.get(floor.code, [floor.code]), *self.settings[floor.code].get("with", [])]
        target = unary_union([self.outlines[c].buffer(0.3) for c in together])

        def make():
            sheet = self.sheet(own)
            found = fit(sheet, target, own.get("scale"), own.get("angle"))
            return found, found(wall_points(sheet, SPACING / (found.scale * METERS_PER_POINT)))

        return self.kept(f"fit-{own['sheet']}", [*self.inputs(own, ("scale", "angle")), target.wkb], ("sheet", "stack"), make)

    def fit_other(self, job: tuple[Floor, Fit, np.ndarray]) -> Fit:
        floor, reference, below = job
        own = self.of(floor)
        if "on" in own:
            under = Floor(floor.code, own["on"])
            reference = self.fit_other((under, reference, below))
            below = reference(wall_points(self.sheet(self.of(under)), SPACING / (reference.scale * METERS_PER_POINT)))
        inputs = [*self.inputs(own, ("scale", "angle")), reference.matrix.tobytes(), reference.shift.tobytes()]

        def make():
            found, agreement = stack(self.sheet(own), below, reference, own.get("scale"), own.get("angle"))
            print(f"{own['sheet']}: agrees {agreement:.2f}, scale {found.scale:.0f}, angle {found.angle:.1f}", flush=True)
            return found

        return self.kept(f"fit-{own['sheet']}", inputs, ("sheet", "stack"), make)

    def split(self, job: tuple[Floor, Fit]) -> Spaces:
        floor, placed = job
        own, outline = self.of(floor), self.outlines[floor.code]
        inputs = [*self.inputs(own, ("doorway", "gaps", "cuts")), placed.matrix.tobytes(), placed.shift.tobytes(), outline.wkb]

        def make():
            return split(self.sheet(own), placed, outline, own.get("cuts") or (), own.get("doorway"), own.get("gaps"))

        return self.kept(f"spaces-{floor.code}-{floor.name}", inputs, ("sheet", "spaces", "tidy", "treads"), make)
