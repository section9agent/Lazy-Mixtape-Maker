"""Shadertoy code is GLSL ES 3.00 run by web browsers (through ANGLE). Desktop graphics drivers each read GLSL a
little differently, and some Shadertoy code that runs on the website trips one or another of them. This file
smooths those differences out before a shader is compiled:

- characters outside plain ASCII (an em dash in a comment...) and Windows line ends: some drivers stop reading
  the code properly when they meet one;
- function-like macros: a call such as remap(x, -1.0, 1.0) put "x--1.0" together on Mesa (Linux, the Steam
  Deck), which then reads "x--" (decrement) instead of "x - -1.0". The macro's parameters are given spaces;
- a shader that defines its own version of a built-in function (Material mix(Material, Material, float)): on
  Mesa that hides every built-in mix(), so the shader's own calls to the normal mix() stop compiling. The built-in
  versions are declared again, as the shader's own, before its definition;
- WebGL-only lines (#extension GL_OES_standard_derivatives) are dropped.
"""
from __future__ import annotations

import re

# ----------------------------------------------------------------------------------------- text clean-up
_EXT = re.compile(r"^[ \t]*#[ \t]*extension[ \t]+GL_(OES|EXT)_[A-Za-z_]+[^\n]*$", re.M)


def clean(src: str) -> str:
    src = src.replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    src = "".join(c if ord(c) < 128 else " " for c in src)
    src = _EXT.sub("", src)
    return src


_DEFINE = re.compile(r"^([ \t]*#[ \t]*define[ \t]+[A-Za-z_]\w*)\(([^)]*)\)((?:[^\n]*\\\n)*[^\n]*)$", re.M)


def space_macro_args(src: str) -> str:
    """#define remap(x,a,b,c,d) (((x-a)/(b-a))*(d-c)+c)  ->  every parameter in the body gets a space either side,
    so an argument like -1.0 can never fuse with the body's own '-' into '--'."""
    def fix(m):
        head, params, body = m.group(1), m.group(2), m.group(3)
        names = [p.strip() for p in params.split(",") if p.strip()]
        if not names:
            return m.group(0)
        pat = re.compile(r"(?<![\w.])(" + "|".join(re.escape(n) for n in names) + r")(?!\w)")
        return f"{head}({params}){pat.sub(r' \1 ', body)}"
    return _DEFINE.sub(fix, src)


# -------------------------------------------------------------------------- shaders overloading built-ins
_G = ("float", "vec2", "vec3", "vec4")
_GI = ("int", "ivec2", "ivec3", "ivec4")
_GU = ("uint", "uvec2", "uvec3", "uvec4")
_GB = ("bool", "bvec2", "bvec3", "bvec4")


def _gen(ret, args, types):
    """Signatures for every size of a genType function: args/ret use 'T' for the generic type, 'S' for its
    scalar, 'B' for the matching bool vector."""
    out = []
    for i, T in enumerate(types):
        S = types[0]
        B = _GB[i]
        sub = lambda s: s.replace("T", T).replace("S", S).replace("B", B)  # noqa: E731
        out.append((sub(ret), [sub(a) for a in args]))
    return out


