from decimal import Decimal
import io
from pathlib import Path
import tempfile
import uuid
import pytest
from fastapi import status
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.database import get_db
from app.dependencies.auth import create_access_token
from app.dependencies.transaction import get_db_transaction
from app.main import app
from app.models.car import Car, CarImage
from app.models.user import User
from app.services.car_image_service import CarImageService, MAX_IMAGE_SIZE_BYTES, MAX_IMAGES_PER_CAR

# Minimal valid magic byte payloads
VALID_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4"
    b"\x00\x00\x00\rIDATx\x9cc`\x00\x00\x00\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
)

VALID_JPEG_BYTES = (
    b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00H\x00H\x00\x00\xff\xdb\x00C\x00\x08\x06\x06\x07"
    b"\x06\x05\x08\x07\x07\x07\t\t\x08\n\x0c\x14\r\x0c\x0b\x0b\x0c\x19\x12\x13\x0f\x14\x1d\x1a\x1f\x1e"
    b"\xff\xc0\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00\xff\xc4\x00\x1f\x00\x00\x01\x05\x01\x01\x01"
    b"\x01\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x01\x02\x03\x04\x05\x06\x07\x08\t\n\x0b\xff\xda\x00"
    b"\x08\x01\x01\x00\x00?\x00\xbf\x00\xff\xd9"
)

VALID_WEBP_BYTES = b"RIFF\x1a\x00\x00\x00WEBPVP8L\x0e\x00\x00\x00/\x00\x00\x00\x00\x07\x88\x85i\x91-\x00"


@pytest.fixture
def client(db_session: Session):
    """Provide TestClient wired to the transactional test session."""
    def override_get_db():
        yield db_session

    def override_get_db_transaction():
        savepoint = db_session.begin_nested()
        try:
            yield db_session
            savepoint.commit()
        except Exception:
            savepoint.rollback()
            raise

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_db_transaction] = override_get_db_transaction
    test_client = TestClient(app, raise_server_exceptions=False)
    yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def owner_b(db_session: Session) -> User:
    """A distinct owner partner for cross-tenant permission testing."""
    user = User(
        first_name="OwnerB",
        last_name="Partner",
        email=f"owner_b_{uuid.uuid4().hex[:8]}@example.com",
        phone=f"+91{uuid.uuid4().int % 10000000000:010d}",
        password_hash=hash_password("OwnerB123!"),
        role="CAR_OWNER",
        is_active=True,
    )
    db_session.add(user)
    db_session.flush()
    return user


def test_01_upload_single_image_success(client: TestClient, owner_user: User, test_car: Car):
    """Test successful single photo upload; automatically assigned is_primary=True."""
    token = create_access_token(user_id=owner_user.id, role="OWNER")
    files = [
        ("files", ("front_angle.png", io.BytesIO(VALID_PNG_BYTES), "image/png")),
    ]

    resp = client.post(
        f"/api/v1/owner/cars/{test_car.id}/images",
        headers={"Authorization": f"Bearer {token}"},
        files=files,
    )
    assert resp.status_code == status.HTTP_201_CREATED
    data = resp.json()
    assert len(data) == 1
    img = data[0]
    assert img["car_id"] == str(test_car.id)
    assert img["is_primary"] is True
    assert img["image_url"] == f"/api/v1/cars/{test_car.id}/images/{img['id']}"


def test_02_upload_multiple_images_first_is_primary(client: TestClient, owner_user: User, test_car: Car):
    """Test uploading multiple photos in a single batch; only the first is primary."""
    token = create_access_token(user_id=owner_user.id, role="OWNER")
    files = [
        ("files", ("exterior.jpg", io.BytesIO(VALID_JPEG_BYTES), "image/jpeg")),
        ("files", ("interior.png", io.BytesIO(VALID_PNG_BYTES), "image/png")),
        ("files", ("rear.webp", io.BytesIO(VALID_WEBP_BYTES), "image/webp")),
    ]

    resp = client.post(
        f"/api/v1/owner/cars/{test_car.id}/images",
        headers={"Authorization": f"Bearer {token}"},
        files=files,
    )
    assert resp.status_code == status.HTTP_201_CREATED
    data = resp.json()
    assert len(data) == 3
    assert data[0]["is_primary"] is True
    assert data[1]["is_primary"] is False
    assert data[2]["is_primary"] is False


