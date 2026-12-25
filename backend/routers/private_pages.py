"""Private admin pages and tools: admin-only API (2026-12).

GET  /api/admin/private-pages                              active page of every name (no html)
POST /api/admin/private-pages                              upload a new version (becomes active)
GET  /api/admin/private-pages/{slug}                       the active version, with its html
GET  /api/admin/private-pages/{slug}/versions              versions, newest first
POST /api/admin/private-pages/{slug}/versions/{id}/activate switch an earlier version back on

Same rule as the company pages: every route answers 404 "Not found" to anyone
who is not the admin (AdminAuthMiddleware first, then the check here), and
responses carry no-store and noindex headers. No content is in the repository.
"""
from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from routers.company_pages import admin_only
from services import private_pages as pp

router = APIRouter(prefix="/admin/private-pages")

_NOT_FOUND = HTTPException(status_code=404, detail="Not found")


@router.get("")
def list_private_pages(who: str = Depends(admin_only), db: Session = Depends(get_db)):
    return pp.list_pages(db)


@router.post("")
def upload_private_page(payload: dict = Body(...), who: str = Depends(admin_only),
                        db: Session = Depends(get_db)):
    try:
        clean = pp.validate_page(payload)
        version = pp.save_page(db, clean, uploaded_by=who)
    except pp.PageError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return {"ok": True, "version": version}


@router.get("/{slug}/versions")
def list_page_versions(slug: str, who: str = Depends(admin_only), db: Session = Depends(get_db)):
    return {"versions": pp.list_versions(db, slug)}


@router.post("/{slug}/versions/{version_id}/activate")
def activate_page_version(slug: str, version_id: int, who: str = Depends(admin_only),
                          db: Session = Depends(get_db)):
    version = pp.activate_version(db, slug, version_id)
    if version is None:
        raise _NOT_FOUND
    return {"ok": True, "version": version}


@router.get("/{slug}")
def get_private_page(slug: str, who: str = Depends(admin_only), db: Session = Depends(get_db)):
    page = pp.get_page(db, slug)
    if page is None:
        raise _NOT_FOUND
    return page
