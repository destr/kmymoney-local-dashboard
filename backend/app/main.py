"""Application factory/entrypoint for the local KMyMoney dashboard server."""

from __future__ import annotations

import os

import uvicorn

from backend.app.api import AppState, create_app

__all__ = ["AppState", "create_app", "run"]


def run() -> None:
    host = os.environ.get("KMY_HOST", "127.0.0.1")
    port = int(os.environ.get("KMY_PORT", "8000"))
    uvicorn.run(create_app(), host=host, port=port)


if __name__ == "__main__":
    run()
