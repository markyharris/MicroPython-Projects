# Compatibility shim: MicroPython 1.24 renamed the ussl module to ssl
# and dropped the old name. Older libraries - the bundled urequests
# among them - still do "import ussl". This file gives them the ssl
# module's contents under the old name.
from ssl import *

import ssl as _ssl

wrap_socket = _ssl.wrap_socket
