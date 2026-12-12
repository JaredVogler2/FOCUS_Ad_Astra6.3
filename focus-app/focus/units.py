"""Dimensions on either side of the duration and crew calculation."""

from typing import NewType

ElapsedMinutes = NewType("ElapsedMinutes", int)
PersonMinutes = NewType("PersonMinutes", int)


def effort_from_elapsed_and_crew(elapsed: ElapsedMinutes, crew_size: int) -> PersonMinutes:
    if type(elapsed) is not int or elapsed < 0 or type(crew_size) is not int or crew_size < 1:
        raise ValueError("INVALID_WORK_UNITS")
    return PersonMinutes(elapsed * crew_size)
