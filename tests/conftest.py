import os

os.environ.setdefault("MPLBACKEND", "Agg")

try:
    import matplotlib
except ImportError:
    pass
else:
    matplotlib.use("Agg")
