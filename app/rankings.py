# -*- coding: utf-8 -*-
"""Compatibility facade; new code belongs in :mod:`jim`."""

from jim import *  # noqa: F401,F403
from jim.service import (  # noqa: F401
    _fetch,
    _remote_targets,
    _journal_index,
    _latest_editions,
    _match_records,
    _rank,
    _sources,
)
