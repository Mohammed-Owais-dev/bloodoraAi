import os
import re

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from groq import APIError

from agents.chatbot import get_ai_response
from agents.services.osm_service import find_nearby_facilities, geocode_place


app = FastAPI(
    title="BloodOra AI",
    description="AI assistant for blood donation services",
    version="1.1.0"
)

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


def get_facility_search_intent(message: str):
    """Return the requested facility type and an explicitly named place."""
    query = message.lower()

    asks_for_facilities = bool(re.search(
        r"\b(blood\s*banks?|hospitals?|blood\s*cent(?:er|re)s?|"
        r"clinics?|medical\s*cent(?:er|re)s?)\b",
        query
    ))
    if not asks_for_facilities:
        return None, None

    asks_blood_bank = bool(re.search(r"\bblood\s*banks?\b", query))
    asks_hospital = bool(re.search(r"\bhospitals?\b", query))

    if asks_blood_bank and not asks_hospital:
        facility_type = "Blood Bank"
    elif asks_hospital and not asks_blood_bank:
        facility_type = "Hospital"
    else:
        facility_type = None

    place_match = re.search(
        r"\b(?:near|around|in)\s+(?:the\s+)?"
        r"([a-zA-Z][a-zA-Z\s,.-]{1,79}?)"
        r"\s*[?.!]*$",
        message.strip(),
        re.IGNORECASE
    )
    place = place_match.group(1).strip(" ,.-") if place_match else None

    if place and place.lower() in {"me", "here", "my location"}:
        place = None

    return facility_type, place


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
        facility_type, place = get_facility_search_intent(request.message)

        if facility_type is not None or place is not None:
            if place:
                coordinates = geocode_place(place)
                if not coordinates:
                    return {
                        "reply": (
                            f"I couldn't identify the location '{place}'. "
                            "Please check the spelling or share a nearby city."
                        ),
                        "assistant": "BloodOra AI"
                    }
                latitude, longitude = coordinates
                location_label = place
            elif request.latitude is not None and request.longitude is not None:
                latitude = request.latitude
                longitude = request.longitude
                location_label = "your current location"
            else:
                return {
                    "reply": (
                        "Please mention a city or area, such as "
                        "'blood banks near Vijayawada', or enable location "
                        "access to search near you."
                    ),
                    "assistant": "BloodOra AI"
                }

            facilities = find_nearby_facilities(
                latitude,
                longitude,
                radius=15000
            )

            if facility_type:
                facilities = [
                    item for item in facilities
                    if item.get("type") == facility_type
                ]

            if not facilities:
                requested = facility_type.lower() if facility_type else "matching"
                return {
                    "reply": (
                        f"I couldn't find any mapped {requested} facilities "
                        f"near {location_label}. Try a nearby area or a "
                        "broader search. OpenStreetMap coverage may be incomplete."
                    ),
                    "assistant": "BloodOra AI"
                }

            reply = f"## Facilities near {location_label.title()}\n\n"
            for index, item in enumerate(facilities[:15], start=1):
                reply += (
                    f"### {index}. {item['name']}\n"
                    f"- Type: {item['type']}\n"
                    f"- Address: {item.get('address') or 'Not listed'}\n"
                    f"- Phone: {item.get('phone') or 'Not listed'}\n\n"
                )

            reply += (
                "*Source: OpenStreetMap. These are mapped locations, "
                "not confirmed live blood stock. Please call the facility "
                "to confirm services and availability.*"
            )
            return {"reply": reply, "assistant": "BloodOra AI"}

        reply = get_ai_response(request.message, request.history)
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
