# Runway Light v2 - boot.py (runs before main.py on every boot)
import esp
import gc

esp.osdebug(None)
gc.collect()

# Update work (check or apply) runs here, in a bare boot, when the
# main program left a request file: GitHub's TLS handshake does not
# reliably fit alongside the running program on this chip, but it
# fits easily with only wifimgr and updater loaded. run_boot_mode
# never returns (it resets into a normal boot with the result saved
# for the admin page); the guard keeps any surprise from stopping
# the light from booting.
try:
    import os
    if "update_request.txt" in os.listdir():
        import updater
        updater.run_boot_mode()
except Exception:
    pass
