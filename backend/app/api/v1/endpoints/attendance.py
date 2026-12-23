import mimetypes
import os
import uuid
from datetime import date, datetime, time, timedelta
from math import sqrt
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, desc, func, or_
from sqlalchemy.orm import Session, joinedload

from app.core.deps import get_current_user, require_roles
from app.utils.permission_deps import require_module_access, route_rule
from app.db.base import get_db
from app.models.attendance import (
    AttendanceEvent,
    AttendanceEventType,
    AttendanceFaceSample,
    AttendanceFaceStatus,
    AttendanceProfile,
    AttendanceSource,
    AttendanceVerificationStatus,
)
from app.models.facility import Facility
from app.models.user import User, UserRole
from app.models.user_facility import UserFacility
from app.schemas.attendance import (
    AttendanceEventCreate,
    AttendanceEventListResponse,
    AttendanceEventResponse,
    AttendanceProfileCreate,
    AttendanceProfileListResponse,
    AttendanceProfileResponse,
    AttendanceProfileUpdate,
    AttendanceSummaryResponse,
)
from app.utils.facility_access import get_user_facility_ids, is_facility_scoped_user, require_facility_access
from app.utils.logging import log_activity
from app.utils.permissions import has_module_permission
from app.utils.upload_security import protected_upload_path
from app.utils import face_engine
from app.utils.geocode import schedule_attendance_place
from app.utils.attendance_rules import (
    DEFAULT_EVENT_TIMEZONE, known_timezone, local_date_of, utc_from_local, zone_disagrees_with_location,
)
from app.core.config import settings


router = APIRouter()

# A person's own attendance (the My Attendance page): allowed by the
# "my-attendance" row of the permission matrix, which every staff role has by
# default. View is enough for every method, as checking in and disputing one's
# own record is part of using the page; a person whose My Attendance is turned
# off or locked is refused.
require_my_attendance = require_module_access("my-attendance", rules=[route_rule(("my-attendance", "view"))])

ATTENDANCE_UPLOAD_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "..",
    "..",
    "..",
    "..",
    "uploads",
    "attendance_faces",
)
ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_IMAGE_SIZE = 5 * 1024 * 1024

get_attendance_manager = require_module_access("attendance")


class FaceRecognitionRequest(BaseModel):
    event_type: str = AttendanceEventType.CHECK_IN.value
    facility_id: Optional[int] = None
    device_label: Optional[str] = "Smart Attendance Camera"


class FaceBox(BaseModel):
    x: int
    y: int
    width: int
    height: int
    confidence: float


def _enum_value(enum_cls, value: str, field: str):
    try:
        return enum_cls(value)
    except ValueError:
        allowed = ", ".join(item.value for item in enum_cls)
        raise HTTPException(status_code=400, detail=f"Invalid {field}. Allowed values: {allowed}")


def _profile_query(db: Session):
    return db.query(AttendanceProfile).options(
        joinedload(AttendanceProfile.user),
        joinedload(AttendanceProfile.facility),
    )


def _event_query(db: Session):
    return db.query(AttendanceEvent).options(
        joinedload(AttendanceEvent.user),
        joinedload(AttendanceEvent.facility),
    )


def _event_payload(event: AttendanceEvent) -> dict[str, Any]:
    return {
        "id": event.id,
        "user_id": event.user_id,
        "profile_id": event.profile_id,
        "facility_id": event.facility_id,
        "event_type": event.event_type.value if hasattr(event.event_type, "value") else event.event_type,
        "event_time": event.event_time,
        "timezone": event.timezone,
        "source": event.source.value if hasattr(event.source, "value") else event.source,
        "verification_status": event.verification_status.value if hasattr(event.verification_status, "value") else event.verification_status,
        "confidence": event.confidence,
        "remark": event.remark,
        "device_label": event.device_label,
        "image_url": event.image_url,
        "latitude": event.latitude,
        "longitude": event.longitude,
        "location_accuracy_m": event.location_accuracy_m,
        "location_place": event.location_place,
        "location_problem": event.location_problem,
        "employee_note": event.employee_note,
        "original_event_time": event.original_event_time,
        "reviewed_at": event.reviewed_at,
        "break_minutes": event.break_minutes,
        "miles": event.miles,
        "miles_requested": event.miles_requested,
        "created_by_id": event.created_by_id,
        "created_at": event.created_at,
        "user": {
            "id": event.user.id,
            "full_name": event.user.full_name,
            "username": event.user.username,
            "email": event.user.email,
            "role": event.user.role.value if hasattr(event.user.role, "value") else event.user.role,
            "avatar_url": event.user.avatar_url,
        } if event.user else None,
        "facility": {
            "id": event.facility.id,
            "name": event.facility.name,
        } if event.facility else None,
    }


def _scope_user_query(db: Session, current_user: User):
    query = db.query(User).filter(User.is_active == True)  # noqa: E712
    if current_user.role == UserRole.EMPLOYEE:
        return query.filter(User.id == current_user.id)
    if is_facility_scoped_user(current_user):
        facility_ids = get_user_facility_ids(db, current_user)
        if not facility_ids:
            return query.filter(False)
        return query.filter(or_(User.facility_id.in_(facility_ids), User.user_facilities.any(UserFacility.facility_id.in_(facility_ids))))
    return query


def _apply_facility_scope(query, facility_column, db: Session, current_user: User):
    if is_facility_scoped_user(current_user):
        facility_ids = get_user_facility_ids(db, current_user)
        if not facility_ids:
            return query.filter(False)
        return query.filter(facility_column.in_(facility_ids))
    if current_user.role == UserRole.EMPLOYEE:
        return query.filter(AttendanceEvent.user_id == current_user.id)
    return query


def _get_or_create_profile(db: Session, user: User, facility_id: Optional[int] = None) -> AttendanceProfile:
    profile = db.query(AttendanceProfile).filter(AttendanceProfile.user_id == user.id).first()
    if profile:
        return profile
    profile = AttendanceProfile(
        user_id=user.id,
        facility_id=facility_id or user.facility_id,
        employee_code=str(user.id),
    )
    db.add(profile)
    db.flush()
    return profile


def _save_upload(file: UploadFile, prefix: str) -> str:
    if file.content_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(status_code=400, detail="Image must be JPEG, PNG, or WebP")
    content = file.file.read()
    if len(content) > MAX_IMAGE_SIZE:
        raise HTTPException(status_code=400, detail="Image must be 5MB or smaller")

    os.makedirs(ATTENDANCE_UPLOAD_DIR, exist_ok=True)
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
        ext = ".jpg"
    stored_name = f"{prefix}_{uuid.uuid4().hex}{ext}"
    file_path = os.path.join(ATTENDANCE_UPLOAD_DIR, stored_name)
    with open(file_path, "wb") as f:
        f.write(content)
    return f"/uploads/attendance_faces/{stored_name}"


def _stored_upload_path(image_url: str) -> str:
    uploads_root = os.path.dirname(ATTENDANCE_UPLOAD_DIR)
    relative_path = image_url.split("/uploads/", 1)[-1] if "/uploads/" in image_url else image_url.lstrip("/")
    return os.path.join(uploads_root, relative_path.replace("/", os.sep))


def _load_cv2():
    try:
        import cv2
    except Exception:
        raise HTTPException(status_code=503, detail="Face recognition engine is unavailable. OpenCV is not installed.")
    return cv2


def _decode_image_bytes(content: bytes):
    cv2 = _load_cv2()
    try:
        import numpy as np
    except Exception:
        raise HTTPException(status_code=503, detail="Face recognition engine is unavailable. NumPy is not installed.")
    arr = np.frombuffer(content, dtype=np.uint8)
    image = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if image is None:
        raise HTTPException(status_code=400, detail="Uploaded image could not be read")
    return image


def _read_upload_image(file: UploadFile):
    if file.content_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(status_code=400, detail="Image must be JPEG, PNG, or WebP")
    content = file.file.read()
    if len(content) > MAX_IMAGE_SIZE:
        raise HTTPException(status_code=400, detail="Image must be 5MB or smaller")
    return _decode_image_bytes(content), content


def _load_stored_image(image_url: str):
    cv2 = _load_cv2()
    image_path = _stored_upload_path(image_url)
    if not os.path.exists(image_path):
        return None
    image = cv2.imread(image_path)
    return image


def _detect_faces(image) -> list[face_engine.DetectedFace]:
    try:
        return face_engine.detect(image)
    except face_engine.FaceEngineUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"Face recognition engine is unavailable: {exc}")


def _detect_face_regions(image) -> list[dict[str, Any]]:
    return [face.as_region() for face in _detect_faces(image)]


