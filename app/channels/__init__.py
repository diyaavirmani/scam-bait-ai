"""Live text channels and separate dashboard-authorised historical analysis."""
from fastapi import APIRouter

from app.channels.honeypot import router as honeypot_router
from app.channels.sms import router as sms_router
from app.channels.telegram import router as telegram_router
from app.channels.transcript import router as transcript_router

router = APIRouter()
router.include_router(honeypot_router)
router.include_router(telegram_router)
router.include_router(sms_router)
router.include_router(transcript_router)

__all__ = ["router"]
