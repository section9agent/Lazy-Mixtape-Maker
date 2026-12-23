"""Using the graphics card without holding up the rest of the app.

Python runs one thread at a time. A thread that has to wait for something is meant to say so, and the others carry
on; moderngl doesn't say so. While the graphics card (or its driver) was busy with a heavy visual, the window and
the sound stood still with it, even though visuals are drawn on threads of their own. The same OpenGL calls made
through ctypes do let the others run, so the three that can take long are made here:

    warm()     the driver turning a visual's code into a program (the first time can take a second or more)
    quad()     drawing it (the driver often finishes compiling at the first drawing)
    finish()   waiting for the finished picture, so that reading it back takes no time

Whatever isn't found, or isn't talking to the same OpenGL context, is left to moderngl as before. So is everything
if a tiny picture drawn this way first doesn't come out right, or with LMM_GL_PLAIN=1 set."""
from __future__ import annotations

import ctypes
import os
import re
import struct
import sys
import time

_TRIANGLE_STRIP, _RENDERER = 0x0005, 0x1F01
_VERTEX, _FRAGMENT, _LINKED = 0x8B31, 0x8B30, 0x8B82
_SOFTWARE = re.compile(r"llvmpipe|softpipe|swrast|basic render|gdi generic", re.I)

_lib = None


def _library():
    """The system's OpenGL library (False when there's none to be found)."""
    global _lib
    if _lib is None:
        _lib = False
        if os.environ.get("LMM_GL_PLAIN"):
            return _lib
        names = {"win32": ["opengl32"], "darwin": ["/System/Library/Frameworks/OpenGL.framework/OpenGL"]}.get(
            sys.platform, ["libGL.so.1", "libOpenGL.so.0"])
        for n in names:
            try:
                lib = ctypes.WinDLL(n) if sys.platform == "win32" else ctypes.CDLL(n)
                lib.glGetString.restype, lib.glGetString.argtypes = ctypes.c_char_p, [ctypes.c_uint]
                for f, args in (("glFinish", []), ("glDrawArrays", [ctypes.c_uint, ctypes.c_int, ctypes.c_int])):
                    getattr(lib, f).restype, getattr(lib, f).argtypes = None, args
                _lib = lib
                break
            except (OSError, AttributeError):
                continue
    return _lib


def _function(lib, name: str, res, *args):
    """An OpenGL 2+ function. Windows' own library only has the oldest ones; the driver is asked for the rest."""
    if sys.platform == "win32":
        get = lib.wglGetProcAddress
        get.restype, get.argtypes = ctypes.c_void_p, [ctypes.c_char_p]
        at = get(name.encode())
        if at in (None, 0, 1, 2, 3, ctypes.c_void_p(-1).value):
            raise AttributeError(name)
        return ctypes.WINFUNCTYPE(res, *args)(at)
    f = getattr(lib, name)
    f.restype, f.argtypes = res, list(args)
    return f


