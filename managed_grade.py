"""Versioned per-video-clip creative luminance policy for managed RGB."""
import math


FIELD = 'managedGrade'
VERSION = 1
IMPLEMENTATION = 'managed-luminance-v1'
KNOTS = (0, 18, 100, 400, 1000)


def validate(value):
    """Return canonical settings. Call only when the clip field is present."""
    if not isinstance(value, dict):
        raise ValueError('Invalid managed luminance curve settings')
    version = value.get('version')
    if type(version) not in (int, float) or version != VERSION:
        raise ValueError('Unsupported managed luminance curve version')
    if set(value) != {'version', 'enabled', 'luminanceCurveNits'} or type(value['enabled']) is not bool:
        raise ValueError('Invalid managed luminance curve settings; provide an enable state and three outputs')
    outputs = value['luminanceCurveNits']
    if not isinstance(outputs, list) or len(outputs) != 3:
        raise ValueError('Managed luminance curve requires three output values in cd/m²')
    for knot, output in zip(KNOTS[1:-1], outputs):
        low, high = knot / 4, min(4 * knot, KNOTS[-1])
        if type(output) not in (int, float) or not low <= output <= high or not math.isfinite(output):
            raise ValueError(f'The {knot} cd/m² curve point needs a finite output from {low:g} to {high:g} cd/m²')
    if not outputs[0] <= outputs[1] <= outputs[2]:
        raise ValueError('Managed luminance curve outputs must be nondecreasing from left to right')
    return {'version': VERSION, 'enabled': value['enabled'], 'luminanceCurveNits': list(map(float, outputs))}


def for_clip(clip):
    if FIELD not in clip:
        return None
    if clip.get('kind') != 'video':
        raise ValueError('Managed luminance curves apply only to video clips')
    return validate(clip[FIELD])


def active_curve(clip):
    settings = for_clip(clip)
    if settings and settings['enabled']:
        outputs = tuple(settings['luminanceCurveNits'])
        if outputs != KNOTS[1:-1]:
            return outputs
    return None


def active(clip):
    return active_curve(clip) is not None


def float_filter(outputs, *, exposure=1, alpha=False):
    """Emit a straight RGB geq pass from a validated active curve."""
    # Express each segment as y = slope*x + intercept. Only the interior
    # branches divide by luminance. GEQ's registers are local to each slice.
    y = (0, *outputs, 1000)
    gain = '1'
    for i in reversed(range(1, len(KNOTS) - 1)):
        lo, hi = KNOTS[i:i + 2]
        slope = (y[i + 1] - y[i]) / (hi - lo)
        intercept = y[i] - slope * lo
        gain = f'if(lt(ld(0),{hi}),{slope!r}+({intercept!r})/ld(0),{gain})'
    gain = f'if(lte(ld(0),18),{outputs[0] / 18!r},{gain})'
    scale = f'*{exposure:.12g}' if exposure != 1 else ''
    setup = f'st(0,abs(26.27*r(X,Y)+67.80*g(X,Y)+5.93*b(X,Y)){scale});'
    expressions = [f"{plane}='{setup}{plane}(X,Y){scale}*{gain}'" for plane in 'rgb']
    if alpha:
        expressions.append("a='alpha(X,Y)'")
    return 'geq=' + ':'.join(expressions) + ':i=nearest'
