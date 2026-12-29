import asyncio
import json
import re
from collections import deque
from time import monotonic
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fastapi import APIRouter, HTTPException, Request as HTTPRequest
from pydantic import BaseModel, Field, field_validator

from backend.app.config.settings import settings

router = APIRouter()
_recent_submissions = deque()
WAIT_SECONDS = 10 * 60
MAX_TOTAL = 5


class ContactMessage(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    message: str = Field(min_length=1, max_length=5000)

    @field_validator("name", "email", "message")
    @classmethod
    def strip_and_validate(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("This field is required")
        return value

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value):
            raise ValueError("Enter a valid email address")
        return value


def _send_feedback(payload: ContactMessage) -> None:
    body = json.dumps({
        "from": settings.contact_sender,
        "to": [settings.contact_email],
        "reply_to": payload.email,
        "subject": "Docent feedback",
        "text": f"Name: {payload.name}\nEmail: {payload.email}\n\n{payload.message}",
    }).encode("utf-8")
    request = Request("https://api.resend.com/emails", data=body, method="POST", headers={
        "Authorization": f"Bearer {settings.resend_api_key}", "Content-Type": "application/json", "User-Agent": "Docent/1.0",
    })
    with urlopen(request, timeout=10) as response:
        if response.status not in (200, 201):
            raise RuntimeError("Email service rejected the request")


@router.post("/contact")
async def send_contact_message(payload: ContactMessage, request: HTTPRequest):
    if not settings.resend_api_key or not settings.contact_email:
        raise HTTPException(status_code=503, detail="The contact form isn't working right now. Please try again later.")
    now = monotonic()
    while _recent_submissions and _recent_submissions[0][0] <= now - WAIT_SECONDS:
        _recent_submissions.popleft()
    sender = request.client.host if request.client else ""
    already_sent = any(address == sender for _, address in _recent_submissions)
    if already_sent or len(_recent_submissions) >= MAX_TOTAL:
        raise HTTPException(status_code=429, detail="The form can't take another message right now. Please try again in 10 minutes.")
    submission = (now, sender)
    _recent_submissions.append(submission)
    try:
        await asyncio.to_thread(_send_feedback, payload)
    except (HTTPError, URLError, TimeoutError, OSError, RuntimeError):
        if submission in _recent_submissions:
            _recent_submissions.remove(submission)
        raise HTTPException(status_code=502, detail="Could not send your message. Please try again.") from None
    return {"accepted": True}
