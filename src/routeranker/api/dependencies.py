"""FastAPI dependency providers."""

from fastapi import Request
from routeranker.api.services.application_service import ApplicationService


def get_app_service(request: Request) -> ApplicationService:
    """Retrieve the shared ApplicationService initialized in app lifespan."""
    return request.app.state.service

