import httpx

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "BloodOraAI/1.1"


def geocode_place(place):
    """Resolve a city/area name to latitude and longitude using Nominatim."""
    try:
        response = httpx.get(
            NOMINATIM_URL,
            params={
                "q": place,
                "format": "jsonv2",
                "limit": 1,
                "countrycodes": "in"
            },
            headers={"User-Agent": USER_AGENT},
            timeout=15
        )
        response.raise_for_status()
        results = response.json()

        if not results:
            return None

        return float(results[0]["lat"]), float(results[0]["lon"])

    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        print("GEOCODING ERROR:", repr(error))
        raise RuntimeError("Unable to look up the requested location.") from error


def find_nearby_facilities(latitude, longitude, radius=15000):
    query = f"""
    [out:json][timeout:30];
    (
      nwr(around:{radius},{latitude},{longitude})["amenity"="hospital"];
      nwr(around:{radius},{latitude},{longitude})["healthcare"="hospital"];
      nwr(around:{radius},{latitude},{longitude})["healthcare"="blood_bank"];
      nwr(around:{radius},{latitude},{longitude})["amenity"="blood_bank"];
    );
    out center tags;
    """

    try:
        response = httpx.post(
            OVERPASS_URL,
            data={"data": query},
            headers={"User-Agent": USER_AGENT},
            timeout=45
        )
        response.raise_for_status()

        data = response.json()
        facilities = []
        seen_facilities = set()

        for element in data.get("elements", []):
            tags = element.get("tags", {})
            coordinates = element.get("center", element)

            lat = coordinates.get("lat")
            lon = coordinates.get("lon")
            if lat is None or lon is None:
                continue

            name = tags.get("name") or tags.get("name:en")
            if not name:
                continue

            # Use the OSM element identity to avoid dropping nearby facilities
            # that happen to share rounded coordinates.
            facility_key = (element.get("type"), element.get("id"))
            if facility_key in seen_facilities:
                continue
            seen_facilities.add(facility_key)

            is_blood_bank = (
                tags.get("healthcare") == "blood_bank"
                or tags.get("amenity") == "blood_bank"
            )

            address_parts = [
                tags.get("addr:housenumber"),
                tags.get("addr:street"),
                tags.get("addr:suburb"),
                tags.get("addr:city")
            ]
            address = ", ".join(part for part in address_parts if part)

            facilities.append({
                "name": name,
                "type": "Blood Bank" if is_blood_bank else "Hospital",
                "latitude": lat,
                "longitude": lon,
                "phone": tags.get("phone") or tags.get("contact:phone"),
                "address": address or tags.get("addr:full"),
                "source": "OpenStreetMap"
            })

        print("Total facilities found:", len(facilities))
        return facilities

    except httpx.HTTPStatusError as error:
        print("OVERPASS HTTP ERROR:", error.response.status_code)
        print(error.response.text[:1000])
        raise

    except httpx.RequestError as error:
        print("OVERPASS NETWORK ERROR:", repr(error))
        raise