def _builtins():
    b: dict[str, list] = {}

    def add(name, sigs):
        b.setdefault(name, []).extend(sigs)
    for n in ("sin", "cos", "tan", "asin", "acos", "exp", "log", "exp2", "log2", "sqrt", "inversesqrt", "abs", "sign",
              "floor", "ceil", "fract", "round", "trunc", "radians", "degrees", "normalize", "sinh", "cosh", "tanh",
              "asinh", "acosh", "atanh", "roundEven"):
        add(n, _gen("T", ["T"], _G))
    add("abs", _gen("T", ["T"], _GI))
    add("sign", _gen("T", ["T"], _GI))
    add("atan", _gen("T", ["T", "T"], _G) + _gen("T", ["T"], _G))
    add("pow", _gen("T", ["T", "T"], _G))
    for n in ("mod", "min", "max"):
        add(n, _gen("T", ["T", "T"], _G) + _gen("T", ["T", "float"], _G[1:]))
    for n in ("min", "max"):
        add(n, _gen("T", ["T", "T"], _GI) + _gen("T", ["T", "int"], _GI[1:]) + _gen("T", ["T", "T"], _GU)
            + _gen("T", ["T", "uint"], _GU[1:]))
    add("clamp", _gen("T", ["T", "T", "T"], _G) + _gen("T", ["T", "float", "float"], _G[1:])
        + _gen("T", ["T", "T", "T"], _GI) + _gen("T", ["T", "int", "int"], _GI[1:])
        + _gen("T", ["T", "T", "T"], _GU) + _gen("T", ["T", "uint", "uint"], _GU[1:]))
    add("mix", _gen("T", ["T", "T", "T"], _G) + _gen("T", ["T", "T", "float"], _G[1:]) + _gen("T", ["T", "T", "B"], _G))
    add("step", _gen("T", ["T", "T"], _G) + _gen("T", ["float", "T"], _G[1:]))
    add("smoothstep", _gen("T", ["T", "T", "T"], _G) + _gen("T", ["float", "float", "T"], _G[1:]))
    add("length", _gen("float", ["T"], _G))
    add("distance", _gen("float", ["T", "T"], _G))
    add("dot", _gen("float", ["T", "T"], _G))
    add("cross", [("vec3", ["vec3", "vec3"])])
    add("reflect", _gen("T", ["T", "T"], _G))
    add("refract", _gen("T", ["T", "T", "float"], _G))
    add("faceforward", _gen("T", ["T", "T", "T"], _G))
    return b


BUILTINS = _builtins()
_TYPES = set(_G + _GI + _GU + _GB) | {"void", "mat2", "mat3", "mat4"}
_FUNC = re.compile(r"(?<![\w.])([A-Za-z_]\w*)\s+([A-Za-z_]\w*)\s*\(([^()]*)\)\s*[{;]")


def shim_builtin_overloads(src: str) -> str:
    """When the shader declares its own function with a built-in's name (and arguments of its own types), declare
    every built-in version of that function first, as the shader's own (calling wrappers made while the built-in
    was still visible). Then the shader's code finds all of them, as it does on Shadertoy."""
    seen: dict[str, int] = {}
    mine: dict[str, set] = {}
    for m in _FUNC.finditer(src):
        ret, name, params = m.group(1), m.group(2), m.group(3)
        if name not in BUILTINS or ret in ("return", "else", "new"):
            continue
        types = tuple(_param_type(p) for p in params.split(",") if p.strip() and p.strip() != "void")
        mine.setdefault(name, set()).add(types)
        seen.setdefault(name, m.start())
    if not seen:
        return src
    pre, post = [], []
    for name in seen:
        for ret, args in BUILTINS[name]:
            if tuple(args) in mine[name]:
                continue                                   # (the shader has its own of this exact one)
            ps = ", ".join(f"{a} _a{i}" for i, a in enumerate(args))
            call = ", ".join(f"_a{i}" for i in range(len(args)))
            w = f"_lmm_builtin_{name}"
            pre.append(f"{ret} {w}({ps}){{ return {name}({call}); }}")
            post.append(f"{ret} {name}({ps}){{ return {w}({call}); }}")
    at = _line_start(src, min(seen.values()))
    block = "\n".join(pre + post) + "\n"
    n_lines = block.count("\n")
    line_no = src.count("\n", 0, at) + 1
    return src[:at] + block + f"#line {line_no}\n" + src[at:] if n_lines else src


def _param_type(p: str) -> str:
    words = [w for w in re.split(r"\s+", p.strip()) if w and w not in ("in", "out", "inout", "const", "highp",
                                                                        "mediump", "lowp", "precise")]
    return words[0] if words else ""


def _line_start(src: str, i: int) -> int:
    """The start of the top-level statement that holds index i (back to the line start)."""
    return src.rfind("\n", 0, i) + 1


def prepare(src: str, shim: bool = False) -> str:
    """The clean-ups above; shim adds the built-in re-declarations (only for drivers that need them: on the
    others re-declaring a built-in is itself an error, so that's tried second)."""
    src = space_macro_args(clean(src))
    return shim_builtin_overloads(src) if shim else src


def overloads_builtins(src: str) -> bool:
    return any(m.group(2) in BUILTINS and m.group(1) not in ("return", "else", "new") for m in _FUNC.finditer(src))
