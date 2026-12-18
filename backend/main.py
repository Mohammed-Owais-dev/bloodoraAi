from fastapi import FastAPI, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from groq import APIError

from agents.chatbot import get_ai_response
from agents.services.supabase_service import (
    retrieve_supabase_context,
    SupabaseUnavailable,
)


app = FastAPI(
    title="BloodOra AI",
    description="AI assistant for blood donation services",
    version="1.2.0"
)

allowed_origins = [
    origin.strip()
    for origin in __import__("os").getenv(
        "FRONTEND_ORIGINS",
        "https://blood-ora.vercel.app,"
        "http://localhost:5500,http://127.0.0.1:5500,"
        "http://localhost:5501,http://127.0.0.1:5501,"
        "http://localhost:5173,http://127.0.0.1:5173"
    ).split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type", "Authorization"]
)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    history: list[dict] = Field(default_factory=list)
    latitude: float | None = None
    longitude: float | None = None


@app.get("/")
def home():
    return {
        "message": "Welcome to BloodOra AI",
        "status": "Server running"
    }


@app.get("/health")
def health():
    return {"status": "healthy"}


@app.post("/chat")
def chat(
    request: ChatRequest,
    authorization: str | None = Header(default=None)
):
    try:
        access_token = None
        if authorization and authorization.lower().startswith("bearer "):
            access_token = authorization.split(" ", 1)[1].strip()

        # Fetch relevant, current records from Supabase before every AI answer.
        database_context = retrieve_supabase_context(
            message=request.message,
            access_token=access_token,
            latitude=request.latitude,
            longitude=request.longitude,
        )

        reply = get_ai_response(
            request.message,
            request.history,
            database_context=database_context,
        )
        return {
            "reply": reply,
            "assistant": "BloodOra AI",
            "data_source": "Supabase"
        }

    except SupabaseUnavailable as error:
        print("SUPABASE ERROR:", repr(error))
        raise HTTPException(
            status_code=503,
            detail="BloodOra database is temporarily unavailable. Please try again."
        )

    except APIError as error:
        print("GROQ API ERROR:", repr(error))
        raise HTTPException(
            status_code=502,
            detail="The AI service is temporarily unavailable."
        )

    except Exception as error:
        print("GENERAL CHAT ERROR:", repr(error))
        raise HTTPException(
            status_code=500,
            detail="Something went wrong. Please try again."
        )
