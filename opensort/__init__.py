from importlib.metadata import (
    PackageNotFoundError,
    version,
)

try:
    __version__ = version("opensort")

except PackageNotFoundError:
    __version__ = "1.0.0rc1"