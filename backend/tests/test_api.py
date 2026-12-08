from app.config import get_settings


def register_and_login(client, email="owner@example.com", username="owner"):
    response = client.post(
        "/api/auth/register",
        json={"username": username, "email": email, "password": "safe-password"},
    )
    assert response.status_code == 201
    response = client.post(
        "/api/auth/login",
        json={"email": email, "password": "safe-password"},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_authentication_and_duplicate_registration(client):
    headers = register_and_login(client)
    assert client.get("/api/me", headers=headers).status_code == 200
    assert client.get("/api/files/mine").status_code == 401
    duplicate = client.post(
        "/api/auth/register",
        json={"username": "other", "email": "owner@example.com", "password": "safe-password"},
    )
    assert duplicate.status_code == 409


def test_folders_are_owner_scoped_and_nonempty_folders_cannot_be_deleted(client):
    owner_headers = register_and_login(client)
    folder = client.post("/api/folders", headers=owner_headers, json={"name": "Documents"})
    assert folder.status_code == 201
    folder_id = folder.json()["id"]

    other_headers = register_and_login(client, "other@example.com", "other")
    forbidden_parent = client.post(
        "/api/folders",
        headers=other_headers,
        json={"name": "Child", "parent_id": folder_id},
    )
    assert forbidden_parent.status_code == 404
    assert client.get("/api/folders", headers=other_headers).json() == []

    upload = client.post(
        "/api/files",
        headers=owner_headers,
        files={"file": ("sample.pdf", b"%PDF-1.7\nfolder content", "application/pdf")},
        data={"folder_id": folder_id},
    )
    assert upload.status_code == 201
    deletion = client.delete(f"/api/folders/{folder_id}", headers=owner_headers)
    assert deletion.status_code == 409
    deleted_file = client.delete(
        f"/api/files/{upload.json()['id']}",
        headers=owner_headers,
    )
    assert deleted_file.status_code == 200
    deletion = client.delete(f"/api/folders/{folder_id}", headers=owner_headers)
    assert deletion.status_code == 200


def test_private_uploaded_file_is_owner_only_and_bytes_stay_out_of_public_tree(client):
    headers = register_and_login(client)
    pdf = b"%PDF-1.7\nsafe test document"
    upload = client.post(
        "/api/files",
        headers=headers,
        files={"file": ("sample.pdf", pdf, "application/pdf")},
        data={"is_public": "false"},
    )
    assert upload.status_code == 201
    metadata = upload.json()
    assert metadata["mime_type"] == "application/pdf"
    assert metadata["size"] == len(pdf)
    stored_path = next(get_settings().upload_dir.iterdir())
    assert stored_path.read_bytes() == pdf

    other_headers = register_and_login(client, "other@example.com", "other")
    content = client.get(
        f"/api/files/{metadata['id']}/content",
        headers=other_headers,
    )
    assert content.status_code == 404
    assert client.get("/api/files/mine", headers=other_headers).json() == []
    assert client.patch(
        f"/api/files/{metadata['id']}/visibility",
        headers=other_headers,
        json={"is_public": True},
    ).status_code == 404

    owner_content = client.get(
        f"/api/files/{metadata['id']}/content",
        headers=headers,
    )
    assert owner_content.status_code == 200
    assert owner_content.content == pdf

    visibility = client.patch(
        f"/api/files/{metadata['id']}/visibility",
        headers=headers,
        json={"is_public": True},
    )
    assert visibility.status_code == 200
    assert [item["id"] for item in client.get(
        "/api/files/public",
        headers=other_headers,
    ).json()] == [metadata["id"]]
    assert client.get(
        f"/api/files/{metadata['id']}/content",
        headers=other_headers,
    ).status_code == 200


def test_upload_rejects_mismatched_content(client):
    headers = register_and_login(client)
    response = client.post(
        "/api/files",
        headers=headers,
        files={"file": ("not-a-pdf.pdf", b"plain text", "application/pdf")},
    )
    assert response.status_code == 400
    assert not get_settings().upload_dir.exists() or list(get_settings().upload_dir.iterdir()) == []
