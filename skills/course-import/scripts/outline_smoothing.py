"""Denoise source contours in metres without moving strategic land cover."""
import math
import numpy as np
from shapely.geometry import Polygon


def _cores(polygon, radius):
    core = polygon.buffer(-radius)
    parts = [core] if core.geom_type == 'Polygon' else list(getattr(core, 'geoms', []))
    return [p for p in parts if p.area >= max(4, radius * radius)]


def _same_necks(source, candidate):
    for radius in (1, 2, 3):
        before, after = _cores(source, radius), _cores(candidate, radius)
        if len(before) != len(after):
            return False
        pairs = [sum(a.intersection(b).area > min(a.area, b.area)*.5 for b in after) for a in before]
        reverse = [sum(a.intersection(b).area > min(a.area, b.area)*.5 for a in before) for b in after]
        if any(n != 1 for n in pairs+reverse):
            return False
    return True


def clean_outline(points, max_points=256, *, sigma_m=2.0, max_shift_m=2.5,
                  max_area_change=.03, sample_spacing_m=.5, simplify_m=.15):
    """Return a staged shape and measurable decision; uncertain inputs survive."""
    source = Polygon([(p['x'], p['z']) for p in points])
    base = {'sourcePoints': len(points), 'sigmaMeters': sigma_m,
            'maxShiftMeters': max_shift_m, 'maxAreaChangeFraction': max_area_change}
    def unchanged(reason):
        return {'shape': points, 'correction': {**base, 'status': 'unchanged', 'reason': reason}}
    if not source.is_valid or source.area <= 4 or source.interiors:
        return unchanged('invalid, degenerate or island-bearing source requires review')
    count = max(16, math.ceil(source.length/sample_spacing_m))
    spacing = source.length/count
    samples = np.array([[p.x, p.y] for p in
                        (source.exterior.interpolate(i*spacing) for i in range(count))])
    reasons = set()
    for factor in (1, .75, .5):
        sigma = sigma_m*factor
        radius = max(1, math.ceil(3*sigma/spacing))
        shifts = range(-radius, radius+1)
        weights = np.array([math.exp(-.5*(i*spacing/sigma)**2) for i in shifts])
        weights /= weights.sum()
        smoothed = sum(np.roll(samples, i, axis=0)*w for i, w in zip(shifts, weights))
        curve = Polygon(smoothed)
        for tolerance in (simplify_m, .22, .3, .4, .55, .7):
            trial = curve.simplify(tolerance, preserve_topology=True)
            shape = [{'x': round(x, 2), 'z': round(z, 2)} for x, z in list(trial.exterior.coords)[:-1]]
            if not 4 <= len(shape) <= max_points:
                reasons.add('vertex budget'); continue
            trial = Polygon([(p['x'], p['z']) for p in shape])
            if not trial.is_valid or trial.interiors:
                reasons.add('topology'); continue
            displacement = source.boundary.hausdorff_distance(trial.boundary)
            area_change = abs(trial.area/source.area-1)
            changed = source.symmetric_difference(trial).area/source.area
            if displacement > max_shift_m or area_change > max_area_change or changed > max_area_change*2:
                reasons.add('displacement or area guard'); continue
            if not _same_necks(source, trial):
                reasons.add('neck topology guard'); continue
            return {'shape': shape, 'correction': {**base, 'status': 'cleaned',
                    'reason': 'bounded perimeter denoising', 'effectiveSigmaMeters': sigma,
                    'simplifyMeters': tolerance, 'candidatePoints': len(shape),
                    'sourceAreaSquareMeters': source.area, 'candidateAreaSquareMeters': trial.area,
                    'boundaryDisplacementMeters': displacement, 'areaChangeFraction': area_change,
                    'symmetricDifferenceFraction': changed, 'neckTopologyPreserved': True}}
    return unchanged('; '.join(sorted(reasons)))
