from contextlib import nullcontext
from uuid import UUID
from fastapi import Response
from app.api.media._operations import execute, checkpoint, headers
from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy import delete
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.orm import selectinload
from sqlmodel import Session, select

from app.api._media_filters import exclude_missing
from app.api._cursor_validation import validate_tag_cursor
from app.config import require_mutation_allowed, settings
from app.database import get_session, safe_commit
from app.models import Media, MediaTagFeedback, MediaTagLink, Person, PersonTagLink, Tag
from app.pagination import paginate
from app.schemas.tag import CursorPage, TagRead

router = APIRouter(dependencies=[Depends(require_mutation_allowed)])


class TagBulkDeleteRequest(BaseModel):
    tag_ids: list[int]


class TagBulkDeleteResult(BaseModel):
    deleted_ids: list[int]
    skipped_ids: list[int]


@router.get("/", response_model=CursorPage)
def list_tags(
    limit: int = Query(50, ge=1, le=500),
    cursor: str | None = Depends(validate_tag_cursor),
    session: Session = Depends(get_session),
):
    results, next_cursor = paginate(
        session,
        select(Tag).options(selectinload(Tag.media)),
        [(Tag.id, False)],
        cursor=cursor,
        limit=limit,
    )
    return CursorPage(next_cursor=next_cursor, items=_tag_reads(session, results))



def _tag_reads(session: Session, tags: list[Tag]) -> list[TagRead]:
    """Project visible tag members without changing persisted relationships."""
    if not tags:
        return []
    visible_media: dict[int, list[Media]] = {tag.id: [] for tag in tags}
    rows = session.exec(
        exclude_missing(select(MediaTagLink.tag_id, Media))
        .join(Media, Media.id == MediaTagLink.media_id)
        .where(MediaTagLink.tag_id.in_(visible_media))
        .order_by(MediaTagLink.tag_id, Media.id)
    ).all()
    for tag_id, media in rows:
        visible_media[tag_id].append(media)
    return [TagRead(id=tag.id, name=tag.name, media=visible_media[tag.id], persons=tag.persons)
            for tag in tags]

def get_or_create_tag(name: str, session: Session) -> Tag:
    name = name.lower()
    tag = session.exec(select(Tag).where(Tag.name == name)).first()
    if not tag:
        tag = Tag(name=name)
        session.add(tag)
        safe_commit(session)
        session.refresh(tag)
    return tag


def _delete_tag(session: Session, tag_id: int) -> None:
    affected = session.exec(
        select(MediaTagLink.media_id).where(MediaTagLink.tag_id == tag_id)
    ).all()
    session.exec(delete(MediaTagLink).where(MediaTagLink.tag_id == tag_id))
    session.exec(delete(MediaTagFeedback).where(MediaTagFeedback.tag_id == tag_id))
    session.exec(delete(PersonTagLink).where(PersonTagLink.tag_id == tag_id))
    session.exec(delete(Tag).where(Tag.id == tag_id))
    from app.xmp import sync_sidecar
    for media_id in affected:
        media = session.get(Media, media_id)
        if media:
            session.expire(media, ["tags"])
            sync_sidecar(session, media)


def _after_manual_tag_change(
    session: Session, media_id: int, tag_id: int, *, accepted: bool
) -> None:
    """Remember a manual add/remove for auto tagging and refresh the XMP sidecar."""
    media = session.get(Media, media_id)
    if media is None or session.get(Tag, tag_id) is None:
        return
    from app.tagging_service import record_tag_feedback
    from app.xmp import sync_sidecar
    record_tag_feedback(session, media_id, tag_id, accepted=accepted)
    session.flush()
    session.expire(media, ["tags"])
    sync_sidecar(session, media)


@router.post("/bulk-delete", response_model=TagBulkDeleteResult)
def delete_tags_bulk(
    body: TagBulkDeleteRequest,
    session: Session = Depends(get_session),
):
    if settings.general.presentation_mode:
        raise HTTPException(
            status_code=403,
            detail="Not allowed in settings.general.presentation_mode mode.",
        )
    deleted_ids: list[int] = []
    skipped_ids: list[int] = []
    for tag_id in dict.fromkeys(body.tag_ids):
        if not session.get(Tag, tag_id):
            skipped_ids.append(tag_id)
            continue
        _delete_tag(session, tag_id)
        deleted_ids.append(tag_id)
    safe_commit(session)
    return TagBulkDeleteResult(
        deleted_ids=deleted_ids,
        skipped_ids=skipped_ids,
    )


