"""SVG icons of the image viewer."""

from __future__ import annotations

_SVG = (
    '<svg viewBox="0 0 16 16" width="16" height="16" fill="none" '
    'stroke="currentColor" stroke-width="1.4" stroke-linejoin="round" '
    'stroke-linecap="round">{}</svg>'
)

# interpolation switch: pixels (nearest) and a smooth gradient (linear)
INTERP_NEAREST = _SVG.format(
    '<path d="M2 2H6V6H2ZM10 2H14V6H10ZM6 6H10V10H6ZM2 10H6V14H2ZM10 10H14V14H10Z" '
    'fill="currentColor" stroke="none"/>'
)
INTERP_LINEAR = (
    '<svg viewBox="0 0 16 16" width="16" height="16"><defs>'
    '<radialGradient id="himena-interp-grad"><stop offset="0" stop-color="currentColor"'
    ' stop-opacity="1"/><stop offset="1" stop-color="currentColor" stop-opacity="0"/>'
    '</radialGradient></defs><circle cx="8" cy="8" r="7" '
    'fill="url(#himena-interp-grad)"/></svg>'
)
