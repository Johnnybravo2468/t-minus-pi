# T-Minus-Pi

Instructions for coding agents. Human setup and operating steps are in `README.md`.

## What this is

A Raspberry Pi drives two daisy-chained 64x64 RGB LED panels as an MBTA departure board. A phone on the same network changes the station at `http://t-minus-pi.local:8080`.

The live program is `src/led_display_app.py`. The older HDMI dashboard in `src/app.py` and the `phase*_console.py` scripts are not what runs on the panels.

## Hardware and the Pi

- Raspberry Pi 4, user `johnnybravo2468`, repo `/home/johnnybravo2468/t-minus-pi`.
- Two chained 64x64 panels on an Adafruit Triple Bonnet.
- Always pass `--gpio-mapping regular`. Do not use user `pi` or `/home/pi`.
- Python on the Pi is `.venv/bin/python`. An API key, if any, is in `.env`.
- Facing the front of a panel, the data cable plugs into the right-hand HUB75 socket. The left socket is the output to the next panel.

## Boot service

The board is the systemd unit `t-minus-pi-led`, installed from `systemd/t-minus-pi-led.service.example`.

- It starts on boot as root, loads every subway line (`--all-lines`), and opens on Green-D Fenway.
- It does not pass `--interactive`. The phone buttons are the control.
- Stop it with `sudo systemctl stop t-minus-pi-led`. Start it with `sudo systemctl start t-minus-pi-led`.
- Only one copy can drive the panels. Do not start a second copy while the service is active.
- After the unit file changes, copy it to `/etc/systemd/system/t-minus-pi-led.service`, then `sudo systemctl daemon-reload` and `sudo systemctl enable --now t-minus-pi-led`.
- On the Pi, `git checkout` does not refresh a branch that is already there. Update with `git fetch origin` and `git pull --ff-only origin main`.

`t-minus-pi.local` is announced only while the program is running. When the panels are dark, SSH with `ssh johnnybravo2468@raspberrypi.local`.

## Station Control password and tunnel

`STATION_CONTROL_PASSWORD` in `.env` locks every Station Control route (`src/station_auth.py`, wired in `src/phone_control.py`): login form, signed `HttpOnly` session cookie (`Secure` behind HTTPS), and a small lockout. With no password, the page works on the LAN as before and refuses requests carrying tunnel or proxy headers. Remote access is a Cloudflare Tunnel (`cloudflared` service on the Pi) to `http://localhost:8080`; steps are in `README.md`. Never log or commit the password. Keep new routes behind the gate in `Handler._allowed`.

## Network

The panel refresh can knock the Pi's onboard Wi-Fi off the air. The service waits for a network route before lighting the panels, caps the refresh at 100 Hz, pins that work to CPUs 2 and 3, and turns Wi-Fi power save off. Ethernet from the Pi to the router is the fallback when Wi-Fi still drops. Stop the service before expecting Wi-Fi to return.

## How the code fits together

Refresh, about every 15 seconds:

`StationManager` current stop → `transit_service.fetch_station_departures` → `MBTAClient` → `render_station_board` → `RaspberryPiLEDDisplay`.

A phone or keyboard button only changes the selected stop. Keys `n`, `p`, `t`, and `b` go through `AppController` into `StationManager`. The button path does not fetch or draw.

Read in this order when changing behavior:

1. `systemd/t-minus-pi-led.service.example` — `ExecStart`
2. `src/led_display_app.py` — `_run_loop`, then `_render_current`
3. `src/station_manager.py` — selected stop, line, and bus mode
4. `src/app_controller.py` — the `_actions` map
5. `src/phone_control.py` — the phone page
6. `src/arrival_animation.py` — ARR plays, preview, and the on/off file
7. `src/line_stations.py` — Green branches and `BUS_STOPS`
8. `src/transit_service.py` — `fetch_station_departures`
9. `src/led_matrix.py` — `render_station_board`
10. `src/diagnostics.py` — fault codes
11. `src/rpi_led_display.py` — pixels to the panels

Leave `src/mbta_client.py` until an API field looks wrong.

## Board behavior to preserve

- Startup station is Green-D Fenway.
- Green B, C, D, and E cycle as separate lines. Trunk stops are stored once per branch and merge departures. Every Green stop shows the branch letter, including trunk stops.
- The header is the station name in the line color. The clock in the top right is white 12-hour time.
- A 0-minute ETA reads `ARR`. When animations are on, the first transition to `ARR` plays a vehicle across the board twice, ending when the last pixel of the second pass leaves: inbound left to right, outbound right to left. The departure board comes back as soon as that last pixel is gone. The header stays, with a caption such as `INBOUND TRAIN ARRIVING`. Station Control can preview the animation even when automatic plays are off, and can turn automatic plays on or off. That choice is saved in `.t-minus-pi-animations.json`.
- A failed refresh keeps the last good departures and shows a fault code: `NO LINK`, `NO DNS`, `API DOWN`, `RATE LIMIT`, `API KEY`, or `API ERROR`. A real empty schedule says `NO SERVICE`.
- Bus is a separate mode. Stops are `BUS_STOPS` in `src/line_stations.py`: route id, stop id, and the name to show. Current stops are the 47 at Park Dr at Fenway (`1807`) and Brookline Ave at Fenway (`1806`), and the 9 at Copley (`175`). Bus names are white with the route number in parentheses.

## Checks

Run `python3 -m pytest tests` after a code change. Hardware drawing can be tested off the Pi with `--emulator`.
