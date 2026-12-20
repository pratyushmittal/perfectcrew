"""Human avatar index assignment (rendered on the frontend by `static/avatars.js`)."""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Iterable

AVATAR_COUNT = 24


def choose_avatars(used: Iterable[int], count: int) -> list[int]:
    """Pick `count` avatar IDs, preferring unused faces and randomizing ties."""
    counts = Counter(i % AVATAR_COUNT for i in used)
    pool = list(range(AVATAR_COUNT))
    random.shuffle(pool)

    chosen: list[int] = []
    for _ in range(count):
        avatar_id = min(pool, key=lambda idx: counts[idx])
        chosen.append(avatar_id)
        counts[avatar_id] += 1
    return chosen
