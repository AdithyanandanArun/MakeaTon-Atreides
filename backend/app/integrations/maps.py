"""Provide free Google Maps links from the school's configured route stops."""

from urllib.parse import urlencode


def google_directions_url(origin: str, destination: str, waypoints: list[str]) -> str:
    """Build a shareable directions URL without using a paid Maps API."""
    query = urlencode(
        {
            "api": "1",
            "origin": origin,
            "destination": destination,
            "waypoints": "|".join(waypoints),
        }
    )
    return f"https://www.google.com/maps/dir/?{query}"
