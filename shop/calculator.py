"""How much paint a room needs. The page and the tests both use this one function."""
from dataclasses import dataclass
from math import ceil

from . import store


@dataclass
class Estimate:
    area: int          # wall area left after doors and windows, for one coat
    to_cover: int      # area times coats
    gallons: int
    quarts: int
    primer_gallons: int
    needed: float      # exact gallons, shown so people can check our rounding

    @property
    def cans(self):
        parts = [f"{n} {word}{'s' if n > 1 else ''}" for n, word in ((self.gallons, "gallon"), (self.quarts, "quart")) if n]
        return " and ".join(parts)


def estimate(*, length, width, height, doors, windows, coats, primer=False):
    """A wall is a room with width 0: only its own length counts."""
    length, width, height = float(length), float(width or 0), float(height)
    around = 2 * (length + width) if width else length
    gross = around * height
    # Never subtract more than most of the wall. Ten windows on a short wall is a typing mistake.
    openings = min(doors * store.DOOR_AREA + windows * store.WINDOW_AREA, gross * .7)
    area = gross - openings
    to_cover = area * coats
    gallons = int(to_cover // store.COVERAGE)
    quarts = ceil(round((to_cover - gallons * store.COVERAGE) / store.QUART_COVERAGE, 6))
    if quarts >= 3:  # three quarts cost more than a gallon
        gallons, quarts = gallons + 1, 0
    if not gallons and not quarts:
        quarts = 1
    return Estimate(area=round(area), to_cover=round(to_cover), gallons=gallons, quarts=quarts,
                    primer_gallons=ceil(area / 250) if primer else 0, needed=round(to_cover / store.COVERAGE, 2))
