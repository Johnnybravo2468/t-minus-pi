# Summary

T-Minus-Pi is designed as a glanceable departure dashboard for the T, displayed on scoreboard-style LED panels. The code is deployed on a Raspberry Pi, which drives two 64x64 RGB LED boards daisy-chained together. Any device connected to the local WiFi network can change the displayed station, line, and transport mode (Train/Bus) using the following URL: t-minus-pi.local:8080

## Hardware setup and program auto

Two chained 64x64 RGB panels sit on an Adafruit Triple Bonnet on a Raspberry Pi 4. On boot, a `t-minus-pi-led` service starts the board as root, loads every subway line, and opens the live data for the Fenway stop on the D branch of the Green Line. It asks the MBTA API for predictions and draws them about every 15 seconds. The phone page starts with the board.

The pipeline is MBTA API, then `MBTAClient`, then `transit_service`, then `StationManager` for which stop is selected, then `render_station_board`, then `RaspberryPiLEDDisplay`. Phone taps enter through the same button events as the keyboard (`src/phone_control.py`, `src/app_controller.py`).

### What the board shows

The station name is drawn in that line's color. Every Green stop includes the branch being cycled, so Fenway reads `Fenway (D)` and the D copy of a trunk stop reads `Park Street (D)` (Trunk stops define stations which service multiple branches of the green line). The clock in the top right is white, in 12-hour time. Below that are inbound and outbound departure estimates. A prediction at 0 minutes reads `ARR`. When a watched departure first reaches `ARR`, and arrival animations are on, the board keeps the station name and clock, hides the departure rows, shows a caption such as `INBOUND TRAIN ARRIVING`, and sends a train or bus across twice, ending when the last pixel of the second pass leaves the screen. The departure board comes back as soon as that last pixel is gone. Inbound travel is left to right. Outbound travel is right to left. If both directions arrive together, inbound plays first.

Green B, C, D, and E each cycle as their own line, the same way Red, Orange, and Blue do. "Next" and "previous" button callbacks in the UI stay on the current line. A trunk Green stop is stored once per branch. Each copy lists every branch that serves it, so the board merges those trains.

If a refresh fails, a short fault code appears under the station name and the last good departures stay up.

| Code | Meaning |
|---|---|
| `NO LINK` | The Pi has no default route. |
| `NO DNS` | A route exists, but `api-v3.mbta.com` does not resolve. |
| `API DOWN` | The request times out, the connection fails, or the API returns a server error. |
| `RATE LIMIT` | MBTA returns HTTP 429. |
| `API KEY` | MBTA returns HTTP 401 or 403. |
| `API ERROR` | Any other fetch failure. |

A real empty schedule says `NO SERVICE` and leaves that row blank.

Bus is a separate mode. The stops live in `BUS_STOPS` in `src/line_stations.py`. Add a line there to include another stop: route id, stop id, and the name to show.

| Route | Stop | On the board |
|---|---|---|
| 47 | Park Dr @ Fenway Station (`1807`) | Park Dr at Fenway (47) |
| 47 | Brookline Ave @ The Fenway (`1806`) | Brookline Ave at Fenway (47) |
| 9 | Boylston St @ Dartmouth St, Copley (`175`) | Copley (9) |

Bus names are white, with the route number at the end. Next and previous move along that route. Next route moves to the next bus route. Pressing Subway returns to the subway stop that was on screen.

### Local URL for handheld control of the displayed station

While the service is running, connect to the same WiFi network as the Pi and open:

```text
http://t-minus-pi.local:8080
```

The page shows the stop that is on the board, the line in plain words (`Green D`, `Route 47`), a fault code when a refresh fails, and the inbound and outbound ETAs. Subway and Bus switch modes. The other buttons are "previous [station]", "next [station]", and "next line". In bus mode those read "Previous stop", "Next stop", and "Next route". Preview arrival plays the LED animation even when automatic arrivals are off. Animations on/off sits beside that button, starts on, and keeps the last choice after a restart.

`t-minus-pi.local` is announced only while the program is running. If the phone cannot open that name, the numeric address printed at startup still works. On the Pi:

```bash
journalctl -u t-minus-pi-led -n 40 --no-pager
```

Look for `Phone controls:` or `Current address:`. If a Station Control password is set, the phone asks for it once (see "Station Control password" below).

### Station Control password

Station Control (the page above) can change what the physical board shows, so it can be locked with a password. Set `STATION_CONTROL_PASSWORD` in the Pi's `.env` file (never committed; `.env` is in `.gitignore`):

1. Log in to the Pi and go to the repo:

   ```bash
   ssh johnnybravo2468@t-minus-pi.local
   cd /home/johnnybravo2468/t-minus-pi
   ```

2. Make a password. This prints one line, such as `kT3mQ9vXr2LwZb7NhYdE`. Copy it now (and save it in a password manager), because you need it to sign in:

   ```bash
   openssl rand -base64 18 | tr -d '+/='
   ```

