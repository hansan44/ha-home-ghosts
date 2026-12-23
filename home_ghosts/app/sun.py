"""Approximate solar elevation (error well below one degree)."""
from math import asin, atan2, cos, degrees, radians, sin


def elevation(ts, lat, lon):
    n = ts / 86400 + 2440587.5 - 2451545.0
    mean_lon = 280.460 + 0.9856474 * n
    g = radians(357.528 + 0.9856003 * n)
    ecl = radians(mean_lon + 1.915 * sin(g) + 0.020 * sin(2 * g))
    tilt = radians(23.439 - 0.0000004 * n)
    ra = atan2(cos(tilt) * sin(ecl), cos(ecl))
    dec = asin(sin(tilt) * sin(ecl))
    sidereal = radians((280.46061837 + 360.98564736629 * n + lon) % 360)
    hour = sidereal - ra
    lat = radians(lat)
    return degrees(asin(sin(lat) * sin(dec) + cos(lat) * cos(dec) * cos(hour)))
