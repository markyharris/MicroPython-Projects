# ESP32 Runway Light

**ESP32 Runway Light v2 by Mark Harris**

![alt text](https://github.com/markyharris/MicroPython-Projects/blob/main/ESP32%20Runway%20Light/Pics/Runway%20Light%206.jpg?raw=true)

An ESP32 inside the lens of a real runway light shows the flight category of
one airport's METAR as a color:

| Color | Meaning |
|---|---|
| Green | VFR |
| Blue | MVFR |
| Red | IFR |
| Magenta | LIFR |
| Grey | No current weather |

Lightning in the METAR flashes the light yellow, and high winds (15 kt by
default) blink it. At night it dims to a few percent so it does not light up
the room.

## Version 2

**Version 2** is a ground-up rewrite of the code (the v1 code lives in the
`deprecated` folder, kept for reference). What changed and why:

- **One high-power pixel instead of an LED strip.** The strip build
  pulled 6–14 W inside a sealed glass globe; the heat destroyed its wiring and
  embrittled the plastic. V2 drives a single 3 W WS2811 pixel module (12 V)
  bolted to the fixture's metal bracket, which becomes its heatsink. Brightness
  is capped in settings (60% default), and a chip-temperature derate backs
  that up. A strip still works — set the LED count in the admin page.
- **JSON METAR feed.** aviationweather.gov's JSON API replaces the old
  XML dataserver feed, so the XML libraries v1 needed are gone.
- **Admin page.** Every setting (airport, brightness, night dimming,
  wind threshold, pin, LED count, color order) is changed from a web page on
  the light itself — no more editing code variables and re-uploading.
- **Re-homing.** If the light cannot join a saved network, it starts a
  "RunwayLight-Setup" access point with a setup page, so it can move to a new
  network or owner with no keyboard, monitor or reflash. Holding the BOOT
  button for 3 seconds at power-up forces the portal too. The light can hold
  several saved networks and joins whichever one it can hear.
- **Self-update.** Press "Check for updates" on the admin page and the
  light restarts, does the GitHub work in a bare boot (see
  [How updates work](#how-updates-work)), restarts again, and shows the
  result on the admin page. Settings and Wi-Fi credentials are never
  touched by an update.
- **Project Finder.** The light answers /api/status, so the Project
  Finder tool lists it with its address and update state.
- **Failures degrade instead of rebooting.** A failed weather fetch
  keeps the last category; repeated failures stop trusting it. A watchdog
  still catches true hangs.

## Hardware

- Classic ESP32 devkit (the build the code is tested on)
- One WS2811 3 W high-power pixel module, 12 V (an LED strip also works —
  set the count on the admin page)
- 12 V 1 A supply (ALITOVE) with screw-terminal barrel jacks
- MP1584EN preset-5 V buck converter powering the ESP32's VIN pin from the
  same 12 V
- Silicone-insulated wire, soldered and heat-shrunk joints — no Dupont
  connectors inside the globe

Power: the 12 V supply feeds the pixel module directly, and the buck
converter powers the ESP32. See HOWTO.md for wiring and the bench checklist.

## Software

MicroPython (GENERIC ESP32 build; tested on v1.24.1). Files on the board:

| File | Job |
|---|---|
| `boot.py` | Starts the boot-mode updater when an update was requested |
| `main.py` | Main loop: weather, display, watchdog, housekeeping |
| `config.py` | Settings, stored in `runway_config.json` |
| `metar.py` | METAR fetch and parsing (aviationweather.gov JSON API) |
| `wifimgr.py` | Wi-Fi join, saved networks, setup portal |
| `admin.py` + `admin_page.html` | The admin web page |
| `updater.py` | Hash-verified self-update from this GitHub folder |
| `ussl.py` | Small compatibility shim (MicroPython 1.24 renamed ussl to ssl) |
| `version.py` | The running version number |
| `lib/urequests.py` | Kept for compatibility; v2's own code no longer uses it |

`runway_config.json` and `wifi.dat` are created on the light itself and are
never part of an update.

## Install

Flash MicroPython, upload the files above, and reboot. If the light has no
saved Wi-Fi it starts the setup portal; on a normal boot it blinks the last
number of its IP address digit by digit (white = hundreds, amber = tens,
violet = ones; a zero is one long blink), three times, then does a short
rainbow sweep and goes to weather duty. Full steps are in HOWTO.md.

## Admin page

Open the light's address in a browser. Status shows the category, wind,
METAR age, Wi-Fi signal, chip temperature and free memory. Settings, with
defaults:

| Setting | Default |
|---|---|
| Airport | KFLG |
| Data pin | GPIO 27 |
| LED count | 1 |
| Color order | GRB |
| Brightness | 60% |
| Night dim | 5%, 21:30–06:30 |
| High-wind blink | 15 kt |
| Weather refresh | Every 5 minutes |
| Timezone offset | −7 (Arizona) |

The page also has the update buttons, Reboot, and Re-home.

## How updates work

Checking GitHub means a TLS (HTTPS) handshake, which is the fattest memory
consumer in this project. On the classic ESP32 it does not reliably fit
alongside the running program — admin page, weather fetches and all — so
v2.2.0 moved the GitHub work into a **bare boot**: the Check and Update
buttons just leave a request file and restart the light. `boot.py` sees the
request and runs the updater with only the Wi-Fi and updater modules loaded
(about 94 KB of free heap — the handshake fits every time), writes the
result to a file, and restarts into the normal program, which displays the
result on the admin page. Downloads are verified against this folder's
`update_manifest.json` hashes before anything is swapped, the old files are
kept as `.bak` until the new build has fetched weather once, and a failed
check changes nothing. Because every check costs a restart, checks are
manual — there is no hourly auto-check.

## Troubleshooting

- **Red and green swapped:** flip Color order on the admin page (Display
  section). WS2811 modules are usually GRB.
- **Light starts the setup portal at home:** it could not hear a saved
  network. Join "RunwayLight-Setup" and re-enter the network.
- **Update check says "could not reach GitHub":** a transient network or
  GitHub problem — the light changed nothing; try the check again later.
- **No weather (grey) for a long while:** the METAR is older than 2.5
  hours or fetches are failing; the admin Status section shows the METAR
  age and the last fetch result.

## Version history

- **2.2.0** — Update checks and applies run in a bare boot (reliable TLS);
  checks are manual.
- **2.1.0** — Memory diet (admin template moved to `admin_page.html`,
  updater loaded only when needed) so weather fetches fit in RAM.
- **2.0.0** — The rewrite: JSON feed, admin page, setup portal,
  self-update, Project Finder status.

The '/Pics' directory provides examples of the build, and the STL files in
'/Runway Light Metar STL Files' print the bulb, legs and lens gasket for the
original strip build.

I hope you enjoy the build.
