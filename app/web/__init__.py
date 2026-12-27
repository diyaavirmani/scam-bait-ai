"""Track C dashboard: pages (/chats, /calls, /cases, /export), JSON API and exports. Operator routes use DashboardAccess.

`router` includes everything; app/main.py does `app.include_router(app.web.router)`.
"""
from fastapi import APIRouter

from app.web import api, export, insights, pages, practice, summary

router = APIRouter()
router.include_router(pages.router)
router.include_router(practice.router)
router.include_router(api.router)
router.include_router(export.router)
router.include_router(summary.router)
router.include_router(insights.router)

__all__ = ["router"]
