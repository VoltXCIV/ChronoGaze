"""The night sky behind pages without data: stars and real constellations, as in the ChronoGaze logo.

Never used behind the chart, a table or a form: a dot or a line there could be read as a swing or a date.
"""
from __future__ import annotations

import math

# stars: (right ascension in hours, declination in degrees, size 1-3); lines: pairs of star indexes
CONSTELLATIONS: dict[str, dict] = {
    "orion": {
        "stars": [(5.919, 7.41, 3), (5.419, 6.35, 2), (5.533, -.3, 2), (5.604, -1.2, 2), (5.679, -1.94, 2), (5.796, -9.67, 2),
                  (5.242, -8.2, 3), (5.585, 9.93, 1)],
        "lines": [(0, 7), (7, 1), (0, 4), (1, 2), (2, 3), (3, 4), (4, 5), (2, 6)]},
    "dipper": {
        "stars": [(11.062, 61.75, 3), (11.031, 56.38, 2), (11.897, 53.69, 2), (12.257, 57.03, 1), (12.9, 55.96, 3),
                  (13.399, 54.93, 2), (13.792, 49.31, 2)],
        "lines": [(0, 1), (1, 2), (2, 3), (3, 0), (3, 4), (4, 5), (5, 6)]},
    "cassiopeia": {
        "stars": [(.153, 59.15, 2), (.675, 56.54, 3), (.945, 60.72, 2), (1.43, 60.24, 2), (1.907, 63.67, 1)],
        "lines": [(0, 1), (1, 2), (2, 3), (3, 4)]},
    "leo": {
        "stars": [(10.139, 11.97, 3), (10.122, 16.76, 1), (10.333, 19.84, 2), (10.278, 23.42, 1), (9.879, 26.01, 1),
                  (9.764, 23.77, 2), (11.235, 20.52, 2), (11.818, 14.57, 3), (11.237, 15.43, 1)],
        "lines": [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (2, 6), (6, 7), (7, 8), (8, 0), (6, 8)]},
    "scorpius": {
        "stars": [(16.091, -19.81, 2), (16.006, -22.62, 2), (15.981, -26.11, 1), (16.353, -25.59, 1), (16.49, -26.43, 3),
                  (16.598, -28.22, 1), (16.836, -34.29, 2), (16.864, -38.05, 1), (16.91, -42.36, 1), (17.203, -43.24, 1),
                  (17.622, -43, 2), (17.793, -40.13, 1), (17.708, -39.03, 1), (17.56, -37.1, 3)],
        "lines": [(0, 1), (1, 2), (1, 3), (3, 4), (4, 5), (5, 6), (6, 7), (7, 8), (8, 9), (9, 10), (10, 11), (11, 12), (12, 13)]},
}
STAR, LINE, RING = "#EED49C", "#BF9F75", "#5C6190"      # the logo's gold and bronze; rings in the theme's blue

FULL = [("dipper", 250, 150, 250), ("cassiopeia", 1130, 120, 170), ("orion", 1260, 430, 150), ("scorpius", 210, 560, 200),
        ("leo", 1010, 660, 210)]
STRIP = [("dipper", 250, 43, 112), ("cassiopeia", 450, 42, 72)]


def _star(x: float, y: float, r: float) -> str:
    """A four-pointed star like the ones in the logo."""
    q = r * .16
    points = [(x, y - r), (x + q, y - q), (x + r, y), (x + q, y + q), (x, y + r), (x - q, y + q), (x - r, y), (x - q, y - q)]
    return '<path d="M' + "L".join(f"{a:.1f} {b:.1f}" for a, b in points) + 'Z"/>'


def _constellation(name: str, cx: float, cy: float, width: float) -> str:
    """Centred on (cx, cy); east is on the left, as seen in the sky."""
    stars, lines = CONSTELLATIONS[name]["stars"], CONSTELLATIONS[name]["lines"]
    k = 15 * math.cos(math.radians(sum(s[1] for s in stars) / len(stars)))
    xs, ys = [-s[0] * k for s in stars], [-s[1] for s in stars]
    scale = width / max(max(xs) - min(xs), .8 * (max(ys) - min(ys)))
    x0, y0 = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    at = [(cx + (x - x0) * scale, cy + (y - y0) * scale) for x, y in zip(xs, ys)]
    size = max(.7, min(1.25, width / 150))
    out = []
    for a, b in lines:
        (ax, ay), (bx, by) = at[a], at[b]
        length = math.hypot(bx - ax, by - ay)
        gap = min(.28 * length, 8 * size) / length           # the line stops short of its stars
        ux, uy = (bx - ax) * gap, (by - ay) * gap
        out.append(f'<path d="M{ax + ux:.1f} {ay + uy:.1f}L{bx - ux:.1f} {by - uy:.1f}" fill="none" stroke="{LINE}" opacity=".6"/>')
    return "".join(out) + "".join(_star(x, y, (0, 4, 6, 9)[s[2]] * size) for (x, y), s in zip(at, stars))


def sky_svg(width: int, height: int, place: list[tuple[str, float, float, float]], seed: int = 7, stars: int = 60,
            rings: tuple[float, float, list[float]] | None = None, css: str = "") -> str:
    """`place`: (constellation, centre x, centre y, width). `rings`: (centre x, centre y, radii) of the orbits.
    The scattered stars are the same for the same seed."""
    state = seed

    def rnd() -> float:
        nonlocal state
        state = state * 16807 % 2147483647
        return state / 2147483647
    dots = "".join(f'<circle cx="{rnd() * width:.0f}" cy="{rnd() * height:.0f}" r="{.6 + rnd() * 1.3:.1f}" '
                   f'opacity="{.25 + rnd() * .5:.2f}"/>' for _ in range(stars))
    orbits = "" if not rings else f'<g fill="none" stroke="{RING}" stroke-width="1.5">' + "".join(
        f'<circle cx="{rings[0]}" cy="{rings[1]}" r="{r}" opacity="{.42 - .07 * i:.2f}"/>' for i, r in enumerate(rings[2])) + "</g>"
    return (f'<svg class="cg-sky {css}" viewBox="0 0 {width} {height}" preserveAspectRatio="xMidYMid slice" aria-hidden="true">'
            f'{orbits}<g fill="{STAR}">{dots}{"".join(_constellation(*p) for p in place)}</g></svg>')


def full_sky() -> str:
    """For the login page and the pages that are not built yet: orbits around the logo, constellations around them."""
    return sky_svg(1440, 780, FULL, stars=130, rings=(720, 360, [250, 350, 470, 610, 770]))


def strip_sky() -> str:
    """The quiet right end of the two menu rows on a wide screen."""
    return sky_svg(620, 86, STRIP, seed=11, stars=34, css="cg-strip")
