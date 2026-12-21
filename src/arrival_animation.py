"""Arrival animations for the LED board.

When a departure first reaches 0 minutes, the board can hide the inbound and
outbound rows for about five seconds and send a train or bus across the
panels. Station Control can also preview that motion, and can turn the
automatic plays off. The on/off choice is stored so a restart keeps it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from typing import Iterable, List, Optional, Sequence, Tuple

from src.led_matrix import (
    AMBER,
    CELL_HEIGHT,
    WHITE,
    PixelMatrix,
    _abbreviate,
    color_for_line,
)
from src.transit_model import Departure

RGB = Tuple[int, int, int]

ANIMATION_SECONDS = 5.0
FRAME_SECONDS = 0.05
DEFAULT_SETTINGS_PATH = Path(".t-minus-pi-animations.json")

# Simple side-view sprites. `#` is body, `o` is a window, `.` is empty.
# Drawn facing right; outbound plays flip them.
def _train_car(cab: bool) -> tuple[str, ...]:
    """One boxy car, 24 pixels wide. The lead car has a sloped cab on the right."""
    if cab:
        return (
            "....####################",
            "..######################",
            ".#######################",
            "########################",
            "##oooo###oooo###oooo##o#",
            "##oooo###oooo###oooo##o#",
            "##oooo###oooo###oooo##o#",
            "##oooo###oooo###oooo##o#",
            "##oooo###oooo###oooo##o#",
            "########################",
            "########################",
            "########################",
            "########################",
            "#......................#",
            "##..#####......#####..##",
            "##..#####......#####..##",
            "....#####......#####....",
            ".....###........###.....",
        )
    return (
        "########################",
        "########################",
        "########################",
        "########################",
        "#oooo###oooo###oooo###o#",
        "#oooo###oooo###oooo###o#",
        "#oooo###oooo###oooo###o#",
        "#oooo###oooo###oooo###o#",
        "#oooo###oooo###oooo###o#",
        "########################",
        "########################",
        "########################",
        "########################",
        "#......................#",
        "#..#####......#####....#",
        "#..#####......#####....#",
        "...#####......#####.....",
        "....###........###......",
    )


def _join_cars(*cars: tuple[str, ...]) -> tuple[str, ...]:
    coupler = "##"
    rows = []
    for y in range(len(cars[0])):
        parts = [cars[0][y]]
        for car in cars[1:]:
            parts.append(coupler if 12 <= y <= 14 else "  ")
            parts.append(car[y])
        rows.append("".join(parts))
    return tuple(rows)


# Three cars, facing right. Outbound plays flip the whole train.
_TRAIN = _join_cars(_train_car(False), _train_car(False), _train_car(True))
_BUS = (
    "....########################....",
    "..############################..",
    ".##oooo##oooo##oooo##oooo##oo##.",
    "################################",
    "#..............................#",
    ".##..####..............####..##.",
    "...####..................####...",
)


def eta_label(departure: Departure) -> str:
    """Board and phone label for one departure. Zero minutes reads ``ARR``."""
    if departure.minutes <= 0:
        return "ARR"
    return str(departure.minutes)


def arrival_caption(line_hint: str, direction: str, bus: bool = False) -> str:
    """Short caption that fits the 128-pixel board, such as ``GREEN D IN ARR``."""
    way = "IN" if direction == "Inbound" else "OUT"
    hint = (line_hint or "").upper()
    if bus or hint.startswith("BUS"):
        number = hint.split("-", 1)[1] if "-" in hint else ""
        return f"BUS {number} {way} ARR".replace("  ", " ").strip()
    if hint.startswith("GREEN-") and len(hint) >= 7:
        return f"GREEN {hint[-1]} {way} ARR"
    family = hint.split("-", 1)[0] or "TRAIN"
    return f"{family} {way} ARR"


def departure_key(departure: Departure) -> tuple:
    """Stable id for one predicted arrival."""
    stamp = departure.arrival_time.isoformat()
    return (departure.direction, departure.destination, stamp, departure.trip_id or "")


def load_animations_enabled(path: Path = DEFAULT_SETTINGS_PATH) -> bool:
    """Return the saved on/off choice. Missing or unreadable files start on."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return True
    if isinstance(data, dict) and "enabled" in data:
        return bool(data["enabled"])
    return True


def save_animations_enabled(enabled: bool, path: Path = DEFAULT_SETTINGS_PATH) -> None:
    """Remember the on/off choice for the next start."""
    path.write_text(json.dumps({"enabled": bool(enabled)}) + "\n", encoding="utf-8")


@dataclass
class ArrivalCue:
    """One play of the arrival animation."""

    direction: str
    caption: str
    bus: bool
    color: RGB
    preview: bool = False


