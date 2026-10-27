"""Public release identity only; never contains device or signing secrets."""
VERSION = "0.14.2"
UPDATE_PROTOCOL = 1
TEST_BUILD = False
PILOT_BUILD = False


def runtime_channel():
    import sys
    return "legacy" if sys.version_info[:2] == (3, 8) else "modern"


def runtime_architecture():
    import struct
    return "x64" if struct.calcsize("P") == 8 else "x86"