def test_03_reject_unsupported_file_extension(client: TestClient, owner_user: User, test_car: Car):
    """Test rejection of non-image extensions (e.g. .pdf, .txt)."""
    token = create_access_token(user_id=owner_user.id, role="OWNER")
    files = [
        ("files", ("document.pdf", io.BytesIO(b"%PDF-1.4 Fake"), "application/pdf")),
    ]

    resp = client.post(
        f"/api/v1/owner/cars/{test_car.id}/images",
        headers={"Authorization": f"Bearer {token}"},
        files=files,
    )
    assert resp.status_code == status.HTTP_400_BAD_REQUEST
    msg = resp.json().get("message") or resp.json().get("detail")
    assert "not allowed" in msg


def test_04_reject_corrupt_or_mismatched_magic_bytes(client: TestClient, owner_user: User, test_car: Car):
    """Test rejection when file extension is .jpg but content is plain text / corrupt."""
    token = create_access_token(user_id=owner_user.id, role="OWNER")
    files = [
        ("files", ("fake_photo.jpg", io.BytesIO(b"THIS IS NOT A JPEG FILE"), "image/jpeg")),
    ]

    resp = client.post(
        f"/api/v1/owner/cars/{test_car.id}/images",
        headers={"Authorization": f"Bearer {token}"},
        files=files,
    )
    assert resp.status_code == status.HTTP_400_BAD_REQUEST
    msg = resp.json().get("message") or resp.json().get("detail")
    assert "Magic signature validation failed" in msg


def test_05_reject_empty_file_upload(client: TestClient, owner_user: User, test_car: Car):
    """Test rejection of 0-byte upload."""
    token = create_access_token(user_id=owner_user.id, role="OWNER")
    files = [
        ("files", ("empty.png", io.BytesIO(b""), "image/png")),
    ]

    resp = client.post(
        f"/api/v1/owner/cars/{test_car.id}/images",
        headers={"Authorization": f"Bearer {token}"},
        files=files,
    )
    assert resp.status_code == status.HTTP_400_BAD_REQUEST
    msg = resp.json().get("message") or resp.json().get("detail")
    assert "Empty file upload rejected" in msg


def test_06_reject_oversized_file(client: TestClient, owner_user: User, test_car: Car):
    """Test rejection when file exceeds 5 MB."""
    token = create_access_token(user_id=owner_user.id, role="OWNER")
    oversized = VALID_PNG_BYTES + (b"\x00" * (MAX_IMAGE_SIZE_BYTES + 100))
    files = [
        ("files", ("giant.png", io.BytesIO(oversized), "image/png")),
    ]

    resp = client.post(
        f"/api/v1/owner/cars/{test_car.id}/images",
        headers={"Authorization": f"Bearer {token}"},
        files=files,
    )
    assert resp.status_code == status.HTTP_400_BAD_REQUEST
    msg = resp.json().get("message") or resp.json().get("detail")
    assert "exceeds maximum allowed limit" in msg


def test_07_reject_exceeding_max_images_per_car(client: TestClient, owner_user: User, test_car: Car):
    """Test quota limit: maximum 10 images per vehicle."""
    token = create_access_token(user_id=owner_user.id, role="OWNER")
    # Upload 11 files in one batch
    files = [
        ("files", (f"img_{i}.png", io.BytesIO(VALID_PNG_BYTES), "image/png"))
        for i in range(11)
    ]

    resp = client.post(
        f"/api/v1/owner/cars/{test_car.id}/images",
        headers={"Authorization": f"Bearer {token}"},
        files=files,
    )
    assert resp.status_code == status.HTTP_400_BAD_REQUEST
    msg = resp.json().get("message") or resp.json().get("detail")
    assert "Maximum 10 images allowed per vehicle" in msg


def test_08_unauthorized_upload_rejected(client: TestClient, test_car: Car):
    """Test unauthenticated request returns 401."""
    files = [
        ("files", ("photo.png", io.BytesIO(VALID_PNG_BYTES), "image/png")),
    ]
    resp = client.post(f"/api/v1/owner/cars/{test_car.id}/images", files=files)
    assert resp.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)