class ArrivalAnimator:
    """Watches ETAs, queues plays, and draws the current frame."""

    def __init__(
        self,
        enabled: Optional[bool] = None,
        settings_path: Path = DEFAULT_SETTINGS_PATH,
        duration: float = ANIMATION_SECONDS,
    ):
        self.settings_path = settings_path
        self.duration = duration
        self.enabled = load_animations_enabled(settings_path) if enabled is None else enabled
        self.station_id = ""
        self._seen: set[tuple] = set()
        self._primed = False
        self._queue: List[ArrivalCue] = []
        self.current: Optional[ArrivalCue] = None
        self._started = 0.0

    @property
    def playing(self) -> bool:
        return self.current is not None

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        save_animations_enabled(self.enabled, self.settings_path)
        if not self.enabled:
            # Drop queued automatic plays. A preview already on screen finishes.
            self._queue = [cue for cue in self._queue if cue.preview]

    def toggle(self) -> bool:
        self.set_enabled(not self.enabled)
        return self.enabled

    def cancel(self) -> None:
        """Stop the current play and drop anything waiting, e.g. after a station change."""
        self.current = None
        self._queue.clear()

    def request_preview(self, bus: bool, color: RGB) -> bool:
        """Start a caption-free preview if nothing is already playing."""
        if self.playing:
            return False
        self.current = ArrivalCue(
            direction="Inbound",
            caption="",
            bus=bus,
            color=color,
            preview=True,
        )
        self._started = monotonic()
        return True

    def observe(
        self,
        station_id: str,
        departures: Sequence[Departure],
        line_hint: str,
        bus: bool,
        color: RGB,
    ) -> None:
        """Queue a play when a watched departure first reaches 0 minutes."""
        if station_id != self.station_id:
            self.station_id = station_id
            self._seen = set()
            self._primed = False
            self.cancel()

        arriving = [dep for dep in departures if dep.minutes <= 0]
        keys = {departure_key(dep) for dep in arriving}
        if not self._primed:
            # Already arriving when this stop came on screen: not a new transition.
            self._seen = keys
            self._primed = True
            return

        fresh = [dep for dep in arriving if departure_key(dep) not in self._seen]
        self._seen |= keys
        if not self.enabled or not fresh:
            return
        fresh.sort(key=lambda dep: (0 if dep.direction == "Inbound" else 1, dep.arrival_time))
        for dep in fresh:
            self._queue.append(
                ArrivalCue(
                    direction=dep.direction,
                    caption=arrival_caption(line_hint, dep.direction, bus=bus),
                    bus=bus,
                    color=color,
                )
            )
        self._start_next()

    def tick(self, now: Optional[float] = None) -> bool:
        """Advance the current play. Returns True while a frame should be drawn."""
        if self.current is None:
            self._start_next()
        if self.current is None:
            return False
        clock = monotonic() if now is None else now
        if clock - self._started >= self.duration:
            self.current = None
            self._start_next(clock)
        return self.current is not None

    def progress(self, now: Optional[float] = None) -> float:
        if self.current is None or self.duration <= 0:
            return 1.0
        clock = monotonic() if now is None else now
        return max(0.0, min(1.0, (clock - self._started) / self.duration))

    def _start_next(self, now: Optional[float] = None) -> None:
        if self.current is not None or not self._queue:
            return
        self.current = self._queue.pop(0)
        self._started = monotonic() if now is None else now


def render_arrival_frame(
    matrix: PixelMatrix,
    cue: ArrivalCue,
    progress: float,
    station_name: str = "",
    clock: str = "",
    line_color: RGB = WHITE,
) -> None:
    """Draw one animation frame onto a cleared matrix."""
    width, height = matrix.width, matrix.height
    if not cue.preview:
        cols = width // 6
        right_x = width - 1
        name_cols = cols - len(clock) - (1 if clock else 0)
        matrix.draw_text(0, 0, _abbreviate(station_name, max(name_cols, 1)), line_color)
        if clock:
            matrix.draw_text_right(right_x, 0, clock, WHITE)
        if cue.caption:
            matrix.draw_text(0, CELL_HEIGHT, cue.caption, AMBER)

    sprite = _BUS if cue.bus else _TRAIN
    facing_right = cue.preview or cue.direction == "Inbound"
    if not facing_right:
        sprite = tuple(row[::-1] for row in sprite)
    sprite_w = len(sprite[0])
    sprite_h = len(sprite)
    travel = width + sprite_w
    if facing_right:
        x = int(-sprite_w + progress * travel)
    else:
        x = int(width - progress * travel)
    # Keep a tall train below the header and caption on an automatic play.
    min_y = 0 if cue.preview else CELL_HEIGHT * 2 + 2
    y = max(min_y, (height - sprite_h) // 2)
    _blit_sprite(matrix, sprite, x, y, cue.color)


def _blit_sprite(
    matrix: PixelMatrix,
    sprite: Iterable[str],
    origin_x: int,
    origin_y: int,
    color: RGB,
) -> None:
    window = (180, 220, 255)
    for row_i, row in enumerate(sprite):
        for col_i, cell in enumerate(row):
            if cell == ".":
                continue
            pixel = window if cell == "o" else color
            matrix.set_pixel(origin_x + col_i, origin_y + row_i, pixel)


def phone_departures(departures: Sequence[Departure]) -> List[dict]:
    """ETA rows for Station Control, inbound first, then outbound."""
    inbound = sorted(
        [dep for dep in departures if dep.direction == "Inbound"],
        key=lambda dep: dep.arrival_time,
    )
    outbound = sorted(
        [dep for dep in departures if dep.direction == "Outbound"],
        key=lambda dep: dep.arrival_time,
    )
    rows = []
    for dep in inbound + outbound:
        rows.append(
            {
                "direction": dep.direction,
                "destination": dep.destination,
                "minutes": dep.minutes,
                "eta": "ARR" if dep.minutes <= 0 else f"{dep.minutes} min",
            }
        )
    return rows


def board_color(line_hint: str, departures: Sequence[Departure]) -> RGB:
    if (line_hint or "").startswith("BUS"):
        return WHITE
    if departures:
        return color_for_line(departures[0].line, departures[0].branch)
    if line_hint:
        return color_for_line(line_hint)
    return WHITE
