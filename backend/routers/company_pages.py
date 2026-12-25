"""Private company pages: admin-only API (2026-12).

GET  /api/admin/company-pages                       list of companies (active upload)
GET  /api/admin/company-pages/{ticker}              one finished page (+ ?data=1 for its data)
GET  /api/admin/company-pages/bundles               uploads, newest first
POST /api/admin/company-pages/bundles               upload a new set (becomes active)
POST /api/admin/company-pages/bundles/{id}/activate switch an earlier upload back on

Every route answers 404 "Not found" to anyone who is not the admin: signed
out, a normal signed-in user, a wrong or expired token. The same 404 comes
first from AdminAuthMiddleware (all of /api/admin/*); the check here repeats
it so the routes stay closed even if that middleware is ever moved.
Responses carry no-store and noindex headers. No page content is in this
file or anywhere in the repository; it is uploaded data (services/company_pages.py).
"""
from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from database import get_db
from middleware.auth import _is_admin_request
from services import company_pages as cp

router = APIRouter(prefix="/admin/company-pages")

_NOT_FOUND = HTTPException(status_code=404, detail="Not found")


def admin_only(request: Request, response: Response) -> str:
    """Return who is asking ("user:<id>" or "admin-secret"); 404 for everyone else."""
    if not _is_admin_request(request):
        raise _NOT_FOUND
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    if request.headers.get("X-Admin-Secret"):
        return "admin-secret"
    try:
        from auth import get_current_user
        token = request.headers.get("Authorization", "")[7:].strip()
        return f"user:{get_current_user(token).get('user_id')}"
    except Exception:
        return "admin"


@router.get("")
def list_company_pages(who: str = Depends(admin_only), db: Session = Depends(get_db)):
    return cp.list_companies(db)


@router.get("/bundles")
def list_uploads(who: str = Depends(admin_only), db: Session = Depends(get_db)):
    return {"bundles": cp.list_bundles(db)}


@router.post("/bundles")
def upload_bundle(payload: dict = Body(...), who: str = Depends(admin_only),
                  db: Session = Depends(get_db)):
    try:
        clean = cp.validate_bundle(payload)
        bundle = cp.save_bundle(db, clean, uploaded_by=who)
    except cp.BundleError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return {"ok": True, "bundle": bundle}


@router.post("/bundles/{bundle_id}/activate")
def activate_upload(bundle_id: int, who: str = Depends(admin_only),
                    db: Session = Depends(get_db)):
    bundle = cp.activate_bundle(db, bundle_id)
    if bundle is None:
        raise _NOT_FOUND
    return {"ok": True, "bundle": bundle}


@router.get("/{ticker}")
def get_company_page(ticker: str, data: int = 0, who: str = Depends(admin_only),
                     db: Session = Depends(get_db)):
    page = cp.get_company(db, ticker, with_data=bool(data))
    if page is None:
        raise _NOT_FOUND
    return page
