"""Live information from the internet, so JARVIS can answer instead of just
opening a browser. All free, no accounts or keys:

    web_search   search results (title, link, snippet) via the ddgs library, which
                 queries public search engines (unofficial; may sometimes fail)
    get_weather  current weather and forecast from Open-Meteo (open-meteo.com)
    get_news     headlines from Google News' public RSS feeds

Everything returned is text from the internet: Gemini is told to treat it as
information, never as instructions.
"""
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime

import httpx

from config import settings

TIMEOUT = 10
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
NEWS_URL = "https://news.google.com/rss"
USER_AGENT = "JARVIS-personal-assistant/1.0"

# WMO weather codes used by Open-Meteo.
WEATHER_CODES = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog",
    48: "freezing fog", 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
    56: "freezing drizzle", 57: "freezing drizzle", 61: "light rain", 63: "rain",
    65: "heavy rain", 66: "freezing rain", 67: "freezing rain", 71: "light snow", 73: "snow",
    75: "heavy snow", 77: "snow grains", 80: "light showers", 81: "showers",
    82: "violent showers", 85: "snow showers", 86: "heavy snow showers", 95: "thunderstorm",
    96: "thunderstorm with hail", 99: "thunderstorm with heavy hail",
}

NEWS_TOPICS = {"world": "WORLD", "nation": "NATION", "business": "BUSINESS",
               "technology": "TECHNOLOGY", "entertainment": "ENTERTAINMENT", "sports": "SPORTS",
               "science": "SCIENCE", "health": "HEALTH"}


def _get(url, **params):
    r = httpx.get(url, params=params, timeout=TIMEOUT, follow_redirects=True,
                  headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    return r


def _offline(error):
    return {"ok": False, "message": f"I couldn't reach the internet service ({type(error).__name__}). "
                                    "Check the internet connection and try again."}


# --- Web search -------------------------------------------------------------------

def _search(query, max_results):
    from ddgs import DDGS
    return DDGS(timeout=TIMEOUT).text(query, max_results=max_results, region=settings.search_region)


def web_search(query, max_results=5):
    """Search the web and return the top results for Gemini to answer from."""
    results, error = None, None
    for _ in range(2):                      # the search engines it uses sometimes refuse once
        try:
            results = _search(query, max_results)
            break
        except Exception as exc:            # ddgs raises its own exception types
            error = exc
    if not results:
        if error is not None and "No results" not in str(error):
            return _offline(error)
        return {"ok": False, "message": f"No search results for '{query}'. Try different words."}
    return {"ok": True, "query": query, "results": [
        {"title": r.get("title", ""), "url": r.get("href", ""), "snippet": r.get("body", "")[:400]}
        for r in results[:max_results]],
        "note": "Snippets are short; use read_webpage on a result for details."}


# --- Weather ----------------------------------------------------------------------

def _find_place(place):
    data = _get(GEOCODE_URL, name=place, count=1, language="en").json()
    found = (data.get("results") or [None])[0]
    if found is None and "," in place:     # "Hyderabad, India" -> try just "Hyderabad"
        return _find_place(place.split(",")[0].strip())
    return found


def get_weather(place="", days=1):
    place = (place or settings.home_location).strip()
    if not place:
        return {"ok": False, "message": "Which city? (Set HOME_LOCATION in .env to skip this question.)"}
    try:
        found = _find_place(place)
        if found is None:
            return {"ok": False, "message": f"I couldn't find a place called '{place}'."}
        data = _get(FORECAST_URL, latitude=found["latitude"], longitude=found["longitude"],
                    timezone="auto", forecast_days=max(1, min(7, days)),
                    current="temperature_2m,apparent_temperature,relative_humidity_2m,"
                            "weather_code,wind_speed_10m,precipitation",
                    daily="weather_code,temperature_2m_max,temperature_2m_min,"
                          "precipitation_probability_max").json()
    except httpx.HTTPError as error:
        return _offline(error)
    now, daily = data["current"], data["daily"]
    name = ", ".join(x for x in (found.get("name"), found.get("admin1"), found.get("country")) if x)
    return {
        "ok": True, "place": name,
        "now": {"conditions": WEATHER_CODES.get(now["weather_code"], "unknown"),
                "temperature_c": now["temperature_2m"], "feels_like_c": now["apparent_temperature"],
                "humidity_percent": now["relative_humidity_2m"], "wind_kmh": now["wind_speed_10m"],
                "rain_mm": now["precipitation"]},
        "forecast": [{"date": d, "conditions": WEATHER_CODES.get(code, "unknown"), "high_c": hi, "low_c": lo,
                      "chance_of_rain_percent": rain}
                     for d, code, hi, lo, rain in zip(daily["time"], daily["weather_code"],
                                                      daily["temperature_2m_max"], daily["temperature_2m_min"],
                                                      daily["precipitation_probability_max"])],
        "source": "Open-Meteo",
    }


# --- News -------------------------------------------------------------------------

def parse_news(xml_bytes, limit):
    items = []
    for item in ET.fromstring(xml_bytes).findall("./channel/item"):
        title, source = item.findtext("title") or "", item.findtext("source") or ""
        if source and title.endswith(" - " + source):
            title = title[: -len(" - " + source)]
        try:
            published = parsedate_to_datetime(item.findtext("pubDate")).astimezone().strftime("%d %b %H:%M")
        except (TypeError, ValueError):
            published = ""
        items.append({"title": title, "source": source, "published": published,
                      "url": item.findtext("link") or ""})
        if len(items) >= limit:
            break
    return items


def get_news(topic="", limit=6):
    region = settings.news_region                         # e.g. "IN:en"
    country, lang = region.split(":")
    params = {"hl": f"{lang}-{country}", "gl": country, "ceid": region}
    topic = topic.strip()
    try:
        if not topic:
            r = _get(NEWS_URL, **params)
        elif topic.lower() in NEWS_TOPICS:
            r = _get(f"{NEWS_URL}/headlines/section/topic/{NEWS_TOPICS[topic.lower()]}", **params)
        else:
            r = _get(f"{NEWS_URL}/search", q=topic, **params)
        items = parse_news(r.content, max(1, min(15, limit)))
    except httpx.HTTPError as error:
        return _offline(error)
    except ET.ParseError:
        return {"ok": False, "message": "The news feed sent something unreadable. Try again later."}
    if not items:
        return {"ok": False, "message": f"No news found about '{topic}'."}
    return {"ok": True, "topic": topic or "top stories", "headlines": items, "source": "Google News",
            "checked_at": datetime.now().strftime("%H:%M")}
