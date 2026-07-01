"""Virtual try-on contract (B-13/D-37). Source of truth for the mobile TS mirror.

The request is multipart (item_id form field + the body photo file), so only the RESPONSE is
modelled here. The body photo never appears in a schema — it's an UploadFile read in the handler,
EXIF-stripped, stored RF-first, and deleted right after the result is fetched.
"""

from __future__ import annotations

from pydantic import BaseModel


class TryOnOut(BaseModel):
    # Presigned URL of the generated result image (garment composited on the user's photo).
    # Short-lived (S3 presign TTL); the object itself is sensitive PD with a short retention.
    result_url: str
    # Remaining try-ons in today's per-user cost-guard window (D-37), for the UI to surface.
    remaining_today: int