3. Open `.env` in the editor. The file may already contain `MBTA_API_KEY=...`; leave that line alone. If the file does not exist, the editor creates it:

   ```bash
   nano .env
   ```

   Use the arrow keys to move below the last line and type the new line, with no spaces around `=` and no quotes:

   ```text
   STATION_CONTROL_PASSWORD=kT3mQ9vXr2LwZb7NhYdE
   ```

   Save and exit: press `Ctrl+O`, then `Enter`, then `Ctrl+X`. If the file already has a `STATION_CONTROL_PASSWORD=` line, change that line instead of adding a second one.

4. Make the file readable only by you, and check the line is there without printing the password:

   ```bash
   chmod 600 .env
   grep '^STATION_CONTROL_PASSWORD=' .env | sed 's/=.*/=(set)/'
   ```

   It should print `STATION_CONTROL_PASSWORD=(set)`.

5. Restart the board so it reads the new password:

   ```bash
   sudo systemctl restart t-minus-pi-led
   ```

`.env.example` shows the line. Use letters and digits only, or the `.env` file and systemd may read it differently.

With a password set:

- Every route needs it, on the home network too: the page, `GET /api/state`, `POST /api/action`, and anything else. Visitors who are not signed in are sent to a small login page (or get `401` from `/api/...`).
- A correct password sets a session cookie, so each tap does not ask again. The cookie is `HttpOnly` and `SameSite=Lax`, lasts 30 days, and is marked `Secure` when the visitor came in over HTTPS (through the tunnel). Restarting `t-minus-pi-led` signs everyone out.
- Five wrong passwords from one visitor lock that visitor out for five minutes, and each wrong password is answered after a one-second delay. The service log shows `Station Control: wrong password from <address>`.
- The password is compared in constant time and never written to the log.

With no password set, the page works on the home network as before, but it refuses any request that comes through a tunnel or proxy (`403`), so a Cloudflare Tunnel cannot expose an unprotected board by accident. The service log says so at startup. Check which case you are in:

```bash
journalctl -u t-minus-pi-led -n 40 --no-pager | grep "Station Control"
```

### Remote access with a Cloudflare Tunnel

This reaches Station Control from outside the home without a VPN and without opening a router port. `cloudflared` on the Pi makes an outbound connection to Cloudflare, and Cloudflare forwards `https://<your-hostname>` to `http://localhost:8080` on the Pi.

Two things to know first:

- The LED program runs as root and this page controls the physical board. Set `STATION_CONTROL_PASSWORD` (above) and keep it strong before starting the tunnel. A password of 12 or more characters is expected; the log warns about shorter ones.
- The tunnel is a separate service (`cloudflared`). Restarting or stopping `t-minus-pi-led` does not touch it, and the tunnel serves nothing while the board program is stopped.

Prerequisites: a free Cloudflare account and a domain (or subdomain) whose DNS is on Cloudflare.

