"""ZERVAN PQC R3 clean replacement — B2 candidate. Single suite 0x0001. No classical elliptic-curve algorithms."""
from . import constants  # noqa: F401
from .constants import REGISTERED_SUITES, SUITE

if REGISTERED_SUITES != (SUITE,):
    raise RuntimeError("suite registry must contain exactly suite 0x0001")
