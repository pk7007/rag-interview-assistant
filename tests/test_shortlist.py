"""Exercise personal reviewer selections through the authenticated API."""

from fastapi.testclient import TestClient

from tests.test_api import _sign_in, _start, client, panel  # noqa: F401


def test_personal_shortlists(
    client: TestClient,  # noqa: F811
    panel: dict[str, str],  # noqa: F811
) -> None:
    other = _sign_in(client, "panel.ben")
    first, second = _start(client), _start(client)

    def update(headers: dict[str, str], sid: str, selected: bool) -> None:
        body = {"selected": selected}
        response = client.put(f"/shortlist/{sid}", headers=headers, json=body)
        assert response.status_code == 200
        assert response.json() == body
        assert response.headers["cache-control"] == "no-store"

    for sid in (first, second, first):
        update(panel, sid, True)
    response = client.get("/shortlist", headers=_sign_in(client, "panel.asha"))
    assert response.json() == [second, first]
    assert response.headers["cache-control"] == "no-store"
    assert client.get("/shortlist", headers=other).json() == []
    update(other, first, True)
    update(panel, first, False)
    update(panel, first, False)
    assert client.get("/shortlist", headers=panel).json() == [second]
    assert client.get("/shortlist", headers=other).json() == [first]


def test_shortlist_requires_authentication_and_valid_selection(
    client: TestClient,  # noqa: F811
    panel: dict[str, str],  # noqa: F811
) -> None:
    path = f"/shortlist/{_start(client)}"
    body = {"selected": True}
    assert client.get("/shortlist").status_code == 401
    assert client.put(path, json=body).status_code == 401
    assert client.put("/shortlist/missing", headers=panel, json=body).status_code == 404
    for invalid in ({"selected": 1}, {"selected": True, "panelist_id": 2}, {}):
        assert client.put(path, headers=panel, json=invalid).status_code == 422
    assert client.get("/shortlist", headers=panel).json() == []
