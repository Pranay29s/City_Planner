"""Runs the real API against PostgreSQL. Skipped when TEST_DATABASE_URL is not set."""
import json
import os

import pytest

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")


@pytest.fixture(scope="module")
def client():
    from fastapi.testclient import TestClient

    from planner import api, config
    config.DATABASE_URL = URL
    os.environ.pop("ANTHROPIC_API_KEY", None)
    with TestClient(api.app) as c:
        yield c


def events(text):
    return [(b.split("\n")[0][7:], json.loads(b.split("data: ")[1])) for b in text.strip().split("\n\n")]


def test_search_to_report_to_chat(client):
    place = client.post("/places/resolve", json={"query": "Chester Township"}).json()["matches"][0]
    report_id = client.post("/reports", json={"place_id": place["place_id"]}).json()["report_id"]
    steps = events(client.get(f"/reports/{report_id}/events").text)
    assert steps[-1] == ("end", {"status": "done"})
    assert {s[1].get("step") for s in steps[:-1]} == {"load", "forecast", "schools", "water", "roads", "safety", "housing", "rank", "write", "check", "save"}
    report = client.get(f"/reports/{report_id}").json()
    assert report["body"]["outlook"]["middle"]["population"] == 4046
    answer = events(client.post(f"/reports/{report_id}/chat", json={"question": "Do we need a new school?"}).text)
    assert "700" in answer[0][1]["text"] and answer[-1][0] == "end"
    assert [m["role"] for m in client.get(f"/reports/{report_id}/chat").json()["messages"]] == ["user", "assistant"]


def test_errors(client):
    assert client.post("/reports", json={"place_id": "chester-city-pa"}).status_code == 404
    assert client.get("/reports/00000000-0000-0000-0000-000000000000").status_code == 404
    assert client.post("/places/resolve", json={"query": ""}).status_code == 422


def test_chat_changes_the_plan_and_undo_restores_it(client):
    report_id = client.post("/reports", json={"place_id": "chester-township-pa"}).json()["report_id"]
    client.get(f"/reports/{report_id}/events")
    before = client.get(f"/reports/{report_id}").json()["body"]
    asked = events(client.post(f"/reports/{report_id}/chat", json={"question": "Should we replace the ambulances?"}).text)
    assert "changed" not in [name for name, _ in asked]
    told = events(client.post(f"/reports/{report_id}/chat", json={"question": "Replacing ambulances is not township responsibility"}).text)
    assert [name for name, _ in told] == ["changed", "token", "end"]
    body = client.get(f"/reports/{report_id}").json()["body"]
    assert "ambulances" not in [p["key"] for p in body["plan"]["projects"]]
    assert client.delete(f"/reports/{report_id}/changes/{body['changes'][0]['id']}").status_code == 204
    assert client.get(f"/reports/{report_id}").json()["body"] == before