1. Install `cloudflared` on the Pi (64-bit Raspberry Pi OS uses Cloudflare's apt repository):

   ```bash
   ssh johnnybravo2468@t-minus-pi.local
   sudo mkdir -p --mode=0755 /usr/share/keyrings
   curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg | sudo tee /usr/share/keyrings/cloudflare-main.gpg >/dev/null
   echo 'deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared any main' | sudo tee /etc/apt/sources.list.d/cloudflared.list
   sudo apt-get update && sudo apt-get install -y cloudflared
   cloudflared --version
   ```

2. In the Cloudflare dashboard, open Zero Trust, then Networks, then Tunnels, then Create a tunnel, and choose Cloudflared. Name it `t-minus-pi`. The page shows an install command containing a token.
3. Install the tunnel as a service on the Pi with that command. It runs at boot and restarts itself:

   ```bash
   sudo cloudflared service install <TOKEN FROM THE DASHBOARD>
   systemctl status cloudflared --no-pager
   ```

4. Back in the dashboard, add a public hostname for the tunnel, for example `board.example.com`. Set the service type to `HTTP` and the URL to `localhost:8080`. Save.
5. From a phone off the home Wi-Fi, open `https://board.example.com`. It shows the login page. Sign in with the password.

Check from the Pi that the gate is on, and that the tunnel is healthy:

```bash
curl -i http://localhost:8080/api/state       # expect 401 when a password is set
journalctl -u cloudflared -n 30 --no-pager
```

To try it first without a domain or dashboard, run `cloudflared tunnel --url http://localhost:8080` in an SSH session. It prints a temporary `https://....trycloudflare.com` address that stops when you press `Ctrl+C`. The password still applies.

If you change the password, edit `.env` and run `sudo systemctl restart t-minus-pi-led`. To turn remote access off, stop the tunnel with `sudo systemctl disable --now cloudflared`, or delete the tunnel in the dashboard. Cloudflare Access (an email login in front of the hostname) can be added later in the dashboard as a second layer. The code does not need to change for it.

### SSH, stop, update, and troubleshooting

`t-minus-pi.local` is announced only while the board program is running. When the panels are dark, SSH to the Pi's own hostname or the address from the router:

```bash
ssh johnnybravo2468@raspberrypi.local
```

*For John H's config only*: The account is `johnnybravo2468`. The repo is `/home/johnnybravo2468/t-minus-pi`. If the hostname does not resolve, use the Pi's `192.168.0.x` address.

The display is the `t-minus-pi-led` service. Stopping it turns the panels off and takes the phone page down:

```bash
sudo systemctl stop t-minus-pi-led
pgrep -af src.led_display_app
```

The second command should print nothing. A leftover copy is stopped with `sudo pkill -f src.led_display_app`.

Start the board again:

```bash
sudo systemctl start t-minus-pi-led
systemctl status t-minus-pi-led
```

To run it in the SSH session with the keyboard, leave the service stopped and use:

```bash
cd /home/johnnybravo2468/t-minus-pi
sudo .venv/bin/python -m src.led_display_app --gpio-mapping regular --interactive --all-lines
```

Only one copy can drive the panels. After a keyboard session, press `Ctrl+C`, then `sudo systemctl start t-minus-pi-led` if boot startup should resume.

`git checkout` does not refresh a branch that is already on the Pi. After new code is on `main`:

```bash
cd /home/johnnybravo2468/t-minus-pi
sudo systemctl stop t-minus-pi-led
git fetch origin
git checkout main
git pull --ff-only origin main
sudo systemctl start t-minus-pi-led
```

Install the boot service the first time, or reinstall it after the unit file changes:

```bash
cd /home/johnnybravo2468/t-minus-pi
sudo cp systemd/t-minus-pi-led.service.example /etc/systemd/system/t-minus-pi-led.service
sudo systemctl daemon-reload
sudo systemctl enable --now t-minus-pi-led
```

Turn boot startup off with `sudo systemctl disable --now t-minus-pi-led`.

If a power cycle leaves the panels dark and the phone page does not open, the service is stopped or it exited. SSH in with `raspberrypi.local` (the phone name is down with the board) and check:

```bash
systemctl status t-minus-pi-led --no-pager
journalctl -u t-minus-pi-led -n 60 --no-pager
```

`Unit t-minus-pi-led.service could not be found` means the unit was never installed. `status=203/EXEC` means the installed unit still points at `/home/pi` or a Python path that is not there. Copy the unit again and enable it:

```bash
cd /home/johnnybravo2468/t-minus-pi
git fetch origin
git checkout main
git pull --ff-only origin main
sudo cp systemd/t-minus-pi-led.service.example /etc/systemd/system/t-minus-pi-led.service
sudo systemctl daemon-reload
sudo systemctl enable --now t-minus-pi-led
systemctl status t-minus-pi-led --no-pager
```

The panel refresh is noisy and can knock the Pi's onboard Wi-Fi off the air. The service waits for a connection before lighting the panels, refreshes them slower, and keeps that work off the cores that handle the network. If the link still drops, plug the Pi into the router with Ethernet, then:

```bash
ssh johnnybravo2468@raspberrypi.local
sudo systemctl stop t-minus-pi-led
```

Wait until `ping -c 3 192.168.0.1` works, then `sudo systemctl start t-minus-pi-led`. The phone and the Pi have to be on the same network.

### Notes for a later coding session

```text
Project: Johnnybravo2468/t-minus-pi, branch main.
Pi: user johnnybravo2468, repo /home/johnnybravo2468/t-minus-pi.
Hardware: Raspberry Pi 4, two chained 64x64 panels, Adafruit Triple Bonnet.
Always pass --gpio-mapping regular. Do not use user "pi" or /home/pi.

The board is systemd unit t-minus-pi-led
(systemd/t-minus-pi-led.service.example). It starts on boot as root, loads
every subway line (--all-lines), opens on Green-D Fenway, and serves
http://t-minus-pi.local:8080. The service does not use --interactive.
Stop it with: sudo systemctl stop t-minus-pi-led
Start it with: sudo systemctl start t-minus-pi-led
Never run a second copy while the service is active.

On the Pi, git checkout does not update an existing branch. Use git fetch
and git pull --ff-only. Python is .venv/bin/python. An API key, if any, is in .env.

Green B/C/D/E cycle as separate lines. Trunk stops are duplicated per branch
and merge departures. Header is the colored station name. Green stops include
the branch letter. The clock is white 12-hour time. Fault codes keep the last
good board. Bus stops are BUS_STOPS in src/line_stations.py: 47 at Park Dr @
Fenway Station (1807) and Brookline Ave @ The Fenway (1806), and 9 at Copley,
Boylston St @ Dartmouth St (175). Bus names are white with the route number.

The panel refresh can knock onboard Wi-Fi offline. The service waits for a
route, caps the refresh, and pins the panels to CPUs 2 and 3. Ethernet from
the Pi to the router is the fallback when Wi-Fi still drops. Stop the service
before expecting Wi-Fi to return.
``
```

## License

This project is licensed under the MIT License. See the [LICENSE](LICENSE) file for details.
