"""Load and cache numerical operations on first use."""

def __getattr__(name):
    try:
        import numpy
    except ModuleNotFoundError as exc:
        raise RuntimeError("Install the music extra with pip install '.[music]'") from exc
    value = getattr(numpy, name)
    globals()[name] = value
    return value
