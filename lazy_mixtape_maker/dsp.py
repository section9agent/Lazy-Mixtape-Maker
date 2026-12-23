"""scipy's filters, loaded when the first of them is used.

scipy.signal brings a hundred other modules along and takes longer to load than the rest of the app put together.
Nothing needs it until there's sound to work on, so the window opens first; warm() then loads it in the background."""
from __future__ import annotations


def butter(*a, **k):
    from scipy.signal import butter as f
    return f(*a, **k)


def sosfilt(*a, **k):
    from scipy.signal import sosfilt as f
    return f(*a, **k)


def fftconvolve(*a, **k):
    from scipy.signal import fftconvolve as f
    return f(*a, **k)


def uniform_filter1d(*a, **k):
    from scipy.ndimage import uniform_filter1d as f
    return f(*a, **k)


def maximum_filter1d(*a, **k):
    from scipy.ndimage import maximum_filter1d as f
    return f(*a, **k)


def warm() -> None:
    import scipy.ndimage
    import scipy.signal  # noqa: F401
