"""Meetings API.

Thin handlers only: parse and validate the request, call
:class:`app.services.meetings.MeetingService`, return the DTO. No model is ever
loaded here, and no pipeline stage runs inside the request.

The contract is unversioned (``/api/meetings``); the existing system endpoints
stay under ``/api/v1``.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from app.api.deps import get_meeting_service, require_api_key
from app.domain.meeting import MeetingStatus
from app.repositories.meetings import SortField, SortOrder
from app.schemas.common import ErrorEnvelope
from app.schemas.meetings import (
    AnalyzeResponse,
    MeetingDetailResponse,
    MeetingListResponse,
    MeetingStatusResponse,
)
from app.services.meetings import MeetingService

router = APIRouter(
    prefix="/meetings",
    tags=["meetings"],
    dependencies=[Depends(require_api_key)],
    responses={
        401: {"model": ErrorEnvelope, "description": "Missing or invalid API key."},
        404: {"model": ErrorEnvelope, "description": "Meeting not found."},
        422: {"model": ErrorEnvelope, "description": "Invalid input."},
    },
)


@router.post(
    "/analyze",
    response_model=AnalyzeResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Upload a meeting recording",
    description=(
        "Validate and store a multipart audio upload (MP3/WAV/M4A), then queue the "
        "processing pipeline. Returns immediately: model inference runs in the worker. "
        "Identical audio that is still pending/queued/processing is returned as "
        "``duplicate=true`` instead of being queued twice."
    ),
)
async def analyze_meeting(
    request: Request,
    file: Annotated[UploadFile, File(description="Audio file: MP3, WAV or M4A.")],
    service: Annotated[MeetingService, Depends(get_meeting_service)],
    title: Annotated[str | None, Form(max_length=200)] = None,
    description: Annotated[str | None, Form(max_length=1000)] = None,
) -> AnalyzeResponse:
    settings = request.app.state.settings
    # Read at most one byte over the limit so a huge upload cannot exhaust memory.
    limit = settings.max_upload_mb * 1024 * 1024 + 1
    data = await file.read(limit)
    outcome = await run_in_threadpool(
        service.analyze_upload,
        data=data,
        filename=file.filename or "",
        declared_mime_type=file.content_type,
        title=title,
        description=description,
    )
    return outcome.response()


@router.get(
    "",
    response_model=MeetingListResponse,
    summary="List meetings",
    description=(
        "Paginated meeting history with case-insensitive search over filename, title "
        "and meeting id, status filtering, and deterministic sorting."
    ),
)
def list_meetings(
    service: Annotated[MeetingService, Depends(get_meeting_service)],
    search: Annotated[str | None, Query(max_length=100, description="Filename/title/id substring.")] = None,
    status_filter: Annotated[
        list[MeetingStatus] | None, Query(alias="status", description="Repeatable status filter.")
    ] = None,
    sort: Annotated[SortField, Query(description="Sort field.")] = "created_at",
    order: Annotated[SortOrder, Query(description="Sort direction.")] = "desc",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> MeetingListResponse:
    return service.list_meetings(
        search=search,
        statuses=status_filter,
        sort=sort,
        order=order,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{meeting_id}/status",
    response_model=MeetingStatusResponse,
    summary="Processing status",
    description="Current stage, progress, attempt count and last error for one meeting.",
)
def meeting_status(
    meeting_id: str,
    service: Annotated[MeetingService, Depends(get_meeting_service)],
) -> MeetingStatusResponse:
    return service.status(meeting_id)


@router.get(
    "/{meeting_id}",
    response_model=MeetingDetailResponse,
    summary="Meeting details",
    description=(
        "Full meeting: aligned transcript with intent and sentiment, speaker "
        "statistics, sentiment timeline, decisions, action items, summary and "
        "processing metrics. Sections are empty until the pipeline reaches them."
    ),
)
def meeting_detail(
    meeting_id: str,
    service: Annotated[MeetingService, Depends(get_meeting_service)],
) -> MeetingDetailResponse:
    return service.detail(meeting_id)


@router.get(
    "/{meeting_id}/audio",
    response_class=FileResponse,
    summary="Stream the original recording",
    description=(
        "Stream the stored original audio with byte-range support. Requires the "
        "same API key as the rest of the meeting API; the dashboard loads it as a "
        "blob rather than a public URL."
    ),
)
def meeting_audio(
    meeting_id: str,
    service: Annotated[MeetingService, Depends(get_meeting_service)],
) -> FileResponse:
    path, media_type = service.audio_source(meeting_id)
    return FileResponse(
        path,
        media_type=media_type,
        headers={"Cache-Control": "private, no-store"},
    )


@router.delete(
    "/{meeting_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a meeting",
    description=(
        "Hard-delete the meeting record, transcript/analysis artifacts, generated "
        "minutes and the stored audio (local files and the Supabase Storage object). "
        "Refused with 409 while the meeting is being processed."
    ),
)
def delete_meeting(
    meeting_id: str,
    service: Annotated[MeetingService, Depends(get_meeting_service)],
) -> Response:
    service.delete(meeting_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
