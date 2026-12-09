"""
POST /chat ,  the shopping-assistant endpoint.

All the orchestration (input guards -> agent -> output guard -> response shaping)
lives in backend/chatbot/pipeline.py, so the exact same pipeline backs the
standalone chatbot POC. This module is only the HTTP layer.
"""

from fastapi import APIRouter
from pydantic import BaseModel, Field

from ..chatbot.pipeline import MAX_MESSAGE_CHARS, run_chat

# Split so the read replica / write replica of the deployment can each mount only
# the half it serves. The monolith (main.py) mounts both. The chatbot only reads
# from MongoDB, so it lives on the read side; write_router stays empty.
read_router = APIRouter(prefix="/chat", tags=["Chatbot"])
write_router = APIRouter(prefix="/chat", tags=["Chatbot"])


class ChatRequest(BaseModel):
    message: str = Field(default="", strict=True, max_length=MAX_MESSAGE_CHARS)


@read_router.post("")
async def chat_bot(data: ChatRequest):
    """
    Accept ``{"message": "..."}`` and return either a plain-text reply or a list
    of matching products: ``{"type": "text" | "products", "message", "data"}``.
    """
    return await run_chat(data.message)
