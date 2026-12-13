"""Pure vector drawing, with no catalog or network."""
import math,re,unicodedata
from xml.sax.saxutils import escape

def normalize(value):
    value = ''.join(c for c in unicodedata.normalize('NFD', str(value)).lower() if not unicodedata.combining(c))
    return re.sub(r'\s+', ' ', value.replace("'", '').replace('’', '')).strip()


def project(lon, lat):
    lat = max(-85, min(85, lat))
    return lon, -math.degrees(math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)))


def polygons(geometry):
    return [geometry['coordinates']] if geometry['type'] == 'Polygon' else geometry['coordinates']


def area(ring):
    points = [project(*p) for p in ring]
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:])))


def numbered_markers(positions):
    badges = []
    guides = []
    labels = []
    for rank, (x, y) in enumerate(positions, 1):
        bx, by = x, y
        if any(math.hypot(x - px, y - py) < 25 for px, py in badges):
            # Separate coincident GPS markers while retaining their true positions.
            for distance in range(28, 280, 24):
                candidates = ((x + distance * math.cos(angle), y + distance * math.sin(angle))
                              for angle in (i * math.tau / 8 for i in range(8)))
                candidate = next(((u, v) for u, v in candidates
                                  if 38 <= u <= 1162 and 84 <= v <= 736
                                  and all(math.hypot(u - px, v - py) >= 25 for px, py in badges)), None)
                if candidate:
                    bx, by = candidate
                    break
        badges.append((bx, by))
        if (bx, by) != (x, y):
            guides.append(f'<path d="M{x:.2f},{y:.2f}L{bx:.2f},{by:.2f}" stroke="#21475c" stroke-width="1.5"/><circle cx="{x:.2f}" cy="{y:.2f}" r="3" fill="#21475c"/>')
        labels.append(f'<circle cx="{bx:.2f}" cy="{by:.2f}" r="12" fill="#17475a" stroke="#fff" stroke-width="1.5"/>'
                      f'<text data-point-number="{rank}" x="{bx:.2f}" y="{by+4:.2f}" text-anchor="middle" font-size="12" font-weight="bold" fill="#fff">{rank}</text>')
    return guides + labels


def place_region_labels(candidates, occupied=(), *, bottom=706, limit=32):
    """Deterministic label placement in final SVG pixels, not geographic degrees."""
    used = list(occupied)
    placed = []
    for code, name, short, x, y, _, _ in sorted(candidates, key=lambda c: (-c[5], -c[6], c[0])):
        if len(placed) == limit:
            break
        for label in dict.fromkeys((name, short)):
            if not label:
                continue
            # Conservative advance for 13px monospace, with extra space for wide glyphs
            # and font substitution during PDF/PNG rasterization.
            cells = sum(2 if unicodedata.east_asian_width(ch) in ('W', 'F') else 1
                        for ch in label if not unicodedata.combining(ch))
            half = cells * 4.7 + 5
            box = (x - half, y - 17, x + half, y + 6)
            if box[0] < 31 or box[1] < 77 or box[2] > 1169 or box[3] > bottom:
                continue
            if any(box[0] < right and box[2] > left and box[1] < lower and box[3] > upper
                   for left, upper, right, lower in used):
                continue
            used.append(box)
            placed.append((code, label, x, y, box))
            break
    return placed


