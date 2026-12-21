"""Tests for the LED display app's board build and interactive key mapping."""

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import monotonic
from zoneinfo import ZoneInfo

import src.led_display_app as app
from src.app_controller import AppController
from src.config import RouteConfig, load_config
from src.input_controller import (
    BUS_MODE,
    BUTTON_3,
    NEXT_STATION,
    PREVIOUS_STATION,
    SimulatedInputController,
    TOGGLE,
)
from src.station_manager import StationManager
from src.led_display_app import KEY_TO_EVENT, _make_display, _parse_args, build_board
from src.led_matrix import GREEN, WHITE, PixelMatrix, render_station_board
from src.rpi_led_display import RaspberryPiLEDDisplay
from src.transit_model import Departure
from src.transit_service import StationFetch
from tests.test_rpi_led_display import FakeOptions, FakeMatrix


def _departures():
    now = datetime.now(timezone.utc)
    return [
        Departure("Fenway", "Green Line", "Green Line (D)", "Inbound",
                  "Union Square", now + timedelta(minutes=3), branch="D"),
        Departure("Fenway", "Green Line", "Green Line (D)", "Outbound",
                  "Riverside", now + timedelta(minutes=7), branch="D"),
    ]


def test_header_names_mark_branch_only_green_stops():
    fenway = RouteConfig(
        id="Green-D:place-fenwy",
        type="subway",
        route_id="Green-D",
        stop_id="place-fenwy",
        name="Fenway - Green Line D",
    )
    park = RouteConfig(
        id="Green-D:place-pktrm",
        type="subway",
        route_id="Green-B,Green-C,Green-D,Green-E",
        stop_id="place-pktrm",
        name="Park Street - Green Line D",
    )
    red = RouteConfig(
        id="Red:place-dwnxg",
        type="subway",
        route_id="Red",
        stop_id="place-dwnxg",
        name="Downtown Crossing - Red Line",
    )
    assert app.station_header_name(fenway) == "Fenway (D)"
    assert app.station_header_name(park) == "Park Street (D)"
    park_b = park.model_copy(update={"id": "Green-B:place-pktrm"})
    assert app.station_header_name(park_b) == "Park Street (B)"
    assert app.station_header_name(red) == "Downtown Crossing"
    park_dr = RouteConfig(
        id="47:1807", type="bus", route_id="47", stop_id="1807", name="Park Dr at Fenway",
    )
    brookline = RouteConfig(
        id="47:1806", type="bus", route_id="47", stop_id="1806", name="Brookline Ave at Fenway",
    )
    copley = RouteConfig(
        id="9:175", type="bus", route_id="9", stop_id="175", name="Copley",
    )
    assert app.station_header_name(park_dr) == "Park Dr at Fenway (47)"
    assert app.station_header_name(brookline) == "Brookline Ave at Fenway (47)"
    assert app.station_header_name(copley) == "Copley (9)"


def test_format_clock_uses_the_given_zone():
    eastern = datetime(2026, 11, 7, 13, 5, tzinfo=ZoneInfo("America/New_York"))
    assert app.format_clock(eastern) == "1:05 PM"


def test_clock_is_white_and_replaces_the_line_label():
    now = datetime.now(timezone.utc)
    departures = [
        Departure(
            "Fenway", "Green Line", "Green Line (D)", "Inbound",
            "Union Square", now + timedelta(minutes=3), branch="D",
        ),
    ]
    matrix = PixelMatrix(128, 64)
    render_station_board(
        matrix, "Fenway (D)", "", departures, line_color=GREEN, clock="1:05 PM",
    )
    header = [
        matrix.get_pixel(x, y)
        for y in range(7)
        for x in range(matrix.width)
        if matrix.get_pixel(x, y) is not None
    ]
    assert GREEN in header
    assert WHITE in header