def _embedding_for(image, face: face_engine.DetectedFace) -> list[float]:
    try:
        return face_engine.embed(image, face)
    except face_engine.FaceEngineUnavailable as exc:
        raise HTTPException(status_code=503, detail=f"Face recognition engine is unavailable: {exc}")


def _sample_quality_issue(image, face: face_engine.DetectedFace) -> Optional[str]:
    """Return a rejection reason for a poor enrollment sample, or None if acceptable."""
    if face.score < settings.FACE_MIN_DETECTOR_SCORE:
        return "face is unclear or not front-facing"
    if min(face.width, face.height) < settings.FACE_MIN_FACE_PIXELS:
        return "face is too small in the frame"
    if face_engine.sharpness(image, face) < settings.FACE_MIN_ENROLL_SHARPNESS:
        return "image is too blurry"
    return None


def _extract_embedding(
    image,
) -> tuple[Optional[list[float]], Optional[dict[str, Any]], list[dict[str, Any]], Optional[face_engine.DetectedFace]]:
    faces = _detect_faces(image)
    if not faces:
        return None, None, [], None
    top = faces[0]
    return _embedding_for(image, top), top.as_region(), [face.as_region() for face in faces], top


def _mean_embedding(embeddings: list[list[float]]) -> list[float]:
    if not embeddings:
        return []
    length = len(embeddings[0])
    values = [sum(embedding[index] for embedding in embeddings) / len(embeddings) for index in range(length)]
    norm = sqrt(sum(value * value for value in values)) or 1.0
    return [round(float(value / norm), 6) for value in values]


def _cosine_similarity(first: list[float], second: list[float]) -> float:
    if not first or not second or len(first) != len(second):
        return 0.0
    return round(float(sum(a * b for a, b in zip(first, second))), 4)


def _evaluate_face_sample(image_url: str) -> tuple[Optional[float], bool, bool, Optional[list[float]]]:
    """Return quality score, face-found flag, whether validation ran, and embedding."""
    try:
        image = _load_stored_image(image_url)
    except HTTPException:
        return None, False, False, None
    if image is None:
        return None, False, True, None

    embedding, face, _faces, _top = _extract_embedding(image)
    if not face:
        return 0.0, False, True, None
    return face["confidence"], True, True, embedding


def _profile_candidates(db: Session, current_user: User, facility_id: Optional[int] = None):
    query = _profile_query(db).filter(AttendanceProfile.face_embedding.isnot(None))
    if facility_id:
        require_facility_access(db, current_user, facility_id)
        query = query.filter(AttendanceProfile.facility_id == facility_id)
    elif is_facility_scoped_user(current_user):
        facility_ids = get_user_facility_ids(db, current_user)
        if not facility_ids:
            return []
        query = query.filter(AttendanceProfile.facility_id.in_(facility_ids))
    elif current_user.role == UserRole.EMPLOYEE:
        query = query.filter(AttendanceProfile.user_id == current_user.id)
    return query.all()


def _best_face_match(db: Session, current_user: User, embedding: list[float], facility_id: Optional[int] = None):
    """Match against the closest enrolled sample (not an averaged centroid).

    Comparing to each stored sample and taking the maximum cosine similarity is
    far more robust to pose/lighting than matching a single mean embedding.
    """
    best_profile = None
    best_score = 0.0
    for profile in _profile_candidates(db, current_user, facility_id):
        references = [sample.embedding for sample in profile.face_samples if sample.embedding]
        if profile.face_embedding:
            references.append(profile.face_embedding)
        for reference in references:
            score = face_engine.similarity(embedding, reference)
            if score > best_score:
                best_score = score
                best_profile = profile
    return best_profile, best_score


@router.get("/profiles", response_model=AttendanceProfileListResponse)
def read_profiles(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_attendance_manager),
    search: Optional[str] = Query(None),
    facility_id: Optional[int] = Query(None),
    # Only people who can actually be marked by the system. The attendance
    # grid is a register, and listing someone who has no way to be recorded
    # puts an unexplainable empty row next to their name every single day.
    enrolled_only: bool = Query(False),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
) -> Any:
    # _scope_user_query already restricts this to active users.
    user_query = _scope_user_query(db, current_user)
    if enrolled_only:
        enrolled_user_ids = db.query(AttendanceProfile.user_id).filter(
            AttendanceProfile.face_status != AttendanceFaceStatus.NOT_ENROLLED
        )
        user_query = user_query.filter(User.id.in_(enrolled_user_ids))
    if search:
        like = f"%{search}%"
        user_query = user_query.filter(or_(User.full_name.ilike(like), User.email.ilike(like), User.username.ilike(like)))
    if facility_id:
        require_facility_access(db, current_user, facility_id)
        user_query = user_query.filter(User.facility_id == facility_id)

    total = user_query.count()
    users = user_query.order_by(User.full_name.asc()).offset(skip).limit(limit).all()
    profiles_by_user_id = {
        profile.user_id: profile
        for profile in _profile_query(db).filter(AttendanceProfile.user_id.in_([user.id for user in users] or [0])).all()
    }

    items = []
    for user in users:
        profile = profiles_by_user_id.get(user.id)
        if not profile:
            profile = AttendanceProfile(
                id=0,
                user_id=user.id,
                facility_id=user.facility_id,
                employee_code=str(user.id),
                face_status=AttendanceFaceStatus.NOT_ENROLLED,
                face_samples_count=0,
                created_at=user.created_at,
                updated_at=user.updated_at,
            )
            profile.user = user
            profile.facility = user.facility
        items.append(profile)
    return {"items": items, "total": total}


@router.post("/profiles", response_model=AttendanceProfileResponse)
def create_profile(
    profile_in: AttendanceProfileCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_attendance_manager),
) -> Any:
    user = db.query(User).filter(User.id == profile_in.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    require_facility_access(db, current_user, profile_in.facility_id or user.facility_id)

    existing = db.query(AttendanceProfile).filter(AttendanceProfile.user_id == user.id).first()
    if existing:
        raise HTTPException(status_code=400, detail="Attendance profile already exists")

    profile = AttendanceProfile(**profile_in.model_dump())
    db.add(profile)
    db.flush()
    log_activity(db, "attendance_profiles", profile.id, "ATTENDANCE_PROFILE_CREATED", current_user, profile_in.model_dump())
    db.commit()
    return _profile_query(db).filter(AttendanceProfile.id == profile.id).first()


@router.put("/profiles/{profile_id}", response_model=AttendanceProfileResponse)
def update_profile(
    profile_id: int,
    profile_in: AttendanceProfileUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_attendance_manager),
) -> Any:
    profile = _profile_query(db).filter(AttendanceProfile.id == profile_id).first()
    if not profile:
        raise HTTPException(status_code=404, detail="Attendance profile not found")
    require_facility_access(db, current_user, profile.facility_id)

    update_data = profile_in.model_dump(exclude_unset=True)
    if "face_status" in update_data and update_data["face_status"]:
        update_data["face_status"] = _enum_value(AttendanceFaceStatus, update_data["face_status"], "face_status")
    for field, value in update_data.items():
        setattr(profile, field, value)
    profile.updated_at = datetime.utcnow()

    log_activity(db, "attendance_profiles", profile.id, "ATTENDANCE_PROFILE_UPDATED", current_user, update_data)
    db.commit()
    db.refresh(profile)
    return profile


@router.post("/profiles/{profile_id}/face-samples", response_model=AttendanceProfileResponse)
def upload_face_sample(
    profile_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_attendance_manager),
) -> Any:
    profile = _profile_query(db).filter(AttendanceProfile.id == profile_id).first()
    if not profile:
        raise HTTPException(status_code=404, detail="Attendance profile not found")
    require_facility_access(db, current_user, profile.facility_id)

    # Enrollment quality gate — reject unusable samples up front so training only
    # ever learns from clean, single-face, sharp, front-facing captures.
    image, content = _read_upload_image(file)
    faces = _detect_faces(image)
    if not faces:
        raise HTTPException(status_code=400, detail="No clear, front-facing face was detected. Please retake the photo.")
    if len(faces) > 1:
        raise HTTPException(status_code=400, detail="Multiple faces detected. Capture one person at a time.")
    quality_issue = _sample_quality_issue(image, faces[0])
    if quality_issue:
        raise HTTPException(status_code=400, detail=f"Sample rejected: {quality_issue}. Please retake the photo.")

    os.makedirs(ATTENDANCE_UPLOAD_DIR, exist_ok=True)
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in {".jpg", ".jpeg", ".png", ".webp"}:
        ext = ".jpg"
    stored_name = f"profile_{profile.id}_{uuid.uuid4().hex}{ext}"
    file_path = os.path.join(ATTENDANCE_UPLOAD_DIR, stored_name)
    with open(file_path, "wb") as f:
        f.write(content)
    image_url = f"/uploads/attendance_faces/{stored_name}"
    sample = AttendanceFaceSample(profile_id=profile.id, image_url=image_url, captured_by_id=current_user.id)
    db.add(sample)
    profile.face_samples_count = (profile.face_samples_count or 0) + 1
    profile.face_status = AttendanceFaceStatus.ENROLLED
    profile.updated_at = datetime.utcnow()
    log_activity(db, "attendance_profiles", profile.id, "ATTENDANCE_FACE_SAMPLE_ADDED", current_user, {"image_url": image_url})
    db.commit()
    return _profile_query(db).filter(AttendanceProfile.id == profile.id).first()


