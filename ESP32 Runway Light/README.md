<b>ESP32 Runway Light v2 by Mark Harris</b><br>
<p>

![alt text](https://github.com/markyharris/MicroPython-Projects/blob/main/ESP32%20Runway%20Light/Pics/Runway%20Light%206.jpg?raw=true)

An ESP32 inside the lens of a real runway light shows the flight category of
one airport's METAR as a color: green VFR, blue MVFR, red IFR, magenta LIFR,
grey when there is no current weather. Lightning in the METAR flashes the
light yellow, and high winds blink it.<p>

<b>Version 2</b> is a ground-up rewrite of the code (the v1 code lives in the
<code>deprecated</code> folder, kept for reference). What changed and why:<p>

<ul>
<li><b>One high-power pixel instead of an LED strip.</b> The strip build
pulled 6-14 W inside a sealed glass globe; the heat destroyed its wiring and
embrittled the plastic. V2 drives a single 3 W WS2811 pixel module (12 V)
bolted to the fixture's metal bracket, which becomes its heatsink. Brightness
is capped in settings (60% default), and a chip-temperature derate backs
that up. A strip still works - set the LED count in the admin page.</li>
<li><b>JSON METAR feed.</b> aviationweather.gov's JSON API replaces the old
XML dataserver feed, so the XML libraries v1 needed are gone.</li>
<li><b>Admin page.</b> Every setting (airport, brightness, night dimming,
wind threshold, pin, LED count, color order) is changed from a web page on
the light itself - no more editing code variables and re-uploading.</li>
<li><b>Re-homing.</b> If the light cannot join a saved network, it starts a
"RunwayLight-Setup" access point with a setup page, so it can move to a new
network or owner with no keyboard, monitor or reflash. Holding the BOOT
button for 3 seconds at power-up forces the portal too.</li>
<li><b>Self-update.</b> The light checks this folder hourly for newer code
and flags it on the admin page; the owner presses "Update now" to apply it.
Settings and Wi-Fi credentials are never touched by an update.</li>
<li><b>Project Finder.</b> The light answers /api/status, so the Project
Finder tool lists it with its address and update state.</li>
<li><b>Failures degrade instead of rebooting.</b> A failed weather fetch
keeps the last category; repeated failures stop trusting it. A watchdog
still catches true hangs.</li>
</ul>

Power: a 12 V 1 A supply feeds the pixel module directly, and a small
preset 5 V buck converter (MP1584EN board) powers the ESP32 from the same
12 V. See HOWTO.md for wiring and the bench checklist.<p>

The '/Pics' directory provides examples of the build, and the STL files in
'/Runway Light Metar STL Files' print the bulb, legs and lens gasket for the
original strip build.<p>

I hope you enjoy the build.
