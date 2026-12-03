"""Internet tools: search, weather and news (all network calls are faked)."""
import httpx
import pytest

from tools import internet
from tools.registry import execute_tool
from security.permissions import is_tool_allowed, requires_confirmation

RSS = b"""<?xml version="1.0"?><rss><channel>
<item><title>Rocket launch succeeds - The Hindu</title><source url="x">The Hindu</source>
  <link>https://news.example/1</link><pubDate>Thu, 03 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>Markets close higher - Reuters</title><source url="y">Reuters</source>
  <link>https://news.example/2</link><pubDate>bad date</pubDate></item>
<item><title>Third story</title><link>https://news.example/3</link></item>
</channel></rss>"""


class FakeResponse:
    def __init__(self, json=None, content=b""):
        self._json, self.content = json, content

    def json(self):
        return self._json


@pytest.fixture
def net(monkeypatch):
    calls = []

    def fake_get(url, **params):
        calls.append((url, params))
        if url == internet.GEOCODE_URL:
            if params["name"] == "Nowhere":
                return FakeResponse({"results": []})
            return FakeResponse({"results": [{"name": "Hyderabad", "admin1": "Telangana", "country": "India",
                                              "latitude": 17.38, "longitude": 78.46}]})
        if url == internet.FORECAST_URL:
            return FakeResponse({
                "current": {"temperature_2m": 23.7, "apparent_temperature": 25.9, "relative_humidity_2m": 74,
                            "weather_code": 1, "wind_speed_10m": 7.3, "precipitation": 0.0},
                "daily": {"time": ["2026-12-03"], "weather_code": [61], "temperature_2m_max": [28.9],
                          "temperature_2m_min": [20.6], "precipitation_probability_max": [41]}})
        return FakeResponse(content=RSS)

    monkeypatch.setattr(internet, "_get", fake_get)
    return calls


def test_internet_tools_run_without_confirmation():
    for name in ("web_search", "get_weather", "get_news"):
        assert is_tool_allowed(name) and not requires_confirmation(name)


def test_weather(net):
    r = execute_tool("get_weather", {"place": "Hyderabad"})
    assert r["ok"] and r["place"] == "Hyderabad, Telangana, India"
    assert r["now"]["conditions"] == "mainly clear" and r["now"]["temperature_c"] == 23.7
    assert r["forecast"][0] == {"date": "2026-12-03", "conditions": "light rain", "high_c": 28.9,
                                "low_c": 20.6, "chance_of_rain_percent": 41}


def test_weather_uses_home_location(net, monkeypatch):
    monkeypatch.setattr(internet.settings, "home_location", "", raising=False)
    assert "Which city" in execute_tool("get_weather", {})["message"]
    monkeypatch.setattr(internet.settings, "home_location", "Hyderabad")
    assert execute_tool("get_weather", {})["ok"]
    assert execute_tool("get_weather", {"place": "Nowhere"})["ok"] is False


def test_news_topics(net):
    r = execute_tool("get_news", {"limit": 2})
    assert r["ok"] and [h["title"] for h in r["headlines"]] == ["Rocket launch succeeds", "Markets close higher"]
    assert r["headlines"][0]["source"] == "The Hindu" and r["headlines"][1]["published"] == ""
    execute_tool("get_news", {"topic": "Sports"})
    assert net[-1][0].endswith("/headlines/section/topic/SPORTS")
    execute_tool("get_news", {"topic": "ISRO launch"})
    assert net[-1][0].endswith("/rss/search") and net[-1][1]["q"] == "ISRO launch"


def test_offline_is_explained(monkeypatch):
    def down(url, **params):
        raise httpx.ConnectError("no route")
    monkeypatch.setattr(internet, "_get", down)
    assert "internet connection" in execute_tool("get_weather", {"place": "Paris"})["message"]
    assert "internet connection" in execute_tool("get_news", {})["message"]


def test_web_search_results_and_retry(monkeypatch):
    attempts = []

    def flaky(query, n):
        attempts.append(query)
        if len(attempts) == 1:
            raise RuntimeError("engine refused")
        return [{"title": "T", "href": "https://a.example", "body": "snippet " * 100}]

    monkeypatch.setattr(internet, "_search", flaky)
    r = execute_tool("web_search", {"query": "latest Python release"})
    assert r["ok"] and len(attempts) == 2
    assert r["results"][0]["url"] == "https://a.example" and len(r["results"][0]["snippet"]) == 400


def test_web_search_nothing_found(monkeypatch):
    def none(query, n):
        raise RuntimeError("No results found.")
    monkeypatch.setattr(internet, "_search", none)
    assert "No search results" in execute_tool("web_search", {"query": "zzqx"})["message"]