def attach_tag_to_media(
    media_id: int,
    tag_id: int,
    session: Session,
    score: float | None = None,
) -> None:
    # avoid dupes
    # ensure both exist
    if not session.get(Media, media_id):
        raise HTTPException(404, "Media not found")
    if session.exec(select(Tag.id).where(Tag.id == tag_id)).first() is None:
        raise HTTPException(404, "Tag not found")
    existing = session.exec(
        select(MediaTagLink).where(
            MediaTagLink.tag_id == tag_id, MediaTagLink.media_id == media_id
        )
    ).first()
    from app.tagging_service import record_tag_feedback
    if score is None:
        record_tag_feedback(session, media_id, tag_id, accepted=True)
        if existing is not None:
            existing.auto_score, existing.auto_source = None, None
            session.add(existing)
            safe_commit(session)
            return
    elif (feedback := session.get(MediaTagFeedback, (media_id, tag_id))) is not None and not feedback.accepted:
        return
    if existing is not None:
        return
    link = MediaTagLink(media_id=media_id, tag_id=tag_id, auto_score=score)
    session.add(link)
    session.flush()
    from app.xmp import sync_sidecar
    media = session.get(Media, media_id)
    session.expire(media, ["tags"])
    sync_sidecar(session, media)
    safe_commit(session)


@router.post("/", response_model=Tag, status_code=status.HTTP_201_CREATED)
def create_tag(
    *,
    name: str = Body(..., embed=True),
    session: Session = Depends(get_session),
):
    tag = get_or_create_tag(name, session)
    return tag


@router.get("/{tag_id}", response_model=TagRead)
def get_tag(tag_id: int, session: Session = Depends(get_session)):
    tag = session.get(Tag, tag_id)
    if not tag:
        raise HTTPException(status_code=404, detail="Tag not found")
    return _tag_reads(session, [tag])[0]


# Assign / remove on Media
@router.post("/media/{media_id}/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
def add_tag_to_media(
    media_id: int, tag_id: int, session: Session = Depends(get_session),
    operation_id: UUID | None = None, response: Response = None,
):
    def apply(operation):
        if operation is not None:
            operation.start_member(media_id)
        with (operation.member(media_id) if operation is not None else nullcontext()):
            # attach_tag_to_media commits internally; bind its final checkpoint
            # to that same catalog transaction, including already-present tags.
            if operation is not None:
                if not session.get(Media, media_id):
                    raise HTTPException(404, "Media not found")
                if not session.get(Tag, tag_id):
                    raise HTTPException(404, "Tag not found")
                session.exec(insert(MediaTagLink).values(media_id=media_id, tag_id=tag_id)
                             .on_conflict_do_nothing(index_elements=['media_id', 'tag_id']))
                _after_manual_tag_change(session, media_id, tag_id, accepted=True)
                checkpoint(operation, media_id)
                safe_commit(session)
            else:
                attach_tag_to_media(media_id, tag_id, session)
        return {}
    execute(session, operation_id, {'family': 'media_tag_add', 'media_id': media_id, 'tag_id': tag_id}, [media_id], apply)
    if operation_id is not None and response is not None:
        response.headers.update(headers(operation_id))


@router.delete("/media/{media_id}/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_tag_from_media(
    media_id: int, tag_id: int, session: Session = Depends(get_session),
    operation_id: UUID | None = None, response: Response = None,
):
    def apply(operation):
        if operation is not None:
            operation.start_member(media_id)
        with (operation.member(media_id) if operation is not None else nullcontext()):
            session.exec(
                delete(MediaTagLink).where(
                    MediaTagLink.media_id == media_id, MediaTagLink.tag_id == tag_id
                )
            )
            _after_manual_tag_change(session, media_id, tag_id, accepted=False)
            checkpoint(operation, media_id)
            safe_commit(session)
        return {}
    execute(session, operation_id, {'family': 'media_tag_remove', 'media_id': media_id, 'tag_id': tag_id}, [media_id], apply)
    if operation_id is not None and response is not None:
        response.headers.update(headers(operation_id))


@router.delete("/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_tag(tag_id: int, session: Session = Depends(get_session)):
    if settings.general.presentation_mode:
        raise HTTPException(
            status_code=403,
            detail="Not allowed in settings.general.presentation_mode mode.",
        )
    _delete_tag(session, tag_id)
    safe_commit(session)


# Assign / remove on Person
@router.post("/person/{person_id}/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
def add_tag_to_person(
    person_id: int, tag_id: int, session: Session = Depends(get_session)
):
    if not session.get(Person, person_id):
        raise HTTPException(404, "Person not found")
    if not session.get(Tag, tag_id):
        raise HTTPException(404, "Tag not found")
    session.exec(
        insert(PersonTagLink)
        .values(person_id=person_id, tag_id=tag_id)
        .on_conflict_do_nothing(index_elements=["person_id", "tag_id"])
    )
    safe_commit(session)


@router.delete("/person/{person_id}/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_tag_from_person(
    person_id: int, tag_id: int, session: Session = Depends(get_session)
):
    session.exec(
        delete(PersonTagLink).where(
            PersonTagLink.person_id == person_id,
            PersonTagLink.tag_id == tag_id,
        )
    )
    safe_commit(session)