@router.post("/profiles/{profile_id}/train", response_model=AttendanceProfileResponse)
def train_face_profile(
    profile_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_attendance_manager),
) -> Any:
    profile = _profile_query(db).filter(AttendanceProfile.id == profile_id).first()
    if not profile:
        raise HTTPException(status_code=404, detail="Attendance profile not found")
    require_facility_access(db, current_user, profile.facility_id)

    samples = (
        db.query(AttendanceFaceSample)
        .filter(AttendanceFaceSample.profile_id == profile.id)
        .order_by(AttendanceFaceSample.captured_at.asc())
        .all()
    )
    if not samples:
        raise HTTPException(status_code=400, detail="Add at least one face sample before training")

    validation_ran = False
    detected_faces = 0
    quality_scores = []
    embeddings = []
    for sample in samples:
        quality_score, has_face, sample_validated, embedding = _evaluate_face_sample(sample.image_url)
        validation_ran = validation_ran or sample_validated
        if quality_score is not None:
            sample.quality_score = quality_score
            quality_scores.append(quality_score)
        if has_face:
            detected_faces += 1
        if embedding:
            sample.embedding = embedding
            embeddings.append(embedding)

    if validation_ran and detected_faces == 0:
        raise HTTPException(
            status_code=400,
            detail="No detectable face found in the uploaded samples. Please add a clearer front-facing image.",
        )
    if not embeddings:
        raise HTTPException(status_code=503, detail="Face embeddings could not be generated from the uploaded samples.")

    profile.face_samples_count = len(samples)
    profile.face_status = AttendanceFaceStatus.ENROLLED
    profile.face_model_version = f"{face_engine.ENGINE_VERSION}-p{profile.id}-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}"
    profile.face_embedding = _mean_embedding(embeddings)
    profile.updated_at = datetime.utcnow()

    log_activity(
        db,
        "attendance_profiles",
        profile.id,
        "ATTENDANCE_FACE_MODEL_TRAINED",
        current_user,
        {
            "samples": len(samples),
            "detected_faces": detected_faces,
            "validation_ran": validation_ran,
            "average_quality": round(sum(quality_scores) / len(quality_scores), 3) if quality_scores else None,
            "model_version": profile.face_model_version,
            "embedding_size": len(profile.face_embedding or []),
        },
    )
    db.commit()
    return _profile_query(db).filter(AttendanceProfile.id == profile.id).first()


@router.delete("/profiles/{profile_id}/face-model", response_model=AttendanceProfileResponse)
def delete_face_model(
    profile_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_attendance_manager),
) -> Any:
    """Delete a person's trained face and every sample it learned from, so they can
    be enrolled again from fresh photos and trained. Recognition matches the samples
    as well as the trained face, so both go. Their attendance marks are kept."""
    profile = _profile_query(db).filter(AttendanceProfile.id == profile_id).first()
    if not profile:
        raise HTTPException(status_code=404, detail="Attendance profile not found")
    require_facility_access(db, current_user, profile.facility_id)

    samples = db.query(AttendanceFaceSample).filter(AttendanceFaceSample.profile_id == profile.id).all()
    sample_urls = {sample.image_url for sample in samples}
    previous_model = profile.face_model_version
    for sample in samples:
        db.delete(sample)
    profile.face_embedding = None
    profile.face_model_version = None
    profile.face_samples_count = 0
    profile.face_status = AttendanceFaceStatus.NOT_ENROLLED
    profile.updated_at = datetime.utcnow()
    log_activity(db, "attendance_profiles", profile.id, "ATTENDANCE_FACE_MODEL_DELETED", current_user, {
        "samples": len(samples),
        "model_version": previous_model,
    })
    db.commit()

    # The photos go too, once nothing else points at them: biometric data is not kept
    # for a face that no longer exists. Each is found as uploads write it: its file name
    # inside the attendance folder, so a stored URL can never point anywhere else.
    still_used = {
        url for (url,) in db.query(AttendanceEvent.image_url).filter(AttendanceEvent.image_url.in_(sample_urls)).all()
    } | {
        url for (url,) in db.query(AttendanceFaceSample.image_url).filter(AttendanceFaceSample.image_url.in_(sample_urls)).all()
    } if sample_urls else set()
    for url in sample_urls - still_used:
        if not (url or "").startswith("/uploads/attendance_faces/"):
            continue
        path = os.path.join(ATTENDANCE_UPLOAD_DIR, os.path.basename(url))
        if os.path.isfile(path):
            try:
                os.remove(path)
            except OSError:
                pass
    return _profile_query(db).filter(AttendanceProfile.id == profile.id).first()


@router.post("/face/detect")
def detect_face(
    file: UploadFile = File(...),
    current_user: User = Depends(get_attendance_manager),
) -> Any:
    image, _content = _read_upload_image(file)
    faces = _detect_face_regions(image)
    return {
        "faces": faces,
        "face_count": len(faces),
    }


# Falls back to the previous hardcoded value so behaviour is unchanged
# for any caller that does not send one. Length-capped and trimmed
# rather than validated against the zone database: this is a label
# stored beside the event, and rejecting a zone the server has no tzdata
# for would lose information that is still useful to a person reading it.
DEFAULT_DEVICE_TIMEZONE = "Asia/Karachi"


def _device_timezone(reported: Optional[str]) -> str:
    cleaned = (reported or "").strip()
    return cleaned[:64] if cleaned else DEFAULT_DEVICE_TIMEZONE


def _entry_timezone(db: Session, user_id: int, chosen: Optional[str]) -> str:
    """The zone of a scan entered by hand: the one chosen, else the zone of the
    employee's most recent scan, else the default."""
    if chosen and chosen.strip():
        zone = known_timezone(chosen)
        if zone is None:
            raise HTTPException(status_code=422, detail="Unknown time zone: {}".format(chosen.strip()[:64]))
        return zone
    last = db.query(AttendanceEvent.timezone).filter(AttendanceEvent.user_id == user_id) \
        .order_by(desc(AttendanceEvent.event_time)).first()
    return known_timezone(last[0] if last else None) or DEFAULT_EVENT_TIMEZONE


