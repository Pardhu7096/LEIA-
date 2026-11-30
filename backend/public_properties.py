"""Anonymous property details. Staff records and exact property pins remain private."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel

from database import get_connection
from property_models import Amenity, FacingDirection, Source

router = APIRouter(prefix="/properties", tags=["Public properties"])


class PublicPropertyPhoto(BaseModel):
    id: UUID
    room: str
    image: str


class PublicPropertyDetail(BaseModel):
    id: UUID
    title: str
    location: str
    price: int | None
    bedrooms: int | None
    area_sqft: float | None
    property_type: Literal["flat", "independent_house", "plot"]
    facing: FacingDirection | None
    amenities: list[Amenity]
    amenity_source: Source
    image: str | None
    gallery: list[PublicPropertyPhoto]


@router.get("/{property_id:uuid}", response_model=PublicPropertyDetail, responses={
    404: {"description": "Property not found"},
})
def get_public_property(property_id: UUID, response: Response):
    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT p.id, p.title, concat_ws(', ', p.locality, p.city) AS location,
                   p.price, p.bedrooms, p.area_sqft::double precision AS area_sqft,
                   p.property_type, p.facing, p.amenities, p.project_source AS amenity_source,
                   '/property-media/' || coalesce(gallery_cover.id, cover.id) AS image,
                   coalesce((
                       SELECT jsonb_agg(jsonb_build_object(
                           'id', photo.id, 'room', photo.room,
                           'image', '/property-media/' || photo.id
                       ) ORDER BY photo.uploaded_at, photo.id)
                       FROM public.property_media AS photo
                       WHERE photo.property_id = p.id AND photo.kind = 'photo'
                   ), '[]'::jsonb) AS gallery
            FROM public.properties AS p
            LEFT JOIN public.property_media AS gallery_cover
                ON gallery_cover.property_id = p.id AND gallery_cover.is_gallery_cover
            LEFT JOIN public.property_media AS cover
                ON cover.property_id = p.id AND cover.kind = 'cover'
            WHERE p.id = %s AND p.status = 'approved' AND p.availability = 'available'
            """,
            (property_id,),
        ).fetchone()

    if row is None:
        raise HTTPException(404, "Property not found.", headers={"Cache-Control": "no-store"})

    response.headers["Cache-Control"] = "no-store"
    return row
