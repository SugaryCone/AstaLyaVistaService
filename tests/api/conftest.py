import pytest


@pytest.fixture
def stages(client):
    response = client.get("/api/v1/stages")
    assert response.status_code == 200, response.text
    return response.json()