def test_bus_stop_name_stays_white():
    display = RaspberryPiLEDDisplay(backend=(FakeMatrix, FakeOptions))
    now = datetime.now(timezone.utc)
    # A rail-colored departure must not recolor a bus stop name.
    departures = [
        Departure(
            "Copley", "Green Line", "Green Line (D)", "Outbound",
            "Riverside", now + timedelta(minutes=4), branch="D",
        ),
    ]
    board = build_board(display, "Copley (9)", departures, line_hint="BUS-9")
    header = {
        board.get_pixel(x, y)
        for y in range(7)
        for x in range(board.width)
        if board.get_pixel(x, y) is not None
    }
    assert header == {WHITE}


def test_route_number_survives_a_narrow_header():
    from src.led_matrix import _abbreviate

    assert _abbreviate("Park Dr at Fenway (47)", 13) == "PARK DR (47)"
    assert _abbreviate("Brookline Ave at Fenway (47)", 13) == "BROOKLIN (47)"
    assert _abbreviate("Copley (9)", 13) == "COPLEY (9)"
    assert _abbreviate("Fenway (D)", 13) == "FENWAY (D)"


def test_boot_still_starts_when_the_station_list_cannot_load(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    class Down:
        async def fetch_route_ids(self, types):
            raise OSError("network is down")

        async def fetch_route_stops(self, route_id):
            return []

    args = __import__("argparse").Namespace(all_lines=True, include_commuter=False)
    manager = asyncio.run(app._build_manager(args, load_config(), Down(), attempts=1, pause=0))
    assert manager.catalog_complete is False
    assert manager.current_station().stop_id == "place-fenwy"

    class Up:
        async def fetch_route_ids(self, types):
            return [("Green-D", "Green Line D"), ("Red", "Red Line")]

        async def fetch_route_stops(self, route_id):
            if route_id == "Green-D":
                return [
                    {"id": "place-fenwy", "name": "Fenway"},
                    {"id": "place-kencl", "name": "Kenmore"},
                ]
            if route_id == "Red":
                return [{"id": "place-alfcl", "name": "Alewife"}]
            return []

    asyncio.run(app._ensure_full_catalog(args, Up(), manager))
    assert manager.catalog_complete is True
    assert manager.current_station().stop_id == "place-fenwy"
    assert manager.current_line() == "GREEN-D"
    assert manager.station_count > 3


def test_led_service_matches_this_pi():
    text = (
        Path(__file__).resolve().parents[1] / "systemd" / "t-minus-pi-led.service.example"
    ).read_text(encoding="utf-8")
    assert "User=root" in text
    assert "WorkingDirectory=/home/johnnybravo2468/t-minus-pi" in text
    start = next(line for line in text.splitlines() if line.startswith("ExecStart="))
    assert start == (
        "ExecStart=/home/johnnybravo2468/t-minus-pi/.venv/bin/python "
        "-m src.led_display_app --gpio-mapping regular --all-lines"
    )
    assert "--interactive" not in start
    assert "CPUAffinity=2 3" in text
    assert "iw dev wlan0 set power_save off" in text


def test_panels_wait_until_the_link_is_up(monkeypatch):
    answers = iter([False, True])

    monkeypatch.setattr(app, "has_default_route", lambda: next(answers))
    assert asyncio.run(app._wait_for_link(timeout=5, pause=0)) is True


def test_panels_light_when_the_link_stays_down(monkeypatch):
    monkeypatch.setattr(app, "has_default_route", lambda: False)
    assert asyncio.run(app._wait_for_link(timeout=0, pause=0)) is False


def test_key_map_covers_all_buttons():
    assert KEY_TO_EVENT == {
        "n": NEXT_STATION,
        "p": PREVIOUS_STATION,
        "t": TOGGLE,
        "b": BUS_MODE,
        "3": BUTTON_3,
    }


def test_parse_args_defaults_and_triple_bonnet(monkeypatch):
    monkeypatch.setattr("sys.argv", ["prog"])
    args = _parse_args()
    assert args.gpio_mapping == "adafruit-hat"
    assert args.rows == 64 and args.cols == 64
    assert args.chain == 2 and args.parallel == 1

    monkeypatch.setattr("sys.argv", ["prog", "--gpio-mapping", "regular", "--parallel", "2"])
    args = _parse_args()
    assert args.gpio_mapping == "regular"
    assert args.parallel == 2


def test_make_display_forwards_mapping(monkeypatch):
    monkeypatch.setattr("sys.argv", ["prog", "--gpio-mapping", "regular"])
    args = _parse_args()
    # Build with the fake backend so no hardware is needed.
    monkeypatch.setattr(
        "src.led_display_app.RaspberryPiLEDDisplay",
        lambda **kw: RaspberryPiLEDDisplay(backend=(FakeMatrix, FakeOptions), **kw),
    )
    _make_display(args)
    assert FakeMatrix.last_instance.options.hardware_mapping == "regular"
    # App keeps privileges by default so it can read the venv under /home.
    assert FakeMatrix.last_instance.options.drop_privileges is False


def test_drop_privileges_flag_opts_in(monkeypatch):
    monkeypatch.setattr("sys.argv", ["prog", "--drop-privileges"])
    args = _parse_args()
    monkeypatch.setattr(
        "src.led_display_app.RaspberryPiLEDDisplay",
        lambda **kw: RaspberryPiLEDDisplay(backend=(FakeMatrix, FakeOptions), **kw),
    )
    _make_display(args)
    assert FakeMatrix.last_instance.options.drop_privileges is True


def _fenway_manager():
    from src.station_manager import StationManager

    return StationManager([
        RouteConfig(
            id="Green-D:place-fenwy",
            type="subway",
            route_id="Green-D",
            stop_id="place-fenwy",
            name="Fenway",
        )
    ])


def _canvas_has_color(canvas, color):
    return color in canvas.pixels.values()


def test_preview_frame_does_not_draw_the_departure_board():
    from src.arrival_animation import ArrivalCue
    from src.led_matrix import CYAN

    display = RaspberryPiLEDDisplay(backend=(FakeMatrix, FakeOptions))
    app._LAST_HEADER = "Fenway (D)"
    app._LAST_LINE_HINT = "GREEN-D"
    app._LAST_DEPARTURES = _departures()
    app._ANIMATOR.current = ArrivalCue("Inbound", "", False, GREEN, preview=True)
    app._ANIMATOR._arm_duration()
    app._ANIMATOR._started = monotonic()
    app._ANIMATOR.duration = 5.0

    try:
        app._draw_board(display, _fenway_manager())
        shown = FakeMatrix.last_instance.canvases[0]
        assert app._ANIMATOR.playing is True
        assert _canvas_has_color(shown, CYAN) is False
    finally:
        app._ANIMATOR.cancel()


def test_board_returns_as_soon_as_the_animation_ends():
    from src.arrival_animation import ArrivalCue
    from src.led_matrix import CYAN

    display = RaspberryPiLEDDisplay(backend=(FakeMatrix, FakeOptions))
    app._LAST_HEADER = "Fenway (D)"
    app._LAST_LINE_HINT = "GREEN-D"
    app._LAST_DEPARTURES = _departures()
    app._ANIMATOR.current = ArrivalCue("Inbound", "", False, GREEN, preview=True)
    app._ANIMATOR._arm_duration()
    app._ANIMATOR._started = 0.0
    app._ANIMATOR.duration = 0.0

    try:
        app._draw_board(display, _fenway_manager())
        assert app._ANIMATOR.playing is False
        # Preview frames have no section labels. The restored board draws INBOUND.
        board = FakeMatrix.last_instance.canvases[1]
        assert FakeMatrix.last_instance.swap_count == 2
        assert _canvas_has_color(board, CYAN)
    finally:
        app._ANIMATOR.cancel()


def test_build_board_matches_display_size_and_draws():
    display = RaspberryPiLEDDisplay(backend=(FakeMatrix, FakeOptions))
    board = build_board(display, "Fenway", _departures())
    assert board.width == display.width  # 128
    assert board.height == display.height  # 64
    # Something was drawn (header pixels lit).
    assert any(board.get_pixel(x, y) for x in range(board.width) for y in range(7))


def test_departure_cache_prevents_repeated_fetches(monkeypatch):
    app._DEPARTURE_CACHE.clear()
    calls = {"n": 0}

    async def fake_fetch(client, station, station_name, max_per_direction=3):
        calls["n"] += 1
        return _departures()

    monkeypatch.setattr(app, "fetch_station_departures", fake_fetch)
    station = RouteConfig(id="s1", type="subway", route_id="Red",
                          stop_id="place-dwnxg", name="Downtown Crossing")

    async def run():
        a = await app._get_departures(None, station, "Downtown Crossing")
        b = await app._get_departures(None, station, "Downtown Crossing")
        return a, b

    a, b = asyncio.run(run())
    assert calls["n"] == 1          # second call served from cache
    assert a is b


def test_cache_keeps_last_good_on_empty_fetch(monkeypatch):
    app._DEPARTURE_CACHE.clear()
    station = RouteConfig(id="s2", type="subway", route_id="Red",
                          stop_id="place-dwnxg", name="Downtown Crossing")
    good = _departures()
    seq = [good, []]  # first succeeds, then a rate-limited empty result

    async def fake_fetch(client, station, station_name, max_per_direction=3):
        return seq.pop(0)

    monkeypatch.setattr(app, "fetch_station_departures", fake_fetch)
    # Force the cache to expire between the two fetches.
    monkeypatch.setattr(app, "CACHE_TTL_SECONDS", 0.0)

    async def run():
        first = await app._get_departures(None, station, "x")
        second = await app._get_departures(None, station, "x")
        return first, second

    first, second = asyncio.run(run())
    assert first == good
    assert second == good  # empty fetch fell back to last good board


def test_failed_refresh_names_the_fault_and_keeps_the_board(monkeypatch):
    app._DEPARTURE_CACHE.clear()
    app._LAST_STATUS = ""
    app._PRINTED_STATUS = None
    station = RouteConfig(id="s3", type="subway", route_id="Red",
                          stop_id="place-dwnxg", name="Downtown Crossing")
    good = _departures()
    calls = {"n": 0}

    async def fake_fetch(client, station, station_name, max_per_direction=3):
        calls["n"] += 1
        if calls["n"] == 1:
            return StationFetch(departures=good)
        return StationFetch(
            departures=[],
            error="[Errno -3] Temporary failure in name resolution",
        )

    monkeypatch.setattr(app, "fetch_station_departures", fake_fetch)
    monkeypatch.setattr(app, "has_default_route", lambda: True)
    monkeypatch.setattr(app, "CACHE_TTL_SECONDS", 0.0)

    async def run():
        first = await app._get_departures(None, station, "x")
        second = await app._get_departures(None, station, "x")
        return first, second

    first, second = asyncio.run(run())
    assert first == good
    assert second == good
    assert app._LAST_STATUS == "NO DNS"


def test_interactive_refresh_keeps_the_current_station():
    stations = [
        RouteConfig(id="a", type="subway", route_id="Red", stop_id="s1", name="Alpha"),
        RouteConfig(id="b", type="subway", route_id="Red", stop_id="s2", name="Beta"),
    ]
    manager = StationManager(stations)
    inputs = SimulatedInputController()
    AppController(manager).connect(inputs)
    script = [None, "n", None, "q"]

    async def read_line(interval):
        return script.pop(0)

    rendered = []

    async def render():
        rendered.append(manager.current_station().id)

    asyncio.run(app._interactive_loop(manager, inputs, 15, read_line, render))
    # Timeout refreshes Alpha. "n" moves to Beta. The next timeout stays on Beta.
    assert rendered == ["a", "b", "b"]
    assert manager.current_station().id == "b"