def render_svg(title, features, cities=(), *, country_crop=False, region_labels=False, values=None, points=(), attribution='', bounds=None, number_points=False, label_mode='auto'):
    values = values or {}
    maximum = max(values.values(), default=0)
    if bounds is not None:
        west, south, east, north = bounds
        extent = [project(west, south), project(east, north)]
    else:
        rings = [ring for feature in features for polygon in polygons(feature['geometry']) for ring in polygon]
        crop = max((polygon[0] for feature in features for polygon in polygons(feature['geometry'])), key=area) if country_crop else None
        extent = [project(*p) for ring in ([crop] if crop else rings) for p in ring]
    x0, x1 = min(p[0] for p in extent), max(p[0] for p in extent)
    y0, y1 = min(p[1] for p in extent), max(p[1] for p in extent)
    min_span = 1e-9 if bounds is not None else .01
    scale = min(1120 / max(x1 - x0, min_span), 650 / max(y1 - y0, min_span))
    ox, oy = 600 - (x0 + x1) * scale / 2, 425 - (y0 + y1) * scale / 2

    def point(lon, lat):
        x, y = project(lon, lat)
        return x * scale + ox, y * scale + oy

    body = []
    map_labels = []
    for feature in features:
        geometry = polygons(feature['geometry'])
        if bounds is not None:
            outer_points = [p for polygon in geometry for p in polygon[0]]
            longitudes, latitudes = zip(*outer_points)
            if max(longitudes) < west or min(longitudes) > east or max(latitudes) < south or min(latitudes) > north:
                continue
        commands = []
        for polygon in geometry:
            for ring in polygon:
                pts = [point(*p) for p in ring]
                commands.append('M' + 'L'.join(f'{x:.3f},{y:.3f}' for x, y in pts) + 'Z')
        code = str(feature.get('code') or feature.get('uf'))
        ratio = values.get(code, 0) / max(1, maximum)
        fill = f'rgb({int(225-190*ratio)},{int(239-105*ratio)},{int(235-90*ratio)})' if code in values else '#e5eee9'
        label = feature['name'] + (': ' + str(values[code]) if code in values else '')
        body.append(f'<path data-region="{escape(code)}" d="{"".join(commands)}" fill="{fill}" stroke="#657f85" stroke-width=".8" fill-rule="evenodd"><title>{escape(label)}</title></path>')
        in_window = bounds is None or (west <= feature['longitude'] <= east and south <= feature['latitude'] <= north)
        if in_window and label_mode != 'none' and (code in values or (region_labels and not values and not points)):
            x, y = point(feature['longitude'], feature['latitude'])
            short = str(feature.get('uf') or code)
            if not re.fullmatch(r'[A-Z]{2,3}', short):
                short = ''
            name = label if code in values and len(values) <= 12 else feature['name'] if code in values else short
            region_size = max(area(polygon[0]) for polygon in geometry)
            map_labels.append((code, name, short, x, y, values.get(code, 0), region_size))
    occupied = []
    for feature in cities:
        x, y = point(feature['longitude'], feature['latitude'])
        occupied.append((x-6, y-6, x+6, y+6))
    for item in points:
        x, y = point(item['longitude'], item['latitude'])
        occupied.append((x-8, y-8, x+8, y+8))
    # Numbered GPS maps already carry their own visible identifiers; keep their
    # reserved callout space free and leave territory names in the legend.
    visible = [] if number_points and points else place_region_labels(map_labels, occupied)
    for code, label, x, y, (left, upper, right, lower) in visible:
        body.append(f'<rect x="{left:.2f}" y="{upper+2:.2f}" width="{right-left:.2f}" '
                    f'height="{lower-upper-4:.2f}" fill="#f1f6f8" fill-opacity=".90"/>')
        body.append(f'<text data-region-label="{escape(code)}" x="{x:.2f}" y="{y:.2f}" text-anchor="middle" '
                    f'font-family="monospace" font-size="13" font-weight="bold" fill="#102b3b">{escape(label)}</text>')
    for city in cities:
        x, y = point(city['longitude'], city['latitude'])
        body.append(f'<circle data-ibge="{city["ibge_code"]}" cx="{x:.3f}" cy="{y:.3f}" r="2" fill="#007c91"><title>{escape(city["name"])}/{city["state"]} · IBGE {city["ibge_code"]}</title></circle>')
    if number_points:
        body.extend(numbered_markers(point(item['longitude'], item['latitude']) for item in points))
    else:
        for item in points:
            x,y=point(item['longitude'],item['latitude'])
            body.append(f'<circle cx="{x:.3f}" cy="{y:.3f}" r="4" fill="#b53e19" stroke="#fff"><title>{escape(str(item.get("label") or "GPS fornecido"))}</title></circle>')
    if values:
        body.append(f'<text x="30" y="728" font-size="14" fill="#173247">Valor: 0 a {maximum}; sem dado: neutro. {len(values)} regiões quantificadas.</text>')
    note = ('Sedes municipais de referência; não são limites municipais nem GPS de clientes.' if cities
            else 'Fronteiras públicas; valores/GPS fornecidos pelo chamador.' if values or points else 'Base cartográfica pública; sem dados ou quantidades de clientes.')
    if country_crop:
        note += ' Enquadramento na parte principal do país; geometrias completas no catálogo.'
    heading = f'<text x="32" y="45" font-family="sans-serif" font-size="25" fill="#173247">{escape(title)}</text>'
    # The PNG backend does not consistently apply SVG clip paths to polygons.
    frame = ('<path fill="#edf5fa" d="M0 0H1200V70H0ZM0 750H1200V800H0Z'
             'M0 70H24V750H0ZM1176 70H1200V750H1176Z"/>' + heading) if bounds is not None else ''
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 800" role="img">'
           f'<title>{escape(title)}</title><rect width="1200" height="800" fill="#edf5fa"/>'
           + (heading if bounds is None else '') +
           '<defs><clipPath id="map"><rect x="24" y="70" width="1152" height="680"/></clipPath></defs>'
           '<g clip-path="url(#map)" font-family="sans-serif">' + ''.join(body) + '</g>' + frame +
           f'<text x="24" y="778" font-family="sans-serif" font-size="12" fill="#36545b">{escape(note)}</text>'
           f'<text x="24" y="795" font-family="sans-serif" font-size="10" fill="#36545b">{escape(str(attribution)[:180])}</text></svg>\n')
    return svg, {'projection': 'Mercator-clamped-85', 'scale': scale, 'offsetX': ox, 'offsetY': oy,
                 'viewBox': [0, 0, 1200, 800], 'crop': 'bounds' if bounds is not None else 'principal' if country_crop else 'all',
                 'visibleRegionLabels': [code for code, *_ in visible]}
