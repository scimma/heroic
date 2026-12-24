"""The fields of view of telescope pointings, and searches of them

Fields are stored as geography, which handles fields that cross RA 0/360 or cover a pole. PostGIS stores an RA over
180 degrees as the longitude RA - 360, so RAs are passed to it from 0 to 360 without converting them.
"""
import astropy.units as u
import numpy as np
from astropy.coordinates import offset_by
from django.contrib.gis.geos import Point, Polygon


def sky_field(ra: float, dec: float, footprint: Polygon) -> Polygon:
    """The field a footprint covers when pointed at ra, dec

    Parameters:
        ra, dec: The pointing in degrees
        footprint: Polygon of offsets in degrees east and north of the footprint's center, at a position angle of 0
    Returns:
        Polygon of the field on the sky, with each of the footprint's vertices at its offset's distance and direction
        from ra, dec
    """
    x, y = np.array(footprint.exterior_ring.coords).T
    # Each vertex's offset as a distance, and a position angle east of north
    ras, decs = offset_by(ra * u.deg, dec * u.deg, np.arctan2(x, y) * u.rad, np.hypot(x, y) * u.deg)
    return Polygon(list(zip(ras.deg, decs.deg)), srid=4326)


def filter_field_contains(queryset, ra: float, dec: float):
    """Filter telescope pointings to those whose field contains ra, dec"""
    return queryset.filter(field__covers=Point(ra, dec, srid=4326))
