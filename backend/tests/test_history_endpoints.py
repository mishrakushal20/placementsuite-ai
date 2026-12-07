"""Tests for the read-only history endpoints used by the dashboard."""

from tests.conftest import register_and_login, seed_questions, start_interview


def test_profile_returns_name(client):
    auth = register_and_login(client, "name@example.com", name="Asha Rao")
    res = client.get("/profile", headers={"Authorization": auth})
    assert res.status_code == 200
    assert res.json()["name"] == "Asha Rao"


def test_sessions_list_and_detail_are_scoped_to_owner(client, db_session):
    seed_questions(db_session, role="backend", difficulty="easy")
    alice = register_and_login(client, "alice@example.com")
    bob = register_and_login(client, "bob@example.com")

    started = start_interview(client, alice)
    assert started.status_code == 200
    session_id = started.json()["session_id"]

    listed = client.get("/interview/sessions", headers={"Authorization": alice}).json()
    assert [s["session_id"] for s in listed["sessions"]] == [session_id]
    assert listed["sessions"][0]["average_score"] is None  # nothing answered yet

    detail = client.get(f"/interview/session/{session_id}", headers={"Authorization": alice})
    assert detail.status_code == 200
    assert len(detail.json()["questions"]) == 1

    # Another user sees neither the list entry nor the detail.
    assert client.get("/interview/sessions", headers={"Authorization": bob}).json()["sessions"] == []
    assert client.get(f"/interview/session/{session_id}", headers={"Authorization": bob}).status_code == 404


def test_history_endpoints_require_auth(client):
    assert client.get("/interview/sessions").status_code in (401, 403)
    assert client.get("/interview/session/1").status_code in (401, 403)
