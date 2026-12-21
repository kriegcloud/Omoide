from datetime import datetime
from uuid import UUID
from app.schemas.mutation_operations import MutationReceipt
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field as PydanticField
from sqlmodel import Field, SQLModel

from app.models import Face, Person
from app.schemas.face import FaceRead
from app.schemas.person import PersonRead, PersonReadSimple
from app.schemas.scene import SceneRead
from app.schemas.tag import TagSimple


class MediaRead(SQLModel):
    receipt: MutationReceipt | None = None
    id: int
    path: str
    filename: str
    size: int
    duration: float | None
    width: int | None
    height: int | None
    views: int
    inserted_at: datetime
    created_at: datetime
    faces: list[FaceRead]
    persons: list[PersonReadSimple] = []  # we'll fill this in manually
    scenes: list[SceneRead]
    tags: list[TagSimple]
    extracted_scenes: bool
    thumbnail_path: str | None = None
    missing_since: datetime | None = None
    is_favorite: bool = False
    edit_design_state: dict | None = None
    rating: int | None = None
    label: str | None = None
    title: str | None = None
    description: str | None = None
    derived_from_id: int | None = None

    model_config = ConfigDict(from_attributes=True)


class MediaPreview(SQLModel):
    receipt: MutationReceipt | None = None
    id: int
    filename: str
    duration: float | None
    width: int | None
    height: int | None
    views: int
    path: str
    inserted_at: datetime
    created_at: datetime
    thumbnail_path: str | None
    size: int | None
    missing_since: datetime | None = None
    is_favorite: bool = False


class MediaBulkDeleteRequest(BaseModel):
    operation_id: UUID | None = None
    media_ids: list[int] = PydanticField(min_length=1)
    action: Literal["DELETE_FILES", "DELETE_RECORDS", "BLACKLIST_RECORDS"]


class MediaDeleteError(BaseModel):
    id: int
    reason: str


class MediaBulkDeleteResponse(BaseModel):
    receipt: MutationReceipt | None = None
    removed: int
    processed_ids: list[int]
    skipped_ids: list[int]
    errors: list[MediaDeleteError]


class RotateEditOp(BaseModel):
    op: Literal["rotate"]
    degrees: Literal[90, 180, 270]


class FlipEditOp(BaseModel):
    op: Literal["flip"]
    axis: Literal["horizontal", "vertical"]


class CropEditOp(BaseModel):
    op: Literal["crop"]
    x: int = PydanticField(ge=0)
    y: int = PydanticField(ge=0)
    width: int = PydanticField(gt=0)
    height: int = PydanticField(gt=0)


class ResizeEditOp(BaseModel):
    op: Literal["resize"]
    width: int = PydanticField(gt=0)
    height: int = PydanticField(gt=0)


class AdjustEditOp(BaseModel):
    op: Literal["adjust"]
    brightness: int | None = PydanticField(default=None, ge=-100, le=100)
    contrast: int | None = PydanticField(default=None, ge=-100, le=100)
    saturation: int | None = PydanticField(default=None, ge=-100, le=100)


EditOp = Annotated[
    RotateEditOp | FlipEditOp | CropEditOp | ResizeEditOp | AdjustEditOp,
    PydanticField(discriminator="op"),
]


class MediaEditRequest(BaseModel):
    ops: list[EditOp]
    mode: Literal["copy", "overwrite"] = "copy"
    design_state: dict | None = None


class MediaBatchEditRequest(BaseModel):
    media_ids: list[int]
    ops: list[EditOp]
    mode: Literal["copy", "overwrite"] = "copy"


class FaceCropSuggestion(BaseModel):
    face_id: int
    person_id: int | None
    face_bbox: tuple[int, int, int, int]
    crop_op: CropEditOp
    output: dict[str, int]


class MediaLocation(SQLModel):
    id: int
    latitude: float
    longitude: float
    thumbnail: str


class FaceWithPerson(SQLModel):
    id: int
    thumbnail_path: str
    assigned_at: datetime | None = None
    assignment_source: str | None = None
    person: Person  # your Person model


class MediaDetail(SQLModel):
    media: MediaRead
    persons: list[PersonRead] = Field(default_factory=list)
    faces: list[Face] = Field(default_factory=list)
    orphans: list[Face] = Field(default_factory=list)
    # A browser-playable copy exists at /api/media/{id}/converted.
    converted_available: bool = False
    tinge_available: bool = False
    model_config = ConfigDict(from_attributes=True)


class GeoUpdate(SQLModel):
    latitude: float = PydanticField(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = PydanticField(ge=-180, le=180, allow_inf_nan=False)


class FavoriteUpdate(SQLModel):
    operation_id: UUID | None = None
    is_favorite: bool


class MediaMoveRequest(BaseModel):
    operation_id: UUID | None = None
    destination_dir: str


class MediaRenameRequest(BaseModel):
    filename: str


class MediaBulkMoveRequest(BaseModel):
    operation_id: UUID | None = None
    media_ids: list[int]
    destination_dir: str


class MediaBulkMoveSkipped(BaseModel):
    id: int
    reason: str


class MediaBulkMoveResponse(BaseModel):
    receipt: MutationReceipt | None = None
    moved_ids: list[int]
    skipped: list[MediaBulkMoveSkipped]


class MediaFolderCreateRequest(BaseModel):
    parent_path: str
    name: str


class MediaFolderCreateResponse(BaseModel):
    path: str
    name: str


class CursorPage(BaseModel):
    items: list[MediaPreview]
    next_cursor: str | None


class MissingGeoMedia(MediaPreview):
    # Why a location cannot be written into this file; None when it can (or
    # when locations are only stored in the database).
    write_block_reason: str | None = None


class MissingGeoPage(BaseModel):
    items: list[MissingGeoMedia]
    next_cursor: str | None


class MissingGeoFolder(BaseModel):
    # Forward-slash path, passed back as the `folder` filter.
    path: str
    name: str
    # 0 for a configured media directory (or a folder outside all of them).
    depth: int
    # Un-located media in this folder and all of its subfolders.
    media_count: int
    # None when locations are only stored in the database.
    write_status: Literal["writable", "blocked", "mixed"] | None = None
    write_block_reason: str | None = None


class MissingGeoFolders(BaseModel):
    folders: list[MissingGeoFolder]
    write_to_files: bool


class MediaFolderPreview(BaseModel):
    id: int
    path: str
    filename: str
    thumbnail_path: str | None = None


class MediaFolderEntry(BaseModel):
    path: str
    name: str
    parent_path: str | None
    depth: int
    media_count: int
    subfolder_count: int
    previews: list[MediaFolderPreview] = Field(default_factory=list)


class MediaFolderBreadcrumb(BaseModel):
    name: str
    path: str | None


class MediaFolderListing(BaseModel):
    current_path: str | None
    parent_path: str | None
    depth: int
    direct_media_count: int
    folders: list[MediaFolderEntry] = Field(default_factory=list)
    breadcrumbs: list[MediaFolderBreadcrumb] = Field(default_factory=list)


class MediaNeighbors(SQLModel):
    next_media: MediaPreview | None
    previous_media: MediaPreview | None