@router.post("/face/recognize")
def recognize_face_attendance(
    file: UploadFile = File(...),
    event_type: str = Form(AttendanceEventType.CHECK_IN.value),
    facility_id: Optional[int] = Form(None),
    device_label: Optional[str] = Form("Smart Attendance Camera"),
    # IANA name from the browser that took the photo. Optional, so an
    # older client that does not send one keeps working exactly as before.
    device_timezone: Optional[str] = Form(None),
    # On a check-out: the break taken, when none was marked. 0 = no break.
    break_minutes: Optional[int] = Form(None),
    # On a check-out: the miles driven since the check-in. 0 = none.
    miles: Optional[float] = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_attendance_manager),
) -> Any:
    if break_minutes is not None and not 0 <= break_minutes <= 720:
        raise HTTPException(status_code=422, detail="A break is 0 to 720 minutes")
    miles = _checked_miles(miles)
    image, content = _read_upload_image(file)
    embedding, face, faces, top_face = _extract_embedding(image)
    if not face or not embedding:
        return {
            "matched": False,
            "verification_status": AttendanceVerificationStatus.REJECTED.value,
            "confidence": 0,
            "message": "No face detected",
            "faces": faces,
        }

    event_enum = _enum_value(AttendanceEventType, event_type, "event_type")
    best_profile, score = _best_face_match(db, current_user, embedding, facility_id)
    if not best_profile:
        return {
            "matched": False,
            "verification_status": AttendanceVerificationStatus.REJECTED.value,
            "confidence": round(score, 3),
            "message": "No trained face profiles found",
            "faces": faces,
        }

    verification_status = (
        AttendanceVerificationStatus.VERIFIED
        if score >= settings.FACE_MATCH_THRESHOLD
        else AttendanceVerificationStatus.NEEDS_REVIEW
        if score >= settings.FACE_REVIEW_THRESHOLD
        else AttendanceVerificationStatus.REJECTED
    )

    # Advisory liveness (allow-but-flag): a suspected screen/photo is still marked
    # but downgraded to NEEDS_REVIEW so HR can review it. It never rejects unless
    # the deployment explicitly sets FACE_LIVENESS_MODE=enforce.
    liveness_score = face_engine.liveness(image, top_face) if top_face else 1.0
    liveness_mode = (settings.FACE_LIVENESS_MODE or "advisory").strip().lower()
    liveness_suspect = liveness_mode != "off" and liveness_score < settings.FACE_LIVENESS_MIN_SCORE
    if liveness_suspect and liveness_mode == "enforce":
        verification_status = AttendanceVerificationStatus.REJECTED
    elif (
        liveness_suspect
        and liveness_mode == "advisory"
        and verification_status == AttendanceVerificationStatus.VERIFIED
    ):
        verification_status = AttendanceVerificationStatus.NEEDS_REVIEW

    if verification_status == AttendanceVerificationStatus.REJECTED:
        return {
            "matched": False,
            "candidate": {
                "profile_id": best_profile.id,
                "user_id": best_profile.user_id,
                "full_name": best_profile.user.full_name if best_profile.user else None,
            },
            "verification_status": verification_status.value,
            "confidence": round(score, 3),
            "message": "Face confidence is too low",
            "faces": faces,
        }

    recent_cutoff = datetime.utcnow() - timedelta(minutes=3)
    recent = (
        db.query(AttendanceEvent)
        .filter(
            AttendanceEvent.user_id == best_profile.user_id,
            AttendanceEvent.event_type == event_enum,
            AttendanceEvent.source == AttendanceSource.FACE,
            AttendanceEvent.event_time >= recent_cutoff,
        )
        .order_by(AttendanceEvent.event_time.desc())
        .first()
    )
    if recent:
        return {
            "matched": True,
            "duplicate": True,
            "event": _event_payload(_event_query(db).filter(AttendanceEvent.id == recent.id).first()),
            "profile": {
                "profile_id": best_profile.id,
                "user_id": best_profile.user_id,
                "full_name": best_profile.user.full_name if best_profile.user else None,
                "facility_id": best_profile.facility_id,
            },
            "verification_status": recent.verification_status.value if hasattr(recent.verification_status, "value") else recent.verification_status,
            "confidence": round(score, 3),
            "message": "Attendance already marked recently",
            "faces": faces,
        }

    if event_enum != AttendanceEventType.CHECK_OUT or (
        break_minutes is not None and not _break_answer_applies(db, best_profile.user_id)
    ):
        break_minutes = None
    if event_enum != AttendanceEventType.CHECK_OUT:
        miles = None
    elif miles is not None:
        _check_day_miles(db, best_profile.user_id, miles, datetime.utcnow())

    os.makedirs(ATTENDANCE_UPLOAD_DIR, exist_ok=True)
    stored_name = f"face_event_{uuid.uuid4().hex}.jpg"
    file_path = os.path.join(ATTENDANCE_UPLOAD_DIR, stored_name)
    with open(file_path, "wb") as f:
        f.write(content)
    image_url = f"/uploads/attendance_faces/{stored_name}"

    event = AttendanceEvent(
        user_id=best_profile.user_id,
        profile_id=best_profile.id,
        facility_id=best_profile.facility_id,
        event_type=event_enum,
        # Stored in UTC, as every other timestamp here is. What was wrong
        # was the zone recorded beside it: hardcoded to Asia/Karachi
        # whatever the device said, so a reader had no way to turn the
        # instant back into the wall-clock time somebody checked in at.
        event_time=datetime.utcnow(),
        timezone=_device_timezone(device_timezone),
        source=AttendanceSource.FACE,
        verification_status=verification_status,
        confidence=round(score, 3),
        remark=(
            "Marked by face recognition"
            if verification_status == AttendanceVerificationStatus.VERIFIED
            else "Possible screen/photo — flagged for HR review"
            if liveness_suspect
            else "Face match needs HR review"
        ),
        device_label=device_label,
        image_url=image_url,
        break_minutes=break_minutes,
        miles=miles,
        created_by_id=current_user.id,
    )
    db.add(event)
    db.flush()
    log_activity(
        db,
        "attendance_events",
        event.id,
        "FACE_ATTENDANCE_RECOGNIZED",
        current_user,
        {
            "matched_user_id": best_profile.user_id,
            "confidence": round(score, 3),
            "verification_status": verification_status.value,
            "event_type": event_enum.value,
            "break_minutes": break_minutes,
            "miles": miles,
            "liveness_score": round(liveness_score, 4),
            "liveness_mode": liveness_mode,
        },
    )
    db.commit()

    return {
        "matched": True,
        "duplicate": False,
        "event": _event_payload(_event_query(db).filter(AttendanceEvent.id == event.id).first()),
        "profile": {
            "profile_id": best_profile.id,
            "user_id": best_profile.user_id,
            "full_name": best_profile.user.full_name if best_profile.user else None,
            "facility_id": best_profile.facility_id,
        },
        "verification_status": verification_status.value,
        "confidence": round(score, 3),
        "message": "Attendance marked" if verification_status == AttendanceVerificationStatus.VERIFIED else "Attendance marked for HR review",
        "faces": faces,
    }


@router.get("/events", response_model=AttendanceEventListResponse)
def read_events(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_attendance_manager),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    user_id: Optional[int] = Query(None),
    facility_id: Optional[int] = Query(None),
    verification_status: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
) -> Any:
    query = _event_query(db)
    query = _apply_facility_scope(query, AttendanceEvent.facility_id, db, current_user)

    if date_from:
        query = query.filter(AttendanceEvent.event_time >= datetime.combine(date_from, time.min))
    if date_to:
        query = query.filter(AttendanceEvent.event_time <= datetime.combine(date_to, time.max))
    if user_id:
        query = query.filter(AttendanceEvent.user_id == user_id)
    if facility_id:
        require_facility_access(db, current_user, facility_id)
        query = query.filter(AttendanceEvent.facility_id == facility_id)
    if verification_status:
        vs = _enum_value(AttendanceVerificationStatus, verification_status, "verification_status")
        query = query.filter(AttendanceEvent.verification_status == vs)

    total = query.count()
    items = query.order_by(desc(AttendanceEvent.event_time)).offset(skip).limit(limit).all()
    return {"items": items, "total": total}


