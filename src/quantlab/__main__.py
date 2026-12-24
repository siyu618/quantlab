"""Allow ``python -m quantlab ...`` (used for detached background jobs)."""

from quantlab.cli import app

if __name__ == "__main__":
    app()
