import os

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from groq import APIError

from agents.chatbot import get_ai_response
from agents.services.osm_service import find_nearby_facilities


app = FastAPI(
    title="BloodOra AI",
    description="AI assistant for blood donation services",
    version="1.0.0"
)

# Set FRONTEND_ORIGINS as a comma-separated list in the hosting dashboard.
# The production website is included by default, along with local development URLs.
allowed_origins = [
    origin.strip()
    for origin in os.getenv(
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
    allow_headers=["Content-Type"]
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
def chat(request: ChatRequest):
    try:
        message = request.message
        query = message.lower()

        nearby_request = any(
            word in query
            for word in ["near me", "nearby", "nearest", "around me"]
        )

        if nearby_request:
            if request.latitude is None or request.longitude is None:
                return {
                    "reply": (
                        "Please enable location access "
                        "to find nearby facilities."
                    ),
                    "assistant": "BloodOra AI"
                }

            facilities = find_nearby_facilities(
                request.latitude,
                request.longitude,
                radius=10000
            )

            if "hospital" in query:
                facilities = [
                    item for item in facilities
                    if item["type"] == "Hospital"
                ]
            elif "blood bank" in query:
                facilities = [
                    item for item in facilities
                    if item["type"] == "Blood Bank"
                ]

            if not facilities:
                return {
                    "reply": "No matching mapped facilities were found nearby.",
                    "assistant": "BloodOra AI"
                }

            reply = "## Nearby Facilities\n\n"
            for index, item in enumerate(facilities[:15], start=1):
                reply += (
                    f"### {index}. {item['name']}\n"
                    f"- Type: {item['type']}\n"
                    f"- Address: {item.get('address') or 'Not listed'}\n"
                    f"- Phone: {item.get('phone') or 'Not listed'}\n\n"
                )

            reply += (
                "*Source: OpenStreetMap. These are mapped locations, "
                "not confirmed live blood stock.*"
            )
            return {"reply": reply, "assistant": "BloodOra AI"}

        reply = get_ai_response(message, request.history)
        return {"reply": reply, "assistant": "BloodOra AI"}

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
