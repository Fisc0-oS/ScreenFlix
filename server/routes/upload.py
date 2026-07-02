import hashlib
import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..auth import require_api_key
from ..config import settings
from ..models import ChunkedUpload, Video, get_db
from ..services.transcoder import process_video

router = APIRouter(prefix="/api/upload", tags=["upload"])

CHUNK_SIZE = 1024 * 1024  # 1MB, so uploads never get fully buffered in RAM


def _safe_ext(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if not ext or len(ext) > 6 or not ext[1:].isalnum():
        return ".mp4"
    return ext


@router.post("")
async def upload_simple(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    title: str = Form(...),
    description: str = Form(""),
    tags: str = Form(""),
    db: Session = Depends(get_db),
    _: None = Depends(require_api_key),
):
    video_id = str(uuid.uuid4())
    ext = _safe_ext(file.filename or "upload.mp4")
    settings.originals_dir.mkdir(parents=True, exist_ok=True)
    dest = settings.originals_dir / f"{video_id}{ext}"

    size = 0
    md5 = hashlib.md5()
    with open(dest, "wb") as out:
        while True:
            chunk = await file.read(CHUNK_SIZE)
            if not chunk:
                break
            size += len(chunk)
            md5.update(chunk)
            out.write(chunk)

    video = Video(
        id=video_id,
        title=title,
        description=description,
        tags=tags,
        original_filename=Path(file.filename or dest.name).name,
        file_path=str(dest),
        file_size=size,
        checksum=md5.hexdigest(),
        status="processing",
    )
    db.add(video)
    db.commit()

    background_tasks.add_task(process_video, video_id)

    return {"id": video_id, "status": video.status}


class InitPayload(BaseModel):
    filename: str
    total_chunks: int
    total_size: int | None = None
    checksum: str | None = None
    title: str
    description: str = ""
    tags: str = ""


@router.post("/init")
async def init_upload(
    payload: InitPayload,
    db: Session = Depends(get_db),
    _: None = Depends(require_api_key),
):
    upload_id = str(uuid.uuid4())
    temp_dir = settings.uploads_tmp_dir / upload_id
    temp_dir.mkdir(parents=True, exist_ok=True)

    cu = ChunkedUpload(
        upload_id=upload_id,
        title=payload.title,
        description=payload.description,
        tags=payload.tags,
        original_filename=Path(payload.filename).name,
        total_chunks=payload.total_chunks,
        total_size=payload.total_size,
        checksum=payload.checksum,
        temp_dir=str(temp_dir),
        status="uploading",
    )
    db.add(cu)
    db.commit()
    return {"upload_id": upload_id}


@router.post("/chunk")
async def upload_chunk(
    upload_id: str = Form(...),
    chunk_index: int = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    _: None = Depends(require_api_key),
):
    cu = db.get(ChunkedUpload, upload_id)
    if not cu:
        raise HTTPException(404, "Unknown upload_id")
    if chunk_index < 0 or chunk_index >= cu.total_chunks:
        raise HTTPException(400, "chunk_index out of range")

    temp_dir = Path(cu.temp_dir)
    temp_dir.mkdir(parents=True, exist_ok=True)
    chunk_path = temp_dir / f"chunk_{chunk_index:06d}"
    tmp_path = chunk_path.with_suffix(".part")
    with open(tmp_path, "wb") as out:
        while True:
            data = await file.read(CHUNK_SIZE)
            if not data:
                break
            out.write(data)
    tmp_path.replace(chunk_path)

    return {"received": chunk_index}


def _received_indices(temp_dir: Path) -> list[int]:
    indices = []
    if not temp_dir.exists():
        return indices
    for p in temp_dir.glob("chunk_*"):
        if p.suffix == ".part":
            continue
        try:
            indices.append(int(p.name.split("_", 1)[1]))
        except (IndexError, ValueError):
            continue
    return sorted(indices)


@router.get("/{upload_id}/status")
async def upload_status(upload_id: str, db: Session = Depends(get_db)):
    cu = db.get(ChunkedUpload, upload_id)
    if not cu:
        raise HTTPException(404, "Unknown upload_id")
    return {
        "upload_id": upload_id,
        "total_chunks": cu.total_chunks,
        "received_chunks": _received_indices(Path(cu.temp_dir)),
        "status": cu.status,
    }


class FinalizePayload(BaseModel):
    upload_id: str
    checksum: str | None = None


@router.post("/finalize")
async def finalize_upload(
    payload: FinalizePayload,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    _: None = Depends(require_api_key),
):
    cu = db.get(ChunkedUpload, payload.upload_id)
    if not cu:
        raise HTTPException(404, "Unknown upload_id")

    temp_dir = Path(cu.temp_dir)
    received = _received_indices(temp_dir)
    if received != list(range(cu.total_chunks)):
        raise HTTPException(
            400,
            detail={
                "error": "missing_chunks",
                "received": received,
                "total_chunks": cu.total_chunks,
            },
        )

    expected_checksum = payload.checksum or cu.checksum
    video_id = str(uuid.uuid4())
    ext = _safe_ext(cu.original_filename)
    settings.originals_dir.mkdir(parents=True, exist_ok=True)
    dest = settings.originals_dir / f"{video_id}{ext}"

    md5 = hashlib.md5()
    size = 0
    with open(dest, "wb") as out:
        for i in range(cu.total_chunks):
            chunk_path = temp_dir / f"chunk_{i:06d}"
            with open(chunk_path, "rb") as cf:
                while True:
                    data = cf.read(CHUNK_SIZE)
                    if not data:
                        break
                    md5.update(data)
                    size += len(data)
                    out.write(data)

    digest = md5.hexdigest()
    if expected_checksum and expected_checksum.lower() != digest:
        dest.unlink(missing_ok=True)
        cu.status = "error"
        db.commit()
        raise HTTPException(400, "Checksum mismatch")

    video = Video(
        id=video_id,
        title=cu.title or Path(cu.original_filename).stem,
        description=cu.description or "",
        tags=cu.tags or "",
        original_filename=cu.original_filename,
        file_path=str(dest),
        file_size=size,
        checksum=digest,
        status="processing",
    )
    db.add(video)
    cu.status = "done"
    cu.video_id = video_id
    db.commit()

    shutil.rmtree(temp_dir, ignore_errors=True)
    db.delete(cu)
    db.commit()

    background_tasks.add_task(process_video, video_id)

    return {"id": video_id, "status": video.status}