@router.post("/events", response_model=AttendanceEventResponse)
def create_event(
    event_in: AttendanceEventCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    target_user_id = event_in.user_id or current_user.id
    if target_user_id != current_user.id and current_user.role.value not in {"superadmin", "admin", "hr_manager", "facility_admin", "facility_manager"}:
        raise HTTPException(status_code=403, detail="You can only mark your own attendance")

    target_user = db.query(User).filter(User.id == target_user_id, User.is_active == True).first()  # noqa: E712
    if not target_user:
        raise HTTPException(status_code=404, detail="User not found")

    facility_id = event_in.facility_id or target_user.facility_id
    require_facility_access(db, current_user, facility_id)
    event_type = _enum_value(AttendanceEventType, event_in.event_type, "event_type")
    source = _enum_value(AttendanceSource, event_in.source, "source")
    verification_status = _enum_value(AttendanceVerificationStatus, event_in.verification_status, "verification_status")
    zone = _entry_timezone(db, target_user.id, event_in.timezone)
    event_time = event_in.event_time or datetime.utcnow()
    if event_in.local_time is not None:
        event_time = utc_from_local(event_in.local_time, zone)
        if event_time > datetime.utcnow():
            raise HTTPException(status_code=400, detail="An attendance time cannot be in the future")
    remark = event_in.remark
    employee_note = None
    if not has_module_permission(current_user, "attendance", "add"):
        # Hours here are pay. Someone who does not manage attendance records
        # only their own, at the moment it happens, as a manual entry HR
        # reviews - never a back-dated, "face" or "verified" one of their own
        # choosing. Their text is kept as their note.
        source = AttendanceSource.MANUAL
        verification_status = AttendanceVerificationStatus.NEEDS_REVIEW
        event_time = datetime.utcnow()
        employee_note = (event_in.remark or "").strip() or None
        remark = "Entered by the employee - needs HR review"
    profile = _get_or_create_profile(db, target_user, facility_id)

    event = AttendanceEvent(
        user_id=target_user.id,
        profile_id=profile.id,
        facility_id=facility_id,
        event_type=event_type,
        event_time=event_time,
        timezone=zone,
        source=source,
        verification_status=verification_status,
        confidence=event_in.confidence,
        remark=remark,
        employee_note=employee_note,
        device_label=event_in.device_label,
        created_by_id=current_user.id,
    )
    db.add(event)
    db.flush()
    log_activity(db, "attendance_events", event.id, "ATTENDANCE_EVENT_CREATED", current_user, event_in.model_dump())
    db.commit()
    return _event_query(db).filter(AttendanceEvent.id == event.id).first()


@router.get("/events/{event_id}/photo")
def read_attendance_event_photo(
    event_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Any:
    """The photo taken when an attendance mark was made.

    Attendance photos are biometric, so the upload folder never serves them
    publicly: they come only from here, to the person in the photo and to
    those who manage attendance - scoped to their facilities exactly as the
    attendance list is. Anyone else gets the same 404 as a missing photo.
    """
    event = db.query(AttendanceEvent).filter(AttendanceEvent.id == event_id).first()
    if not event or not event.image_url:
        raise HTTPException(status_code=404, detail="Photo not found")
    if event.user_id != current_user.id:
        allowed = has_module_permission(current_user, "attendance", "view") and current_user.role != UserRole.EMPLOYEE
        if allowed and is_facility_scoped_user(current_user):
            allowed = event.facility_id is not None and event.facility_id in get_user_facility_ids(db, current_user)
        if not allowed:
            raise HTTPException(status_code=404, detail="Photo not found")
    try:
        file_path = protected_upload_path(ATTENDANCE_UPLOAD_DIR, event.image_url, "attendance_faces")
    except ValueError:
        raise HTTPException(status_code=404, detail="Photo not found")
    if not os.path.isfile(file_path):
        raise HTTPException(status_code=404, detail="Photo not found")
    return FileResponse(
        file_path,
        media_type=mimetypes.guess_type(file_path)[0] or "image/jpeg",
        content_disposition_type="inline",
        headers={"Cache-Control": "private, no-store"},
    )


class AttendanceEventReview(BaseModel):
    verification_status: str
    remark: Optional[str] = None
    # The corrected wall-clock time, read in the scan's own zone.
    local_time: Optional[datetime] = None


@router.patch("/events/{event_id}/review")
def review_attendance_event(
    event_id: int,
    review: AttendanceEventReview,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_attendance_manager),
) -> Any:
    event = _event_query(db).filter(AttendanceEvent.id == event_id).first()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    new_status = _enum_value(AttendanceVerificationStatus, review.verification_status, "verification_status")
    audit: dict[str, Any] = {"verification_status": review.verification_status}
    if review.local_time is not None:
        corrected = utc_from_local(review.local_time, known_timezone(event.timezone) or DEFAULT_EVENT_TIMEZONE)
        if corrected != event.event_time:
            if corrected > datetime.utcnow():
                raise HTTPException(status_code=400, detail="A corrected time cannot be in the future")
            # The first recorded time is kept however many times it is corrected.
            if event.original_event_time is None:
                event.original_event_time = event.event_time
            audit.update(time_from=event.event_time.isoformat(), time_to=corrected.isoformat())
            event.event_time = corrected
    event.verification_status = new_status
    if review.remark is not None:
        event.remark = review.remark
    event.reviewed_by_id = current_user.id
    event.reviewed_at = datetime.utcnow()
    log_activity(db, "attendance_events", event.id, "ATTENDANCE_EVENT_REVIEWED", current_user, audit)
    db.commit()
    # Returned as the payload every other attendance endpoint returns: the bare
    # ORM row cannot be serialised, which failed every review after saving it.
    return _event_payload(_event_query(db).filter(AttendanceEvent.id == event.id).first())


# ── The attendance register ──────────────────────────────────────────────────
# One computation, two audiences. These endpoints return the same verdicts the
# timesheet generator writes to payroll, from the same rules module, so a
# screen and a payslip cannot disagree about whether somebody turned up.


def _register_payload(
    db: Session,
    users: list[User],
    date_from: date,
    date_to: date,
) -> list[dict[str, Any]]:
    from app.models.hr import (
        AttendancePolicy, EmployeePolicyAssignment, Holiday, LeaveRequest,
        LeaveRequestStatus,
    )
    from app.utils.attendance_rules import (
        ATTENDED_STATUSES, FULL_DAY, EARLY_LEAVE, HALF_DAY, classify_range,
        resolve_policy,
    )

    user_ids = [u.id for u in users] or [0]
    span = [date_from + timedelta(days=offset)
            for offset in range((date_to - date_from).days + 1)]

    holidays = {h.date: h.name for h in db.query(Holiday).filter(
        Holiday.date >= date_from, Holiday.date <= date_to).all()}

    leave_days: dict[int, set] = {}
    for request in db.query(LeaveRequest).filter(
        LeaveRequest.status == LeaveRequestStatus.APPROVED,
        LeaveRequest.user_id.in_(user_ids),
        LeaveRequest.start_date <= date_to,
        LeaveRequest.end_date >= date_from,
    ).all():
        bucket = leave_days.setdefault(request.user_id, set())
        day = max(request.start_date, date_from)
        while day <= min(request.end_date, date_to):
            bucket.add(day)
            day += timedelta(days=1)

    policies = db.query(AttendancePolicy).all()
    assignments = {
        a.user_id: a.policy_id
        for a in db.query(EmployeePolicyAssignment).filter(
            EmployeePolicyAssignment.user_id.in_(user_ids)).all()
    }
    enrolled = {
        p.user_id: (p.created_at.date() if p.created_at else None)
        for p in db.query(AttendanceProfile).filter(
            AttendanceProfile.user_id.in_(user_ids)).all()
    }

    # Padded a day either side: the API filters on the stored UTC instant while
    # a day belongs to the employee's own zone, so an exact range clips the
    # edges of an overnight shift.
    events = db.query(AttendanceEvent).filter(
        AttendanceEvent.user_id.in_(user_ids),
        AttendanceEvent.event_time >= datetime.combine(
            date_from - timedelta(days=1), time.min),
        AttendanceEvent.event_time <= datetime.combine(
            date_to + timedelta(days=1), time.max),
    ).all()
    events_by_user: dict[int, list] = {}
    rejected_by_user: dict[int, dict] = {}
    by_id = {event.id: event for event in events}
    for event in events:
        if event.verification_status == AttendanceVerificationStatus.REJECTED:
            # A scan HR rejected is not attendance - here as in the timesheets -
            # but its owner still sees it, and why, on the day it was made.
            rejected_by_user.setdefault(event.user_id, {}).setdefault(local_date_of(event), []).append(event)
            continue
        events_by_user.setdefault(event.user_id, []).append(event)

    today = date.today()
    items: list[dict[str, Any]] = []

    for user in users:
        policy = resolve_policy(policies, assignments.get(user.id),
                                user.role.value if user.role else None)
        verdicts = classify_range(
            span,
            events_by_user.get(user.id, []),
            policy,
            holidays=set(holidays),
            leave_days=leave_days.get(user.id, set()),
            today=today,
            enrolled_from=enrolled.get(user.id),
            calendar=True,
        )

        rejected = rejected_by_user.get(user.id, {})
        days = [{
            "date": v.day.isoformat(),
            "status": v.status,
            "hours_worked": v.hours_worked,
            "check_in": v.check_in_local,
            "check_out": v.check_out_local,
            "check_out_next_day": v.check_out_next_day,
            "open_shift": v.open_shift,
            "is_late": v.is_late,
            "late_minutes": v.late_minutes,
            "is_early_departure": v.is_early_departure,
            "early_departure_minutes": v.early_departure_minutes,
            "late_strike": v.late_strike,
            "needs_review": v.needs_review,
            "note": v.note,
            "event_count": v.event_count,
            "off_day": v.off_day,
            "holiday_name": holidays.get(v.day),
            "timezone": v.timezone,
            "check_out_timezone": v.check_out_timezone,
            "scans": [_register_scan(e) for e in sorted(
                [by_id[i] for i in v.event_ids if i in by_id] + rejected.get(v.day, []),
                key=lambda e: e.event_time)],
        } for v in verdicts]

        # A half day is half a day present. Counting it as a whole one is how
        # an attendance report starts disagreeing with the payroll it feeds.
        present = sum(
            1.0 if v.status in (FULL_DAY, EARLY_LEAVE) else 0.5
            for v in verdicts if v.status in ATTENDED_STATUSES
        )
        items.append({
            "user": {
                "id": user.id,
                "full_name": user.full_name,
                "username": user.username,
                "email": user.email,
                "role": user.role.value if user.role else "",
                "avatar_url": user.avatar_url,
            },
            "enrolled_from": enrolled.get(user.id).isoformat() if enrolled.get(user.id) else None,
            "policy": {
                "id": policy.id,
                "name": policy.name,
                "work_hours_per_day": policy.work_hours_per_day,
                "break_minutes": policy.break_minutes,
                "shift_start": policy.shift_start,
                "shift_end": policy.shift_end,
                "timezone": policy.timezone,
                "late_grace_minutes": policy.late_grace_minutes,
                "early_departure_grace_minutes": policy.early_departure_grace_minutes,
            },
            "days": days,
            "totals": {
                "present": round(present, 1),
                "expected": sum(1 for v in verdicts if v.status != "holiday" and v.status != "on_leave" and not v.off_day),
                "off_day_work": sum(1 for v in verdicts if v.off_day),
                "full_days": sum(1 for v in verdicts if v.status == FULL_DAY),
                "early_leave": sum(1 for v in verdicts if v.status == EARLY_LEAVE),
                "half_days": sum(1 for v in verdicts if v.status == HALF_DAY),
                "absent": sum(1 for v in verdicts if v.status == "absent"),
                "on_leave": sum(1 for v in verdicts if v.status == "on_leave"),
                "holiday": sum(1 for v in verdicts if v.status == "holiday"),
                "late": sum(1 for v in verdicts if v.is_late),
                "hours_worked": round(sum(v.hours_worked for v in verdicts), 2),
                "needs_review": sum(1 for v in verdicts if v.needs_review),
            },
        })

    return items


def _register_scan(event: AttendanceEvent) -> dict[str, Any]:
    """One scan of a day, as its owner and HR see it."""
    return {
        "id": event.id,
        "event_type": event.event_type.value if hasattr(event.event_type, "value") else event.event_type,
        "event_time": event.event_time,
        "original_event_time": event.original_event_time,
        "timezone": event.timezone,
        "source": event.source.value if hasattr(event.source, "value") else event.source,
        "verification_status": event.verification_status.value
        if hasattr(event.verification_status, "value") else event.verification_status,
        "employee_note": event.employee_note,
        "remark": event.remark,
        "location_place": event.location_place,
        "reviewed": event.reviewed_at is not None,
        "break_minutes": event.break_minutes,
        "miles": event.miles,
        "miles_requested": event.miles_requested,
    }


def _validated_span(date_from: date, date_to: date, max_days: int = 400) -> None:
    if date_to < date_from:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="date_to is before date_from",
        )
    if (date_to - date_from).days + 1 > max_days:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Range is longer than {} days".format(max_days),
        )


