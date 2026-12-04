# Runway Light v2 - boot.py (runs before main.py on every boot)
import esp
import gc

esp.osdebug(None)
gc.collect()
