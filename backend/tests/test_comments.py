"""Commentaires d'équipe sur les versions : ajout, lecture, droits de suppression, renommage, suppression."""
import auth
from test_api import train_ok, upload


def test_comments_lifecycle(client):
    ds = upload(client)
    train_ok(client, ds, name="churn")
    train_ok(client, ds, name="churn")
    r = client.post("/models/churn/1/comments", json={"text": "  Bon sur les grandes entreprises  "})
    assert r.status_code == 201 and r.json()["text"] == "Bon sur les grandes entreprises"
    client.post("/models/churn/2/comments", json={"text": "À surveiller sur les PME"})
    assert [c["version"] for c in client.get("/models/churn/comments").json()] == [1, 2]
    assert len(client.get("/models/churn/comments", params={"version": 2}).json()) == 1
    assert client.post("/models/churn/1/comments", json={"text": "   "}).status_code == 400
    assert client.post("/models/churn/1/comments", json={"text": "x" * 2001}).status_code == 400
    assert client.post("/models/churn/9/comments", json={"text": "?"}).status_code == 404
    # renommage : les commentaires suivent ; suppression d'une version : les siens disparaissent
    client.patch("/models/churn", json={"new_name": "attrition"})
    assert len(client.get("/models/attrition/comments").json()) == 2
    assert client.delete("/models/attrition/2").status_code == 204
    left = client.get("/models/attrition/comments").json()
    assert [c["version"] for c in left] == [1]
    assert client.delete(f"/comments/{left[0]['id']}").status_code == 204
    assert client.delete(f"/comments/{left[0]['id']}").status_code == 404
    client.post("/models/attrition/1/comments", json={"text": "encore"})
    client.delete("/models/attrition")
    assert client.get("/models/attrition/comments").json() == []


def test_only_author_or_admin_deletes(client, monkeypatch):
    ds = upload(client)
    train_ok(client, ds, name="churn")
    monkeypatch.setenv("MLHUB_AUTH", "1")

    def key(name, role):
        return {"X-API-Key": auth.create_key(auth.create_user(name, role)["id"], "test")["key"]}
    a, b, adm = key("alice", "lecteur"), key("bob", "data_analyst"), key("chef", "admin")
    c = client.post("/models/churn/1/comments", json={"text": "de la part d'Alice"}, headers=a).json()
    assert c["username"] == "alice"
    assert client.delete(f"/comments/{c['id']}", headers=b).status_code == 403
    assert client.delete(f"/comments/{c['id']}", headers=a).status_code == 204
    c = client.post("/models/churn/1/comments", json={"text": "bis"}, headers=a).json()
    assert client.delete(f"/comments/{c['id']}", headers=adm).status_code == 204