@router.get("/register")
def read_register(
    date_from: date = Query(...),
    date_to: date = Query(...),
    user_id: Optional[int] = Query(None),
    enrolled_only: bool = Query(True),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_attendance_manager),
) -> Any:
    """Classified attendance for a range, for everyone the caller may see."""
    _validated_span(date_from, date_to)

    user_query = _scope_user_query(db, current_user)
    if enrolled_only:
        enrolled_ids = db.query(AttendanceProfile.user_id).filter(
            AttendanceProfile.face_status != AttendanceFaceStatus.NOT_ENROLLED
        )
        user_query = user_query.filter(User.id.in_(enrolled_ids))
    if user_id:
        user_query = user_query.filter(User.id == user_id)

    total = user_query.count()
    users = user_query.order_by(User.full_name.asc()).offset(skip).limit(limit).all()
    return {
        "items": _register_payload(db, users, date_from, date_to),
        "total": total,
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
    }


@router.get("/me/register")
def read_my_register(
    date_from: date = Query(...),
    date_to: date = Query(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_my_attendance),
) -> Any:
    """The caller's own attendance, and nobody else's.

    Scoped on the authenticated user rather than on their role, so no
    permission change can ever widen it. Open to any signed-in account for the
    same reason /hr/my-timesheets is: it is their own record.
    """
    _validated_span(date_from, date_to)
    items = _register_payload(db, [current_user], date_from, date_to)
    return {
        "items": items,
        "total": len(items),
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
    }


class AttendanceDispute(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)


@router.post("/me/events/{event_id}/dispute")
def dispute_my_attendance_event(
    event_id: int,
    payload: AttendanceDispute,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_my_attendance),
) -> Any:
    """Add or change your note on one of your own scans.

    Scoped on the authenticated user, so it can only ever touch your own
    record. The note is the employee's own (employee_note), never HR's remark,
    and it can be changed until HR has decided on the scan. It sets
    needs_review, the status HR already works through, rather than adding a
    second queue nobody watches; the activity log keeps every version.
    """
    event = db.query(AttendanceEvent).filter(
        AttendanceEvent.id == event_id,
        AttendanceEvent.user_id == current_user.id,
    ).first()
    if not event:
        raise HTTPException(status_code=404, detail="Attendance event not found")
    if event.reviewed_at is not None:
        raise HTTPException(status_code=400, detail="HR has already decided on this scan, so its note can no longer be changed")

    reason = payload.reason.strip()
    if len(reason) < 3:
        raise HTTPException(status_code=422, detail="Write a note of at least 3 characters")
    event.employee_note = reason
    event.verification_status = AttendanceVerificationStatus.NEEDS_REVIEW
    log_activity(db, "attendance_events", event.id, "ATTENDANCE_EVENT_DISPUTED",
                 current_user, {"reason": reason[:500]})
    db.commit()
    return _event_payload(_event_query(db).filter(AttendanceEvent.id == event.id).first())


# ── Mileage ──────────────────────────────────────────────────────────────────
# Miles driven are asked at every check-out and paid in payroll at the wage's
# per-mile rate. HR may change them at any time; an employee's own change waits
# for HR, and can be made only until payroll for that day has been processed.

MAX_DAY_MILES = 1000.0


def _checked_miles(miles: Optional[float]) -> Optional[float]:
    if miles is None:
        return None
    if not 0 <= miles <= MAX_DAY_MILES:
        raise HTTPException(status_code=422, detail="Miles are 0 to 1,000 a day")
    return round(float(miles), 1)


def _check_day_miles(db: Session, user_id: int, miles: float, at: datetime,
                     exclude_id: Optional[int] = None) -> None:
    """Refuse more than 1,000 miles in a day, counting the other check-outs.

    A day is the 24 hours before a check-out. Every such day holding this
    check-out is checked, so changing an earlier check-out counts later ones.

    shortcut: "a day" is a rolling 24 hours, not the calendar day; enough to
    stop a typo, upgrade if split shifts across midnight matter.
    """
    if exclude_id is not None:
        recorded = db.query(AttendanceEvent.miles).filter(AttendanceEvent.id == exclude_id).scalar()
        if recorded is not None and miles <= float(recorded):
            return  # lowering never breaks the limit, and must stay possible on a day already over it
    day = timedelta(hours=24)
    query = db.query(AttendanceEvent.event_time, AttendanceEvent.miles).filter(
        AttendanceEvent.user_id == user_id,
        AttendanceEvent.event_type == AttendanceEventType.CHECK_OUT,
        AttendanceEvent.event_time >= at - day,
        AttendanceEvent.event_time <= at + day,
        AttendanceEvent.verification_status != AttendanceVerificationStatus.REJECTED,
    )
    if exclude_id is not None:
        query = query.filter(AttendanceEvent.id != exclude_id)
    others = [(when, float(other or 0)) for when, other in query.all()]
    most = max(
        miles + sum(other for when, other in others if end - day <= when <= end)
        for end in [at] + [when for when, _ in others if when > at]
    )
    if most > MAX_DAY_MILES:
        raise HTTPException(
            status_code=422,
            detail="That makes {:,.1f} miles in a day; the most is 1,000".format(most),
        )


def _payroll_processed_for(db: Session, day: Optional[date]) -> bool:
    from app.models.hr import PayrollRun, PayrollRunStatus
    if day is None:
        return False
    return db.query(PayrollRun.id).filter(
        PayrollRun.period_start <= day,
        PayrollRun.period_end >= day,
        PayrollRun.status.in_([PayrollRunStatus.PROCESSED, PayrollRunStatus.PAID]),
    ).first() is not None


def _refresh_timesheet_miles(db: Session, event: AttendanceEvent, current_user: User) -> None:
    """Carry a mileage change into the timesheet rows already written for that
    month, so payroll pays it without HR regenerating by hand. A month nobody
    has generated yet is left alone; generating it later picks the miles up."""
    from app.api.v1.endpoints.hr import generate_timesheets
    from app.models.hr import Timesheet
    from app.schemas.hr import GenerateTimesheetRequest
    day = local_date_of(event)
    if day is None:
        return
    # The day before too: a night shift's check-out belongs to the day it started.
    for month_day in sorted({day.replace(day=1), (day - timedelta(days=1)).replace(day=1)}):
        next_month = (month_day + timedelta(days=32)).replace(day=1)
        written = db.query(Timesheet.id).filter(
            Timesheet.user_id == event.user_id,
            Timesheet.source == "attendance",
            Timesheet.work_date >= month_day,
            Timesheet.work_date < next_month,
        ).first()
        if written:
            generate_timesheets(GenerateTimesheetRequest(
                year=month_day.year, month=month_day.month, user_id=event.user_id,
            ), db=db, current_user=current_user)


