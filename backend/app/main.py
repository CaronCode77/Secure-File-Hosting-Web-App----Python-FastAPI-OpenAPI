from pathlib import Path
from uuid import UUID, uuid4

import filetype
from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import Folder, StoredFile, User
from app.schemas import (
    ErrorResponse,
    FileResponse as FileSchema,
    FolderCreate,
    FolderResponse,
    LoginRequest,
    LoginResponse,
    MessageResponse,
    RegisterRequest,
    UserResponse,
    VisibilityUpdate,
)
from app.security import create_access_token, get_current_user, hash_password, verify_password

MAX_FILE_SIZE = 20 * 1024 * 1024
ERROR_RESPONSES = {
    code: {"model": ErrorResponse, "description": description}
    for code, description in {
        400: "Invalid request",
        401: "Authentication required",
        404: "Resource not found",
        409: "Resource conflict",
        413: "Upload too large",
    }.items()
}
ALLOWED_TYPES = {
    ".pdf": "application/pdf",
    ".mp4": "video/mp4",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}

app = FastAPI(
    title="Secure File Hosting API",
    description="User accounts, owner-managed folders, and controlled file storage.",
    version="1.0.0",
    telemetry={"logs": False},
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def error_responses(*codes: int) -> dict[int, dict[str, object]]:
    return {code: ERROR_RESPONSES[code] for code in codes}


def get_owned_folder(db: Session, folder_id: UUID, owner_id: UUID) -> Folder:
    folder = db.scalar(
        select(Folder).where(Folder.id == folder_id, Folder.owner_id == owner_id)
    )
    if folder is None:
        raise HTTPException(status_code=404, detail="Folder not found.")
    return folder


def get_storage_path(storage_key: str) -> Path:
    upload_dir = get_settings().upload_dir.resolve()
    path = (upload_dir / storage_key).resolve()
    if path.parent != upload_dir:
        raise HTTPException(status_code=404, detail="File not found.")
    return path


@app.get("/api/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post(
    "/api/auth/register",
    response_model=MessageResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["auth"],
    responses=error_responses(400, 409),
)
def register(payload: RegisterRequest, db: Session = Depends(get_db)) -> MessageResponse:
    email = str(payload.email).strip().lower()
    username = payload.username.strip()
    if not username:
        raise HTTPException(status_code=400, detail="Username cannot be blank.")
    user = User(username=username, email=email, password_hash=hash_password(payload.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="The email is already registered.") from None
    return MessageResponse(message="Registration successful. You can now log in.")


@app.post(
    "/api/auth/login",
    response_model=LoginResponse,
    tags=["auth"],
    responses=error_responses(401),
)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> LoginResponse:
    email = str(payload.email).strip().lower()
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    return LoginResponse(access_token=create_access_token(user), user=user)


@app.get(
    "/api/me",
    response_model=UserResponse,
    tags=["auth"],
    responses=error_responses(401),
)
def current_user(user: User = Depends(get_current_user)) -> User:
    return user


@app.get(
    "/api/folders",
    response_model=list[FolderResponse],
    tags=["folders"],
    responses=error_responses(401),
)
def list_folders(
    db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> list[Folder]:
    return list(
        db.scalars(
            select(Folder)
            .where(Folder.owner_id == user.id)
            .order_by(Folder.name, Folder.created_at)
        )
    )


@app.post(
    "/api/folders",
    response_model=FolderResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["folders"],
    responses=error_responses(400, 401, 404),
)
def create_folder(
    payload: FolderCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Folder:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Folder name cannot be blank.")
    if payload.parent_id is not None:
        get_owned_folder(db, payload.parent_id, user.id)
    folder = Folder(name=name, parent_id=payload.parent_id, owner_id=user.id)
    db.add(folder)
    db.commit()
    db.refresh(folder)
    return folder


@app.delete(
    "/api/folders/{folder_id}",
    response_model=MessageResponse,
    tags=["folders"],
    responses=error_responses(401, 404, 409),
)
def delete_folder(
    folder_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MessageResponse:
    folder = get_owned_folder(db, folder_id, user.id)
    has_children = db.scalar(
        select(func.count()).select_from(Folder).where(Folder.parent_id == folder.id)
    )
    has_files = db.scalar(
        select(func.count()).select_from(StoredFile).where(StoredFile.folder_id == folder.id)
    )
    if has_children or has_files:
        raise HTTPException(status_code=409, detail="Move or delete folder contents first.")
    db.delete(folder)
    db.commit()
    return MessageResponse(message="Folder deleted.")


def file_response(file: StoredFile, owner_name: str | None = None) -> FileSchema:
    return FileSchema(
        id=file.id,
        filename=file.filename,
        size=file.size,
        mime_type=file.mime_type,
        folder_id=file.folder_id,
        is_public=file.is_public,
        uploaded_at=file.uploaded_at,
        owner_name=owner_name,
    )


@app.get(
    "/api/files/public",
    response_model=list[FileSchema],
    tags=["files"],
    responses=error_responses(401),
)
def public_files(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    rows = db.execute(
        select(StoredFile, User.username)
        .join(User, StoredFile.owner_id == User.id)
        .where(StoredFile.is_public.is_(True))
        .order_by(StoredFile.uploaded_at.desc())
    ).all()
    return [file_response(file, owner_name) for file, owner_name in rows]


@app.get(
    "/api/files/mine",
    response_model=list[FileSchema],
    tags=["files"],
    responses=error_responses(401),
)
def my_files(
    db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> list[FileSchema]:
    files = db.scalars(
        select(StoredFile)
        .where(StoredFile.owner_id == user.id)
        .order_by(StoredFile.uploaded_at.desc())
    )
    return [file_response(file) for file in files]


@app.post(
    "/api/files",
    response_model=FileSchema,
    status_code=status.HTTP_201_CREATED,
    tags=["files"],
    responses=error_responses(400, 401, 404, 413),
)
def upload_file(
    file: UploadFile = File(...),
    is_public: bool = Form(False),
    folder_id: UUID | None = Form(None),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FileSchema:
    filename = (file.filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    extension = Path(filename).suffix.lower()
    expected_mime = ALLOWED_TYPES.get(extension)
    if not filename or len(filename) > 255 or expected_mime is None:
        raise HTTPException(status_code=400, detail="Unsupported file type.")
    if folder_id is not None:
        get_owned_folder(db, folder_id, user.id)

    storage_key = f"{uuid4()}{extension}"
    destination = get_storage_path(storage_key)
    destination.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    signature = bytearray()
    try:
        with destination.open("xb") as output:
            while chunk := file.file.read(64 * 1024):
                size += len(chunk)
                if size > MAX_FILE_SIZE:
                    raise HTTPException(status_code=413, detail="Maximum upload size is 20 MB.")
                if len(signature) < 261:
                    signature.extend(chunk[: 261 - len(signature)])
                output.write(chunk)
        detected = filetype.guess(bytes(signature))
        declared_type = file.content_type
        if (
            detected is None
            or detected.mime != expected_mime
            or (
                declared_type
                and declared_type != "application/octet-stream"
                and declared_type != detected.mime
            )
        ):
            raise HTTPException(status_code=400, detail="File content does not match its type.")

        stored_file = StoredFile(
            filename=filename,
            size=size,
            mime_type=detected.mime,
            storage_key=storage_key,
            is_public=is_public,
            owner_id=user.id,
            folder_id=folder_id,
        )
        db.add(stored_file)
        db.commit()
        db.refresh(stored_file)
        return file_response(stored_file)
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    finally:
        file.file.close()


@app.get(
    "/api/files/{file_id}/content",
    tags=["files"],
    responses=error_responses(401, 404),
)
def file_content(
    file_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FileResponse:
    stored_file = db.scalar(
        select(StoredFile).where(
            StoredFile.id == file_id,
            (StoredFile.is_public.is_(True)) | (StoredFile.owner_id == user.id),
        )
    )
    if stored_file is None:
        raise HTTPException(status_code=404, detail="File not found.")
    path = get_storage_path(stored_file.storage_key)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="File not found.")
    return FileResponse(
        path,
        media_type=stored_file.mime_type,
        filename=stored_file.filename,
        headers={"X-Content-Type-Options": "nosniff"},
    )


@app.patch(
    "/api/files/{file_id}/visibility",
    response_model=FileSchema,
    tags=["files"],
    responses=error_responses(401, 404),
)
def update_visibility(
    file_id: UUID,
    payload: VisibilityUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> FileSchema:
    stored_file = db.scalar(
        select(StoredFile).where(StoredFile.id == file_id, StoredFile.owner_id == user.id)
    )
    if stored_file is None:
        raise HTTPException(status_code=404, detail="File not found or not yours.")
    stored_file.is_public = payload.is_public
    db.commit()
    db.refresh(stored_file)
    return file_response(stored_file)


@app.delete(
    "/api/files/{file_id}",
    response_model=MessageResponse,
    tags=["files"],
    responses=error_responses(401, 404),
)
def delete_file(
    file_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MessageResponse:
    stored_file = db.scalar(
        select(StoredFile).where(StoredFile.id == file_id, StoredFile.owner_id == user.id)
    )
    if stored_file is None:
        raise HTTPException(status_code=404, detail="File not found or not yours.")
    path = get_storage_path(stored_file.storage_key)
    path.unlink(missing_ok=True)
    db.delete(stored_file)
    db.commit()
    return MessageResponse(message="File deleted.")