class Gpu:
    """The calls above for one OpenGL context. Made, and used, on the thread the context belongs to."""

    trust = 0             # how it's going with warm(): below -1, this driver doesn't keep what it has compiled
                          # (everything would be compiled twice), so it isn't used any more

    def __init__(self, ctx):
        self.ctx = ctx
        try:
            self.name = str(ctx.info.get("GL_RENDERER", ""))
        except Exception:  # noqa: BLE001
            self.name = ""
        self.software = bool(_SOFTWARE.search(self.name))      # drawn by the processor: every step can take long
        self._finish = self._draw = self._fn = None
        lib = _library()
        if not lib:
            return
        got = lib.glGetString(_RENDERER)
        if not got or got.decode("utf-8", "replace") != self.name:
            return                                             # (it's looking at another context, or at none)
        self._finish, self._draw = lib.glFinish, lib.glDrawArrays
        u, i, p = ctypes.c_uint, ctypes.c_int, ctypes.POINTER
        try:
            self._fn = {n: _function(lib, "gl" + n, *sig) for n, sig in {
                "CreateShader": (u, u), "DeleteShader": (None, u), "CompileShader": (None, u),
                "ShaderSource": (None, u, i, p(ctypes.c_char_p), p(i)), "CreateProgram": (u,),
                "DeleteProgram": (None, u), "AttachShader": (None, u, u), "LinkProgram": (None, u),
                "GetProgramiv": (None, u, u, p(i))}.items()}
        except (AttributeError, OSError):
            self._fn = None
        if not self._try_out():
            self._finish = self._draw = self._fn = None

    def _try_out(self) -> bool:
        """Compile, draw and read back 4 x 4 pixels the direct way, and look at them."""
        ctx, made, was = self.ctx, [], None
        vertex = "#version 330\nin vec2 p; void main() { gl_Position = vec4(p, 0.0, 1.0); }"
        fragment = "#version 330\nout vec4 c; void main() { c = vec4(0.2, 0.4, 0.6, 1.0); }"
        try:
            was = ctx.fbo
            if self._fn is not None and not self.warm(vertex, fragment):
                return False
            made.append(ctx.program(vertex_shader=vertex, fragment_shader=fragment))
            made.append(ctx.buffer(struct.pack("8f", -1, -1, 1, -1, -1, 1, 1, 1)))
            made.append(ctx.vertex_array(made[0], [(made[1], "2f", "p")]))
            made.append(ctx.texture((4, 4), 4))
            made.append(ctx.framebuffer([made[3]]))
            made[4].use()
            made[4].clear(0.0, 0.0, 0.0, 0.0)
            self.quad(made[2])
            self.finish()
            return all(abs(a - b) <= 2 for a, b in zip(made[4].read(components=4), bytes((51, 102, 153, 255)) * 16))
        except Exception:  # noqa: BLE001 - whatever it was, moderngl can do it
            return False
        finally:
            try:
                if was is not None:
                    was.use()
                for m in reversed(made):
                    m.release()
            except Exception:  # noqa: BLE001
                pass

    @property
    def shares(self) -> bool:
        """True when the others can run while this context is busy."""
        return self._finish is not None

    def finish(self) -> None:
        """Wait until everything drawn so far is done."""
        if self._finish is not None:
            self._finish()

    def step(self) -> None:
        """Between the steps of one picture: with software drawing, wait for this one before starting the next
        (a graphics card just queues them up, and the wait is at the end)."""
        if self.software:
            self.finish()

    def quad(self, vao) -> None:
        """Draw a full-frame shape (four corners) with the program of `vao`."""
        if self._draw is None:
            vao.render(_TRIANGLE_STRIP)
            return
        vao.render(_TRIANGLE_STRIP, vertices=0)                # (moderngl gets everything ready, and draws nothing)
        self._draw(_TRIANGLE_STRIP, 0, 4)

    def program(self, vertex: str, fragment: str):
        """ctx.program(), with the driver doing its long part of the work beforehand (see warm)."""
        vertex, fragment = vertex.strip(), fragment.strip()    # (as moderngl passes them on: it has to be the same code)
        try:
            took = self.warm(vertex, fragment)
        except Exception:  # noqa: BLE001
            self._fn, took = None, 0.0
        t = time.perf_counter()
        prog = self.ctx.program(vertex_shader=vertex, fragment_shader=fragment)
        if took > 0.05:
            Gpu.trust = min(4, Gpu.trust + (2 if time.perf_counter() - t < 0.5 * took else -1))
        return prog

    def warm(self, vertex: str, fragment: str) -> float:
        """Compile and link a program, then throw it away: drivers keep what they've compiled, so moderngl gets it
        in no time right after. Returns the seconds it took (0: not done)."""
        if self._fn is None or Gpu.trust < -1:
            return 0.0
        g, t = self._fn, time.perf_counter()
        prog, shaders = 0, []
        try:
            prog = g["CreateProgram"]()
            for kind, code in ((_VERTEX, vertex), (_FRAGMENT, fragment)):
                s = g["CreateShader"](kind)
                shaders.append(s)
                raw = code.encode("utf-8", "replace")
                g["ShaderSource"](s, 1, ctypes.byref(ctypes.c_char_p(raw)), ctypes.byref(ctypes.c_int(len(raw))))
                g["CompileShader"](s)
                g["AttachShader"](prog, s)
            g["LinkProgram"](prog)
            g["GetProgramiv"](prog, _LINKED, ctypes.byref(ctypes.c_int()))        # (asking waits for the answer)
        finally:
            for s in shaders:
                g["DeleteShader"](s)
            if prog:
                g["DeleteProgram"](prog)
        took = time.perf_counter() - t
        if took > 0.03:
            time.sleep(0.02)                                   # (some drivers store it a moment later)
        return took


def of(ctx) -> Gpu:
    """The Gpu of a context (made the first time it's asked for)."""
    g = getattr(ctx, "extra", None)
    if not isinstance(g, Gpu):
        g = Gpu(ctx)
        try:
            ctx.extra = g
        except AttributeError:
            pass
    return g
