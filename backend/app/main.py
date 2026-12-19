"""Create the FastAPI app and expose a liveness endpoint for the scaffold."""

from fastapi import FastAPI

app = FastAPI(title="FirstGear API", version="0.1.0")


@app.get("/health", tags=["system"])
async def health() -> dict[str, str]:
    """Report that the API process can answer requests."""
    return {"status": "ok"}
