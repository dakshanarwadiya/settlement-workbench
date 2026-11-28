"""Serve the API and the compiled React application from a single origin."""

from pathlib import Path

from fastapi.staticfiles import StaticFiles

from backend.app import app


frontend = Path(__file__).resolve().parent / "frontend" / "dist"
if frontend.is_dir():
    app.mount("/", StaticFiles(directory=frontend, html=True), name="workbench")
