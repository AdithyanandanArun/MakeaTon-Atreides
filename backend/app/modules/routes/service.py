from fastapi import HTTPException
from .models import Route


def validate_route(db, route_id, category, pickup, dropoff):
    route = db.get(Route, route_id)
    if not (
        route
        and route.active
        and category in route.categories
        and pickup in route.pickups
        and dropoff in route.dropoffs
    ):
        raise HTTPException(
            422, "Choose an active route and valid stops for this category."
        )
    return route
