"""Tests for arrival captions, queueing, drawing, and saved on/off state."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.arrival_animation import (
    ArrivalAnimator,
    arrival_caption,
    eta_label,
    load_animations_enabled,
    phone_departures,
    render_arrival_frame,
    save_animations_enabled,
)
from src.led_matrix import GREEN, WHITE, PixelMatrix, render_station_board
from src.transit_model import Departure


def _dep(direction: str, minutes: int, destination: str = "Park Street") -> Departure:
    now = datetime.now(timezone.utc)
    return Departure(
        "Fenway",
        "Green Line",
        "Green Line (D)",
        direction,
        destination,
        now + timedelta(minutes=minutes, seconds=5 if minutes else -5),
        branch="D",
    )


def test_zero_minutes_reads_arr():
    assert eta_label(_dep("Inbound", 0)) == "ARR"
    assert eta_label(_dep("Inbound", 4)) == "4"


def test_board_draws_arr_instead_of_zero():
    matrix = PixelMatrix(128, 64)
    render_station_board(
        matrix,
        "Fenway (D)",
        "",
        [_dep("Inbound", 0, "Union Square")],
        line_color=GREEN,
        clock="1:05 PM",
    )
    # ARR is three amber glyphs on the inbound row.
    amber = [
        (x, y)
        for y in range(matrix.height)
        for x in range(matrix.width)
        if matrix.get_pixel(x, y) == (255, 176, 0)
    ]
    assert amber


def test_captions_fit_the_line_and_mode():
    assert arrival_caption("GREEN-D", "Inbound") == "INBOUND TRAIN ARRIVING"
    assert arrival_caption("GREEN-D", "Outbound") == "OUTBOUND TRAIN ARRIVING"
    assert arrival_caption("RED", "Inbound") == "INBOUND TRAIN ARRIVING"
    assert arrival_caption("BUS-47", "Outbound", bus=True) == "OUTBOUND BUS ARRIVING"


def test_first_sighting_does_not_count_as_a_transition(tmp_path: Path):
    animator = ArrivalAnimator(enabled=True, settings_path=tmp_path / "anim.json")
    animator.observe("fenway", [_dep("Inbound", 0)], "GREEN-D", False, GREEN)
    assert animator.playing is False


def test_inbound_plays_before_outbound_on_the_same_refresh(tmp_path: Path):
    animator = ArrivalAnimator(enabled=True, settings_path=tmp_path / "anim.json", duration=5)
    animator.observe("fenway", [_dep("Inbound", 3), _dep("Outbound", 4)], "GREEN-D", False, GREEN)
    animator.observe(
        "fenway",
        [_dep("Inbound", 0, "Union Square"), _dep("Outbound", 0, "Riverside")],
        "GREEN-D",
        False,
        GREEN,
    )
    assert animator.playing is True
    assert animator.current is not None
    assert animator.current.direction == "Inbound"
    assert animator.current.caption == "INBOUND TRAIN ARRIVING"
    animator.current = None
    animator._start_next()
    assert animator.current is not None
    assert animator.current.direction == "Outbound"


def test_disabled_animations_skip_automatic_plays(tmp_path: Path):
    path = tmp_path / "anim.json"
    animator = ArrivalAnimator(enabled=True, settings_path=path)
    animator.observe("fenway", [_dep("Inbound", 2)], "GREEN-D", False, GREEN)
    animator.set_enabled(False)
    animator.observe("fenway", [_dep("Inbound", 0)], "GREEN-D", False, GREEN)
    assert animator.playing is False
    assert load_animations_enabled(path) is False


def test_preview_runs_even_when_animations_are_off(tmp_path: Path):
    animator = ArrivalAnimator(enabled=False, settings_path=tmp_path / "anim.json")
    assert animator.request_preview(bus=False, color=GREEN) is True
    assert animator.playing is True
    assert animator.current is not None
    assert animator.current.preview is True
    assert animator.request_preview(bus=False, color=GREEN) is False


def test_saved_choice_survives_reload(tmp_path: Path):
    path = tmp_path / "anim.json"
    save_animations_enabled(False, path)
    assert load_animations_enabled(path) is False
    save_animations_enabled(True, path)
    assert ArrivalAnimator(settings_path=path).enabled is True


def test_preview_clears_the_header_and_moves_left_to_right():
    cue_progress_early = 0.1
    cue_progress_late = 0.8
    from src.arrival_animation import ArrivalCue

    cue = ArrivalCue("Inbound", "", False, GREEN, preview=True)
    early = PixelMatrix(128, 64)
    late = PixelMatrix(128, 64)
    render_arrival_frame(early, cue, cue_progress_early, "Fenway (D)", "1:05 PM", GREEN)
    render_arrival_frame(late, cue, cue_progress_late, "Fenway (D)", "1:05 PM", GREEN)
    header_early = any(early.get_pixel(x, y) for y in range(7) for x in range(128))
    assert header_early is False

    def leftmost(matrix: PixelMatrix) -> int:
        for x in range(matrix.width):
            if any(matrix.get_pixel(x, y) for y in range(matrix.height)):
                return x
        return matrix.width

    assert leftmost(late) > leftmost(early)

    from src.arrival_animation import pass_progress

    assert pass_progress(0.0) == 0.0
    assert pass_progress(0.25) == 0.5
    assert pass_progress(0.5) == 0.0
    assert pass_progress(0.75) == 0.5
    assert pass_progress(1.0) == 1.0


def test_auto_play_keeps_the_header():
    from src.arrival_animation import ArrivalCue

    cue = ArrivalCue("Inbound", "INBOUND TRAIN ARRIVING", False, GREEN, preview=False)
    matrix = PixelMatrix(128, 64)
    render_arrival_frame(matrix, cue, 0.4, "Fenway (D)", "1:05 PM", GREEN)
    header = [
        matrix.get_pixel(x, y)
        for y in range(7)
        for x in range(128)
        if matrix.get_pixel(x, y) is not None
    ]
    assert GREEN in header
    assert WHITE in header


def test_play_ends_when_the_train_leaves_the_board(tmp_path: Path):
    from src.arrival_animation import ArrivalCue, play_duration

    animator = ArrivalAnimator(enabled=True, settings_path=tmp_path / "anim.json")
    cue = ArrivalCue("Inbound", "INBOUND TRAIN ARRIVING", False, GREEN)
    animator.current = cue
    animator._arm_duration()
    animator._started = 10.0
    duration = play_duration(cue)
    one_pass = duration / 2
    assert one_pass < 5.0
    # Still playing after the first crossing, done after the second.
    assert animator.tick(10.0 + one_pass + 0.01) is True
    assert animator.tick(10.0 + duration - 0.01) is True
    assert animator.tick(10.0 + duration) is False


def test_phone_departures_mark_arrivals():
    rows = phone_departures([_dep("Outbound", 6, "Riverside"), _dep("Inbound", 0, "Union Square")])
    assert rows[0]["direction"] == "Inbound"
    assert rows[0]["eta"] == "ARR"
    assert rows[1]["eta"] == "6 min"
