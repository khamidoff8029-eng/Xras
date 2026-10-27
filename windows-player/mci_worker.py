"""Private, credential-free MCI process. A stuck codec can be terminated safely."""
import ctypes
import json
import sys
import os


def inherited_stream(number, mode):
    # Windowed frozen executables can have sys.stdin/stdout=None despite pipes.
    import msvcrt
    kernel = ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.GetStdHandle.argtypes=[ctypes.c_uint32];kernel.GetStdHandle.restype=ctypes.c_void_p
    handle=kernel.GetStdHandle(number & 0xffffffff)
    if not handle or handle==ctypes.c_void_p(-1).value:raise OSError('IPC handle unavailable')
    fd=msvcrt.open_osfhandle(handle,os.O_BINARY | (os.O_RDONLY if mode=='r' else os.O_WRONLY))
    return open(fd,mode,encoding='utf-8',buffering=1)


def main():
    incoming=sys.stdin or inherited_stream(-10,'r')
    outgoing=sys.stdout or inherited_stream(-11,'w')
    dll = ctypes.WinDLL('winmm')
    dll.mciSendStringW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p]
    dll.mciSendStringW.restype = ctypes.c_uint
    while True:
        line = incoming.readline(16385)
        if not line: return 0
        if len(line) > 16384: return 2
        try:
            text = json.loads(line)['command']
            if not isinstance(text, str) or len(text) > 8192: return 2
            output = ctypes.create_unicode_buffer(128)
            error = dll.mciSendStringW(text, output, len(output), None)
            result = {'ok': not bool(error), 'value': output.value, 'error': error}
        except Exception:
            result = {'ok': False, 'error': -1}
        outgoing.write(json.dumps(result)+'\n'); outgoing.flush()


if __name__ == '__main__':
    raise SystemExit(main())