class MilesChange(BaseModel):
    miles: float = Field(ge=0, le=MAX_DAY_MILES)


@router.post("/me/events/{event_id}/miles")
def request_my_miles_change(
    event_id: int,
    payload: MilesChange,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_my_attendance),
) -> Any:
    """Ask to change the miles on one of my own check-outs. HR approves it
    before it is paid; until then the miles already recorded are paid."""
    event = db.query(AttendanceEvent).filter(
        AttendanceEvent.id == event_id,
        AttendanceEvent.user_id == current_user.id,
    ).first()
    if not event or event.event_type != AttendanceEventType.CHECK_OUT:
        raise HTTPException(status_code=404, detail="Check-out not found")
    if _payroll_processed_for(db, local_date_of(event)):
        raise HTTPException(status_code=400, detail="Payroll for this day has been processed, so ask HR to change the miles")
    miles = _checked_miles(payload.miles)
    _check_day_miles(db, current_user.id, miles, event.event_time, exclude_id=event.id)
    if event.miles is not None and miles == round(float(event.miles), 1):
        # Back to what is already recorded: nothing left for HR to approve.
        event.miles_requested = None
        event.miles_requested_at = None
    else:
        event.miles_requested = miles
        event.miles_requested_at = datetime.utcnow()
    log_activity(db, "attendance_events", event.id, "ATTENDANCE_MILES_REQUESTED", current_user,
                 {"miles": event.miles, "requested": miles})
    db.commit()
    return _event_payload(_event_query(db).filter(AttendanceEvent.id == event.id).first())


class MilesDecision(BaseModel):
    # approve or reject the employee's change; or set the miles outright.
    action: str = Field(pattern="^(approve|reject|set)$")
    miles: Optional[float] = Field(default=None, ge=0, le=MAX_DAY_MILES)


@router.patch("/events/{event_id}/miles")
def decide_event_miles(
    event_id: int,
    payload: MilesDecision,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_attendance_manager),
) -> Any:
    event = _apply_facility_scope(_event_query(db), AttendanceEvent.facility_id, db, current_user) \
        .filter(AttendanceEvent.id == event_id).first()
    if not event or event.event_type != AttendanceEventType.CHECK_OUT:
        raise HTTPException(status_code=404, detail="Check-out not found")
    before = event.miles
    if payload.action == "set":
        if payload.miles is None:
            raise HTTPException(status_code=422, detail="Enter the miles")
        miles = _checked_miles(payload.miles)
        _check_day_miles(db, event.user_id, miles, event.event_time, exclude_id=event.id)
        event.miles = miles
    elif event.miles_requested is None:
        raise HTTPException(status_code=400, detail="There is no mileage change waiting on this check-out")
    elif payload.action == "approve":
        _check_day_miles(db, event.user_id, event.miles_requested, event.event_time, exclude_id=event.id)
        event.miles = event.miles_requested
    requested = event.miles_requested
    event.miles_requested = None
    event.miles_requested_at = None
    log_activity(db, "attendance_events", event.id, "ATTENDANCE_MILES_" + payload.action.upper(), current_user,
                 {"from": before, "to": event.miles, "requested": requested})
    db.flush()
    if event.miles != before:
        _refresh_timesheet_miles(db, event, current_user)
    db.commit()
    return _event_payload(_event_query(db).filter(AttendanceEvent.id == event.id).first())


@router.get("/mileage-requests")
def read_mileage_requests(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_attendance_manager),
) -> Any:
    """Every employee mileage change still waiting for HR, oldest first."""
    query = _apply_facility_scope(_event_query(db), AttendanceEvent.facility_id, db, current_user) \
        .filter(AttendanceEvent.miles_requested.isnot(None))
    items = query.order_by(AttendanceEvent.miles_requested_at.asc()).limit(500).all()
    return {"items": [_event_payload(e) for e in items], "total": len(items)}


# ── Self check-in ────────────────────────────────────────────────────────────
# Every employee and technician marks their own attendance, from a phone or the
# web. The photo is checked against their own enrolled face only (one to one),
# never searched across everybody, so nobody can mark somebody else. When the
# face check does not pass they may mark it by hand with a note: it counts, but
# is flagged for HR with the photo they took. Customers' accounts (facility and
# client users) do not mark attendance.

SELF_CHECKIN_DUPLICATE_WINDOW = timedelta(seconds=60)


def _require_staff_member(user: User) -> None:
    if is_facility_scoped_user(user):
        raise HTTPException(status_code=403, detail="Attendance is marked by staff accounts only")


def _own_face_references(db: Session, user: User) -> tuple[Optional[AttendanceProfile], list[list[float]]]:
    profile = (
        db.query(AttendanceProfile)
        .options(joinedload(AttendanceProfile.face_samples))
        .filter(AttendanceProfile.user_id == user.id)
        .first()
    )
    if not profile:
        return None, []
    references = [sample.embedding for sample in profile.face_samples if sample.embedding]
    if profile.face_embedding:
        references.append(profile.face_embedding)
    return profile, references


def _store_event_photo(content: bytes) -> str:
    os.makedirs(ATTENDANCE_UPLOAD_DIR, exist_ok=True)
    stored_name = f"self_event_{uuid.uuid4().hex}.jpg"
    with open(os.path.join(ATTENDANCE_UPLOAD_DIR, stored_name), "wb") as handle:
        handle.write(content)
    return f"/uploads/attendance_faces/{stored_name}"


# Why the browser gave no location; anything else is stored as "unknown".
LOCATION_PROBLEMS = {"insecure", "blocked", "unavailable", "timeout", "unsupported"}


def _checked_location(latitude: Optional[float], longitude: Optional[float], accuracy: Optional[float]):
    if latitude is None or longitude is None:
        return None, None, None
    if not (-90 <= latitude <= 90) or not (-180 <= longitude <= 180):
        raise HTTPException(status_code=400, detail="Location is out of range")
    if accuracy is not None and accuracy < 0:
        raise HTTPException(status_code=400, detail="Location accuracy cannot be negative")
    return latitude, longitude, accuracy


def _break_answer_applies(db: Session, user_id: int) -> bool:
    """A check-out's break answer counts only when no break was marked since the
    check-in (the last mark is the check-in). A marked break already counts as
    it is, so an answer on top of it would take the break off twice."""
    last = (
        db.query(AttendanceEvent)
        .filter(
            AttendanceEvent.user_id == user_id,
            AttendanceEvent.event_time >= datetime.utcnow() - timedelta(hours=24),
            AttendanceEvent.verification_status != AttendanceVerificationStatus.REJECTED,
        )
        .order_by(desc(AttendanceEvent.event_time))
        .first()
    )
    return last is not None and last.event_type == AttendanceEventType.CHECK_IN


@router.get("/me/status")
def read_my_attendance_status(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_my_attendance),
) -> Any:
    """Whether my face is enrolled, and my last attendance mark in the past day."""
    _require_staff_member(current_user)
    _profile, references = _own_face_references(db, current_user)
    last = (
        _event_query(db)
        .filter(
            AttendanceEvent.user_id == current_user.id,
            AttendanceEvent.event_time >= datetime.utcnow() - timedelta(hours=24),
            AttendanceEvent.verification_status != AttendanceVerificationStatus.REJECTED,
        )
        .order_by(desc(AttendanceEvent.event_time))
        .first()
    )
    return {
        "face_enrolled": bool(references),
        "last_event": _event_payload(last) if last else None,
        "break_minutes": _my_policy(db, current_user).break_minutes,
    }


def _my_policy(db: Session, user: User):
    from app.models.hr import AttendancePolicy, EmployeePolicyAssignment
    from app.utils.attendance_rules import resolve_policy
    assignment = db.query(EmployeePolicyAssignment).filter(EmployeePolicyAssignment.user_id == user.id).first()
    return resolve_policy(db.query(AttendancePolicy).all(), assignment.policy_id if assignment else None,
                          user.role.value if user.role else None)


