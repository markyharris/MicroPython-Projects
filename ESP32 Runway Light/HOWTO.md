# Runway Light v2 - HOWTO

## Wiring (single 3 W pixel build)

- 12 V 1 A supply -> screw-terminal barrel jack.
- Jack +12 V -> pixel module power wire AND buck converter input +.
- Jack ground -> pixel module ground, buck input ground, ESP32 GND (all
  grounds common).
- Pixel module data wire -> ESP32 GPIO 27 (the default data pin; changeable
  on the admin page). On most of these modules the wires are red = 12 V,
  green = data, black = ground - confirm against the listing's photo.
- Buck converter output (5 V, meter it before connecting) -> ESP32 VIN pin.
  Never feed 5 V into the 3V3 pin.
- Bolt the module's aluminum plate to the fixture's metal lamp bracket -
  the bracket is the heatsink. Silicone-insulated wire and soldered,
  heat-shrunk joints throughout; no Dupont connectors inside the globe.

## First install (Thonny)

1. Flash MicroPython (GENERIC ESP32 build) if the board does not have it.
2. Upload these files to the board root: boot.py, main.py, config.py,
   metar.py, wifimgr.py, updater.py, admin.py, admin_page.html,
   version.py, ussl.py, and lib/urequests.py (in the lib folder).
3. Reboot. If the board has no saved Wi-Fi (or cannot join it), it starts
   the "RunwayLight-Setup" access point: join it with a phone, open
   http://192.168.4.1, pick your network and enter its password. The
   confirmation page shows the light's address on your network - write it
   down - then the light restarts.
4. On a normal boot the pixel blinks the last number of its IP address,
   digit by digit (white = hundreds, amber = tens, violet = ones; a zero is
   one long blink), three times, then does a short rainbow sweep and goes
   to weather duty.
5. Open http://<that address>/ for the admin page: status, settings,
   updates, reboot and re-home.

## Upgrading a board that ran v1

1. Upload the v2 files over the old ones. Keep the board's existing
   wifi.dat - v2 reads the same file, so the light rejoins your network
   with no setup.
2. Optional tidy-up on the board: delete lib/xmltok.py, lib/xmltok2.py,
   lib/urllib and lib/xml (only the old XML feed needed them).
3. Reboot and check the admin page. Settings start at the v2 defaults
   (airport KFLG, 1 LED, GRB order, 60% brightness); adjust from the page.

## Bench checklist

1. Meter the buck board: 12 V in, a clean 5.0 V out, before the ESP32 is
   connected.
2. Power up on the bench (not yet in the globe): setup portal or rejoin,
   blink code matches the admin address, rainbow sweep, then a steady
   category color.
3. If red and green are swapped, flip Color order on the admin page
   (Display section) - WS2811 modules are usually GRB.
4. Admin page: confirm the airport, wind and METAR age look right, and
   that Status shows a sane chip temperature.
5. Press "Check for updates" once: the light restarts, checks in a bare
   boot, restarts again, and the admin page then reports up to date
   (allow about 30 seconds). That proves the self-update path can reach
   GitHub.
6. Run it in the globe for an evening and check the admin chip
   temperature again. If the derate ever engages you will see brightness
   ease down rather than the wiring cooking.

## Notes

- Night dimming uses the clock set from NTP at boot; if the clock never
  sets, the light stays at day brightness and keeps retrying hourly.
- Re-home (admin page, or BOOT held 3 s at power-up) erases only the
  saved Wi-Fi; your other settings stay.
- Updates download from this GitHub folder and verify every file's hash
  before swapping; a failed check changes nothing. The previous files are
  kept as .bak until the new build has fetched weather once.
- Checks and applies run in a bare boot (boot.py + updater only), because
  GitHub's TLS handshake does not reliably fit beside the running
  program on the classic ESP32. That is why the light restarts twice for
  a check, and why checks are manual rather than hourly.
