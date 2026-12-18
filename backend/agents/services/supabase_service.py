import os
import re
import math
from datetime import date
from typing import Any

import httpx

SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "")


class SupabaseUnavailable(RuntimeError):
    pass


def _request_headers(access_token: str | None = None) -> dict[str, str]:
    if not SUPABASE_URL or not SUPABASE_KEY:
        raise SupabaseUnavailable(
            "Supabase is not configured. Set SUPABASE_URL and SUPABASE_KEY."
        )

    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {access_token or SUPABASE_KEY}",
        "Accept": "application/json",
    }


def _select(table: str, params: dict[str, str], access_token: str | None = None):
    url = f"{SUPABASE_URL}/rest/v1/{table}"
    try:
        response = httpx.get(
            url,
            params=params,
            headers=_request_headers(access_token),
            timeout=12,
        )
        response.raise_for_status()
        return response.json()
    except httpx.HTTPError as error:
        print(f"SUPABASE READ ERROR [{table}]:", repr(error))
        raise SupabaseUnavailable(
            "The BloodOra database could not be reached. Please try again."
        ) from error


def _extract_city(message: str) -> str | None:
    match = re.search(
        r"\b(?:near|around|in|at)\s+(?:the\s+)?"
        r"([a-zA-Z][a-zA-Z\s,.-]{1,70}?)\s*[?.!]*$",
        message.strip(),
        re.IGNORECASE,
    )
    if not match:
        return None
    city = match.group(1).strip(" ,.-")
    if city.lower() in {"me", "here", "my location", "my area"}:
        return None
    return city


def _distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def _get_user_id(access_token: str | None) -> str | None:
    if not access_token:
        return None
    try:
        response = httpx.get(
            f"{SUPABASE_URL}/auth/v1/user",
            headers=_request_headers(access_token),
            timeout=10,
        )
        if response.status_code == 401:
            return None
        response.raise_for_status()
        return response.json().get("id")
    except httpx.HTTPError as error:
        print("SUPABASE AUTH CHECK ERROR:", repr(error))
        return None


def retrieve_supabase_context(
    message: str,
    access_token: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
) -> dict[str, Any]:
    """
    Retrieve only the relevant BloodOra records. Public records use RLS;
    personal records are queried with the caller's verified access token.
    Donor directory data is intentionally never exposed.
    """
    query = message.lower()
    city = _extract_city(message)
    context: dict[str, Any] = {}
    user_id = _get_user_id(access_token)

    asks_banks = bool(re.search(r"blood\s*banks?|blood\s*cent(?:er|re)s?", query))
    asks_stock = bool(re.search(
        r"stock|availability|available|units|blood group|blood type|"
        r"o\+|o-|a\+|a-|b\+|b-|ab\+|ab-",
        query,
    ))
    asks_camps = bool(re.search(r"camp|camps|donation event|upcoming event", query))
    asks_donor_directory = bool(re.search(
        r"donors?\s+(?:near|in|around)|available donors?|find donors?|"
        r"donor list|donor details",
        query,
    ))
    asks_personal = bool(re.search(
        r"my account|my profile|my request|my requests|my donor|"
        r"my registration|my details",
        query,
    ))

    if asks_banks or asks_stock or (not asks_camps and not asks_personal and not asks_donor_directory and re.search(r"facility|hospital", query)):
        params = {
            "select": "id,name,city,address,phone,lat,lng,verified",
            "verified": "eq.true",
            "limit": "100",
        }
        if city:
            params["city"] = f"ilike.*{city}*"
        banks = _select("blood_banks", params)
        if latitude is not None and longitude is not None:
            ranked = []
            for bank in banks:
                if bank.get("lat") is None or bank.get("lng") is None:
                    continue
                distance = _distance_km(
                    latitude, longitude, float(bank["lat"]), float(bank["lng"])
                )
                if distance <= 30:
                    bank["distance_km"] = round(distance, 1)
                    ranked.append(bank)
            banks = sorted(ranked, key=lambda item: item["distance_km"])
        context["verified_blood_banks"] = banks[:25]

    if asks_stock:
        stock_params = {
            "select": "blood_group,available,updated_at,blood_banks!inner(name,city,address,phone,lat,lng,verified)",
            "available": "eq.true",
            "blood_banks.verified": "eq.true",
            "order": "updated_at.desc",
            "limit": "100",
        }
        if city:
            stock_params["blood_banks.city"] = f"ilike.*{city}*"
        group_match = re.search(r"\b(AB[+-]|A[+-]|B[+-]|O[+-])\b", message, re.I)
        if group_match:
            stock_params["blood_group"] = f"eq.{group_match.group(1).upper()}"
        context["available_stock"] = _select("inventory", stock_params)

    if asks_camps:
        context["upcoming_camps"] = _select(
            "camps",
            {
                "select": "title,organizer,venue,city,camp_date,lat,lng",
                "camp_date": f"gte.{date.today().isoformat()}",
                "order": "camp_date.asc",
                "limit": "20",
            },
        )

    if asks_personal:
        if not user_id:
            context["personal_data_notice"] = (
                "The user is not signed in with a valid BloodOra session. "
                "Ask them to sign in before discussing private account records."
            )
        else:
            context["own_account"] = _select(
                "accounts",
                {
                    "select": "full_name,city,district,state,blood_group",
                    "user_id": f"eq.{user_id}",
                    "limit": "1",
                },
                access_token,
            )
            context["own_donor_profile"] = _select(
                "donors",
                {
                    "select": "blood_group,city,available",
                    "user_id": f"eq.{user_id}",
                    "limit": "1",
                },
                access_token,
            )
            context["own_requests"] = _select(
                "requests",
                {
                    "select": "blood_group,hospital,units,status,created_at,city",
                    "user_id": f"eq.{user_id}",
                    "order": "created_at.desc",
                    "limit": "10",
                },
                access_token,
            )

    if asks_donor_directory:
        context["donor_privacy_notice"] = (
            "BloodOra donor records are private under Row Level Security. "
            "Do not list or reveal other donors' names, phone numbers, locations, "
            "or personal details. Direct the user to the official blood request "
            "workflow or a verified blood bank."
        )

    return context