@router.post("/me/check")
def mark_my_attendance(
    event_type: str = Form(...),
    file: Optional[UploadFile] = File(None),
    manual: bool = Form(False),
    note: Optional[str] = Form(None),
    latitude: Optional[float] = Form(None),
    longitude: Optional[float] = Form(None),
    location_accuracy_m: Optional[float] = Form(None),
    location_problem: Optional[str] = Form(None),
    device_timezone: Optional[str] = Form(None),
    device_label: Optional[str] = Form(None),
    break_minutes: Optional[int] = Form(None),
    miles: Optional[float] = Form(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_my_attendance),
) -> Any:
    """Mark my own check-in, break or check-out.

    By face (the default): the photo must match my own enrolment, and pass the
    liveness check, to count as verified. If it does not, nothing is recorded
    and I am told I may mark it by hand. By hand (`manual`): a note is
    required; it counts, flagged for HR, with the photo if one was taken. The
    time is always the server's, so nothing can be back-dated.
    """
    _require_staff_member(current_user)
    event_enum = _enum_value(AttendanceEventType, event_type, "event_type")
    latitude, longitude, location_accuracy_m = _checked_location(latitude, longitude, location_accuracy_m)
    if latitude is not None:
        location_problem = None
    else:
        location_problem = location_problem if location_problem in LOCATION_PROBLEMS else "unknown"
    note = (note or "").strip()[:1000] or None
    if event_enum != AttendanceEventType.CHECK_OUT:
        break_minutes = None
        miles = None
    elif break_minutes is not None and not 0 <= break_minutes <= 720:
        raise HTTPException(status_code=422, detail="A break is 0 to 720 minutes")
    miles = _checked_miles(miles)

    recent = (
        db.query(AttendanceEvent)
        .filter(
            AttendanceEvent.user_id == current_user.id,
            AttendanceEvent.event_type == event_enum,
            AttendanceEvent.event_time >= datetime.utcnow() - SELF_CHECKIN_DUPLICATE_WINDOW,
        )
        .order_by(desc(AttendanceEvent.event_time))
        .first()
    )
    if recent:
        status_value = recent.verification_status.value if hasattr(recent.verification_status, "value") else recent.verification_status
        return {
            "recorded": True,
            "duplicate": True,
            "verification_status": status_value,
            "message": "Already marked a moment ago",
            "event": _event_payload(_event_query(db).filter(AttendanceEvent.id == recent.id).first()),
        }

    if break_minutes is not None and not _break_answer_applies(db, current_user.id):
        break_minutes = None
    if miles is not None:
        _check_day_miles(db, current_user.id, miles, datetime.utcnow())

    profile, references = _own_face_references(db, current_user)
    content: Optional[bytes] = None
    image = None
    if file is not None:
        image, content = _read_upload_image(file)

    if not manual:
        if image is None:
            raise HTTPException(status_code=400, detail="Take a photo to check in by face")
        if not references:
            return {"recorded": False, "reason": "not_enrolled", "can_mark_manually": True,
                    "message": "Your face is not enrolled yet. Mark it by hand with a note - HR will review it."}
        embedding, face, _faces, top_face = _extract_embedding(image)
        if not face or not embedding:
            return {"recorded": False, "reason": "no_face", "can_mark_manually": True,
                    "message": "No face was found in the photo. Try again, or mark it by hand with a note."}
        score = max(face_engine.similarity(embedding, reference) for reference in references)
        liveness_score = face_engine.liveness(image, top_face) if top_face else 1.0
        liveness_mode = (settings.FACE_LIVENESS_MODE or "advisory").strip().lower()
        liveness_suspect = liveness_mode != "off" and liveness_score < settings.FACE_LIVENESS_MIN_SCORE
        if score < settings.FACE_MATCH_THRESHOLD or liveness_suspect:
            return {
                "recorded": False,
                "reason": "liveness" if liveness_suspect and score >= settings.FACE_MATCH_THRESHOLD else "not_matched",
                "confidence": round(score, 3),
                "can_mark_manually": True,
                "message": "Your face could not be confirmed. Try again, or mark it by hand with a note - HR will review it.",
            }
        source = AttendanceSource.FACE
        verification_status = AttendanceVerificationStatus.VERIFIED
        confidence: Optional[float] = round(score, 3)
        remark = "Self check-in, face verified"
        audit = {"confidence": round(score, 3), "liveness_score": round(liveness_score, 4)}
    else:
        if not note or len(note) < 3:
            raise HTTPException(status_code=400, detail="Add a note saying why it is marked by hand")
        confidence = None
        if image is not None and references:
            # For HR's eyes only: how close the photo came. A failure here
            # never stops the manual mark.
            try:
                embedding, face, _faces, _top = _extract_embedding(image)
                if embedding:
                    confidence = round(max(face_engine.similarity(embedding, ref) for ref in references), 3)
            except HTTPException:
                confidence = None
        source = AttendanceSource.MANUAL
        verification_status = AttendanceVerificationStatus.NEEDS_REVIEW
        remark = (
            "Marked by hand after the face check did not pass - needs HR review"
            if content is not None
            else "Marked by hand without a photo - needs HR review"
        )
        audit = {"confidence": confidence, "photo": content is not None}

    zone = _device_timezone(device_timezone)
    if zone_disagrees_with_location(zone, longitude, datetime.utcnow()):
        verification_status = AttendanceVerificationStatus.NEEDS_REVIEW
        remark = "{}. The device's time zone ({}) does not match where it was marked - needs HR review".format(remark, zone)
        audit["zone_mismatch"] = True
    if profile is None:
        profile = _get_or_create_profile(db, current_user)
    event = AttendanceEvent(
        user_id=current_user.id,
        profile_id=profile.id,
        facility_id=profile.facility_id or current_user.facility_id,
        event_type=event_enum,
        event_time=datetime.utcnow(),
        timezone=zone,
        source=source,
        verification_status=verification_status,
        confidence=confidence,
        remark=remark,
        employee_note=note,
        device_label=(device_label or "Self check-in")[:120],
        image_url=_store_event_photo(content) if content is not None else None,
        latitude=latitude,
        longitude=longitude,
        location_accuracy_m=location_accuracy_m,
        location_problem=location_problem,
        break_minutes=break_minutes,
        miles=miles,
        created_by_id=current_user.id,
    )
    db.add(event)
    db.flush()
    log_activity(db, "attendance_events", event.id, "ATTENDANCE_SELF_CHECKIN", current_user, {
        "event_type": event_enum.value,
        "break_minutes": break_minutes,
        "miles": miles,
        "source": source.value,
        "verification_status": verification_status.value,
        "located": latitude is not None,
        **audit,
    })
    db.commit()
    if latitude is not None:
        # Named on the geocoding worker, so marking never waits on it.
        schedule_attendance_place(event.id)
    return {
        "recorded": True,
        "duplicate": False,
        "verification_status": verification_status.value,
        "message": "Marked" if verification_status == AttendanceVerificationStatus.VERIFIED else "Marked - flagged for HR review",
        "event": _event_payload(_event_query(db).filter(AttendanceEvent.id == event.id).first()),
    }


@router.get("/summary/today", response_model=AttendanceSummaryResponse)
def today_summary(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_attendance_manager),
    target_date: date = Query(default_factory=date.today),
) -> Any:
    start = datetime.combine(target_date, time.min)
    end = datetime.combine(target_date, time.max)

    users_query = _scope_user_query(db, current_user)
    total_employees = users_query.count()
    user_ids = [uid for (uid,) in users_query.with_entities(User.id).all()]

    profiles_query = db.query(AttendanceProfile)
    if user_ids:
        profiles_query = profiles_query.filter(AttendanceProfile.user_id.in_(user_ids))
    enrolled_faces = profiles_query.filter(AttendanceProfile.face_status == AttendanceFaceStatus.ENROLLED).count()

    events_query = _event_query(db).filter(and_(AttendanceEvent.event_time >= start, AttendanceEvent.event_time <= end))
    events_query = _apply_facility_scope(events_query, AttendanceEvent.facility_id, db, current_user)
    events = events_query.all()

    last_by_user: dict[int, AttendanceEvent] = {}
    break_balance: dict[int, int] = {}
    for event in sorted(events, key=lambda item: item.event_time):
        last_by_user[event.user_id] = event
        if event.event_type == AttendanceEventType.BREAK_START:
            break_balance[event.user_id] = break_balance.get(event.user_id, 0) + 1
        elif event.event_type == AttendanceEventType.BREAK_END:
            break_balance[event.user_id] = max(0, break_balance.get(event.user_id, 0) - 1)

    checked_in = sum(1 for event in last_by_user.values() if event.event_type in {AttendanceEventType.CHECK_IN, AttendanceEventType.BREAK_END, AttendanceEventType.BREAK_START})
    checked_out = sum(1 for event in last_by_user.values() if event.event_type == AttendanceEventType.CHECK_OUT)
    on_break = sum(1 for value in break_balance.values() if value > 0)
    needs_review = sum(1 for event in events if event.verification_status == AttendanceVerificationStatus.NEEDS_REVIEW)
    latest_events = events_query.order_by(desc(AttendanceEvent.event_time)).limit(8).all()

    return {
        "date": target_date.isoformat(),
        "total_employees": total_employees,
        "enrolled_faces": enrolled_faces,
        "checked_in": checked_in,
        "checked_out": checked_out,
        "on_break": on_break,
        "needs_review": needs_review,
        "latest_events": latest_events,
    }
