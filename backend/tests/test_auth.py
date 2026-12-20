from app.core.rate_limit import limiter


def setup_function():
    limiter.reset()


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["pgvector"] is True


def test_register_login_me(client, email):
    r = client.post("/api/v1/auth/register", json={"email": email, "name": "T", "password": "password123"})
    assert r.status_code == 201
    assert r.json()["user"]["role"] == "student"
    r = client.post("/api/v1/auth/login", json={"email": email, "password": "password123"})
    tok = r.json()["access_token"]
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {tok}"})
    assert me.status_code == 200 and me.json()["email"] == email


def test_wrong_password_and_duplicate(client, email):
    client.post("/api/v1/auth/register", json={"email": email, "name": "T", "password": "password123"})
    assert client.post("/api/v1/auth/register", json={"email": email, "name": "T", "password": "password123"}).status_code == 409
    assert client.post("/api/v1/auth/login", json={"email": email, "password": "nope-nope"}).status_code == 401


def test_me_requires_auth(client):
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me", headers={"Authorization": "Bearer junk"}).status_code == 401


def test_refresh_cookie_flow(client, email):
    client.post("/api/v1/auth/register", json={"email": email, "name": "T", "password": "password123"})
    r = client.post("/api/v1/auth/refresh")
    assert r.status_code == 200 and r.json()["access_token"]
