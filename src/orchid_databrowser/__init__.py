"""Orchid Data Browser: browse saved runs by day and fridge, with thumbnails and an inspector.

Start it with ``orchid-databrowser ROOT`` (or ``python -m orchid_databrowser ROOT``), or from Python::

    from orchid_databrowser import create_app
    create_app(["~/data"]).run(port=8055)

It reads the run folders that orchid writes (docs/data-format.md) and needs zarro, not orchid.
"""

from .app import create_app

__all__ = ["create_app"]
