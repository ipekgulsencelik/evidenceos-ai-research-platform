"""Explicitly consented research-content extraction from a local PDF."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile

from evidenceos.application.use_cases.literature import ExtractLiteratureProfile
from evidenceos.domain.entities.literature import LiteratureProfile
from evidenceos.domain.ports.document import DocumentTextExtractor
from evidenceos.domain.ports.literature import LiteratureAnalyst
from evidenceos.infrastructure.providers.groq_literature import GroqLiteratureAnalyst
from evidenceos.infrastructure.providers.pypdf_document import (
    MAX_PDF_BYTES,
    PdfTooLarge,
)
from evidenceos.presentation.api.literature_schemas import LiteratureProfileResponse
from evidenceos.presentation.api.rate_limits import high_cost

router = APIRouter(prefix="/literature", tags=["literature"])


def get_literature_analyst(request: Request) -> LiteratureAnalyst:
    return GroqLiteratureAnalyst(
        request.app.state.http_client,
        request.app.state.settings.groq_api_key,
        request.app.state.settings.groq_model,
    )


def get_pdf_extractor(request: Request) -> DocumentTextExtractor:
    extractor: DocumentTextExtractor = request.app.state.pdf_extractor
    return extractor


async def extract_pdf_profile(
    request: Request,
    file: UploadFile,
    share_excerpts_with_ai: bool,
    extractor: DocumentTextExtractor,
    analyst: LiteratureAnalyst,
) -> LiteratureProfile:
    if not share_excerpts_with_ai:
        raise HTTPException(
            status_code=422,
            detail="Explicit consent is required before selected PDF excerpts go to Groq",
        )
    length = request.headers.get("content-length")
    if length and length.isdecimal() and int(length) > MAX_PDF_BYTES + 16384:
        raise PdfTooLarge("PDF upload exceeds the 8 MiB limit")
    try:
        data = await file.read(MAX_PDF_BYTES + 1)
    finally:
        await file.close()
    document = await asyncio.to_thread(extractor.extract, data, file.filename or "")
    return await ExtractLiteratureProfile(analyst).execute(document)


@router.post("/analyze-pdf", response_model=LiteratureProfileResponse, dependencies=[high_cost()])
async def analyze_pdf(
    request: Request,
    file: Annotated[UploadFile, File()],
    share_excerpts_with_ai: Annotated[bool, Form()],
    extractor: Annotated[DocumentTextExtractor, Depends(get_pdf_extractor)],
    analyst: Annotated[LiteratureAnalyst, Depends(get_literature_analyst)],
) -> LiteratureProfileResponse:
    profile = await extract_pdf_profile(request, file, share_excerpts_with_ai, extractor, analyst)
    return LiteratureProfileResponse.from_entity(profile)
