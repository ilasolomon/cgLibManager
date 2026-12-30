"""Standing a model upright when its file was read with the wrong side up. A turn is a short text such as "x90 z180": first which side goes up, then where the front looks, in steps of 90 degrees.
Seen from the front, with height as Z: x90 tips the top forward (what a file needs that was made with Y up and read as Z up), x-90 tips it back, x180 is upside down, y90 lays it on its right side, y-90 on its left. z turns it on the spot."""
import re

from .base import Problem

UPS = ('', 'x90', 'x-90', 'x180', 'y90', 'y-90')
FRONTS = ('', 'z90', 'z180', 'z270')
WORDS = {'x90': 'tipped forward', 'x-90': 'tipped back', 'x180': 'turned upside down', 'y90': 'laid on its right side', 'y-90': 'laid on its left side',
         'z90': 'turned a quarter to the right', 'z180': 'turned half round', 'z270': 'turned a quarter to the left'}
ONE = ((1, 0, 0), (0, 1, 0), (0, 0, 1))


def times(a, b):
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)) for i in range(3))


def matrix(t):
    """rows of whole numbers; height is Z, the front looks along -Y"""
    M = ONE
    for w in str(t).split():
        m = re.fullmatch(r'([xyz])(-?\d{1,3})', w)
        if not m or int(m[2]) % 90:
            raise Problem(f'"{t}" is not a turn')
        c, s = ((1, 0), (0, 1), (-1, 0), (0, -1))[int(m[2]) // 90 % 4]
        M = times({'x': ((1, 0, 0), (0, c, -s), (0, s, c)), 'y': ((c, 0, s), (0, 1, 0), (-s, 0, c)), 'z': ((c, -s, 0), (s, c, 0), (0, 0, 1))}[m[1]], M)
    return M


ALL = {matrix(f'{u} {f}'): f'{u} {f}'.strip() for f in reversed(FRONTS) for u in reversed(UPS)}         # every way a model can stand


def clean(t):
    """the shortest text for a turn; a Problem when it is none"""
    return ALL[matrix(t)]


def join(a, b):
    """first a, then b"""
    return clean(f'{a} {b}')


def level(t):
    """what is up stays up"""
    return matrix(t)[2] == (0, 0, 1)


def sizes(t, w, h, d):
    """width, height and depth after the turn"""
    return tuple(sum(abs(k) * v for k, v in zip(matrix(t)[r], (w, d, h))) for r in (0, 2, 1))


def text(t):
    return ', '.join(WORDS[w] for w in clean(t).split())