def test_09_cross_owner_upload_forbidden(client: TestClient, owner_b: User, test_car: Car):
    """Test Owner B cannot upload photos to Owner A's vehicle."""
    token_b = create_access_token(user_id=owner_b.id, role="OWNER")
    files = [
        ("files", ("intruder.png", io.BytesIO(VALID_PNG_BYTES), "image/png")),
    ]

    resp = client.post(
        f"/api/v1/owner/cars/{test_car.id}/images",
        headers={"Authorization": f"Bearer {token_b}"},
        files=files,
    )
    assert resp.status_code == status.HTTP_403_FORBIDDEN
    msg = resp.json().get("message") or resp.json().get("detail")
    assert "Access forbidden" in msg



def test_10_set_primary_image(client: TestClient, owner_user: User, test_car: Car):
    """Test setting a secondary image as primary atomically unsets previous primary."""
    token = create_access_token(user_id=owner_user.id, role="OWNER")
    files = [
        ("files", ("img1.png", io.BytesIO(VALID_PNG_BYTES), "image/png")),
        ("files", ("img2.png", io.BytesIO(VALID_PNG_BYTES), "image/png")),
    ]
    upload_resp = client.post(
        f"/api/v1/owner/cars/{test_car.id}/images",
        headers={"Authorization": f"Bearer {token}"},
        files=files,
    )
    images = upload_resp.json()
    img1_id = images[0]["id"]
    img2_id = images[1]["id"]
    assert images[0]["is_primary"] is True
    assert images[1]["is_primary"] is False

    # Switch primary to img2
    set_resp = client.put(
        f"/api/v1/owner/cars/{test_car.id}/images/{img2_id}/primary",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert set_resp.status_code == status.HTTP_200_OK
    assert set_resp.json()["id"] == img2_id
    assert set_resp.json()["is_primary"] is True

    # Verify listing reflects img2 as primary and img1 as non-primary
    list_resp = client.get(
        f"/api/v1/owner/cars/{test_car.id}/images",
        headers={"Authorization": f"Bearer {token}"},
    )
    gallery = list_resp.json()
    assert gallery[0]["id"] == img2_id
    assert gallery[0]["is_primary"] is True
    assert gallery[1]["id"] == img1_id
    assert gallery[1]["is_primary"] is False


def test_11_delete_primary_image_promotes_next(client: TestClient, owner_user: User, test_car: Car):
    """Test deleting the primary image automatically promotes the next remaining image to primary."""
    token = create_access_token(user_id=owner_user.id, role="OWNER")
    files = [
        ("files", ("first.png", io.BytesIO(VALID_PNG_BYTES), "image/png")),
        ("files", ("second.png", io.BytesIO(VALID_PNG_BYTES), "image/png")),
    ]
    upload_resp = client.post(
        f"/api/v1/owner/cars/{test_car.id}/images",
        headers={"Authorization": f"Bearer {token}"},
        files=files,
    )
    images = upload_resp.json()
    first_id = images[0]["id"]
    second_id = images[1]["id"]

    # Delete primary (first)
    del_resp = client.delete(
        f"/api/v1/owner/cars/{test_car.id}/images/{first_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert del_resp.status_code == status.HTTP_200_OK
    assert del_resp.json()["status"] == "DELETED"

    # Verify second image is now promoted to primary
    list_resp = client.get(
        f"/api/v1/owner/cars/{test_car.id}/images",
        headers={"Authorization": f"Bearer {token}"},
    )
    remaining = list_resp.json()
    assert len(remaining) == 1
    assert remaining[0]["id"] == second_id
    assert remaining[0]["is_primary"] is True


def test_12_cross_owner_delete_forbidden(client: TestClient, owner_user: User, owner_b: User, test_car: Car):
    """Test Owner B cannot delete Owner A's vehicle photos."""
    token_a = create_access_token(user_id=owner_user.id, role="OWNER")
    token_b = create_access_token(user_id=owner_b.id, role="OWNER")

    files = [("files", ("photo.png", io.BytesIO(VALID_PNG_BYTES), "image/png"))]
    upload_resp = client.post(
        f"/api/v1/owner/cars/{test_car.id}/images",
        headers={"Authorization": f"Bearer {token_a}"},
        files=files,
    )
    img_id = upload_resp.json()[0]["id"]

    del_resp = client.delete(
        f"/api/v1/owner/cars/{test_car.id}/images/{img_id}",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert del_resp.status_code == status.HTTP_403_FORBIDDEN


def test_13_public_car_catalog_includes_primary_image_url(client: TestClient, owner_user: User, test_car: Car):
    """Test public discovery catalog returns primary_image_url when car has photos."""
    token = create_access_token(user_id=owner_user.id, role="OWNER")
    files = [("files", ("cover.png", io.BytesIO(VALID_PNG_BYTES), "image/png"))]
    upload_resp = client.post(
        f"/api/v1/owner/cars/{test_car.id}/images",
        headers={"Authorization": f"Bearer {token}"},
        files=files,
    )
    img_id = upload_resp.json()[0]["id"]

    # Public discovery
    resp = client.get(f"/api/v1/cars/{test_car.id}")
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert data["primary_image_url"] == f"/api/v1/cars/{test_car.id}/images/{img_id}"
    assert len(data["images"]) == 1
    assert data["images"][0]["id"] == img_id


def test_14_public_car_without_images_returns_none(client: TestClient, test_car: Car):
    """Test vehicles without photos return primary_image_url=None and empty images list."""
    resp = client.get(f"/api/v1/cars/{test_car.id}")
    assert resp.status_code == status.HTTP_200_OK
    data = resp.json()
    assert data["primary_image_url"] is None
    assert data["images"] == []


def test_15_download_image_binary(client: TestClient, owner_user: User, test_car: Car):
    """Test GET /api/v1/cars/{car_id}/images/{image_id} serves image binary with proper headers."""
    token = create_access_token(user_id=owner_user.id, role="OWNER")
    files = [("files", ("test.png", io.BytesIO(VALID_PNG_BYTES), "image/png"))]
    upload_resp = client.post(
        f"/api/v1/owner/cars/{test_car.id}/images",
        headers={"Authorization": f"Bearer {token}"},
        files=files,
    )
    img_id = upload_resp.json()[0]["id"]

    get_resp = client.get(f"/api/v1/cars/{test_car.id}/images/{img_id}")
    assert get_resp.status_code == status.HTTP_200_OK
    assert get_resp.headers["content-type"] == "image/png"
    assert "public, max-age=86400" in get_resp.headers.get("cache-control", "")
    assert get_resp.content == VALID_PNG_BYTES


def test_16_showcase_assets_fallback_serves_when_runtime_storage_empty(
    client: TestClient,
    db_session: Session,
    owner_user: User,
):
    """Approved showcase images in backend/assets/showcase_cars are served even when runtime storage lacks the file."""
    showcase_car_id = uuid.UUID("eacce6fe-cd04-4e38-97e5-755634884162")
    showcase_file = "55ff7e5813cd4654bfc0decd38cb8047.png"
    existing_car = db_session.get(Car, showcase_car_id)
    if existing_car is None:
        existing_car = Car(
            id=showcase_car_id,
            owner_id=owner_user.id,
            make="Honda",
            model="City e:HEV Hybrid",
            year=2024,
            license_plate=f"KA01SH{uuid.uuid4().int % 10000:04d}",
            vin=f"VIN{uuid.uuid4().hex[:14].upper()}",
            seating_capacity=5,
            transmission="AUTOMATIC",
            fuel_type="HYBRID",
            location_city="Bengaluru",
            is_active=True,
            is_available=True,
        )
        db_session.add(existing_car)
        db_session.flush()

    svc = CarImageService(db=db_session, storage_dir=Path(tempfile.mkdtemp()))
    img = db_session.query(CarImage).filter(
        CarImage.car_id == showcase_car_id,
        CarImage.review_status == "APPROVED",
    ).first()
    if img is None:
        img = CarImage(
            car_id=showcase_car_id,
            file_path=f"cars/{showcase_car_id}/{showcase_file}",
            file_name=showcase_file,
            content_type="image/png",
            file_size_bytes=100,
            is_primary=True,
            display_order=0,
            review_status="APPROVED",
        )
        db_session.add(img)
        db_session.flush()

    disk_path, ctype, fname = svc.get_image_file(showcase_car_id, img.id)
    assert disk_path.exists()
    assert ctype == "image/png"
    assert fname == Path(img.file_path).name or len(fname) > 0
