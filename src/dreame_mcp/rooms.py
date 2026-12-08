"""Room (segment) cleaning helpers.

The robot's saved map splits the floor into segments ("rooms"). Each segment
has a numeric id, an optional user-given name and a room type. Cleaning a room
is the MIoT action START_CUSTOM (siid 4, aiid 1) with two inputs:

    piid 1  (STATUS)               = 18 (SEGMENT_CLEANING)
    piid 10 (CLEANING_PROPERTIES)  = '{"selects":[[id, repeats, suction, water, 1], ...]}'

ref: custom_components/dreame_vacuum/dreame/device.py  clean_segment / start_custom
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

SEGMENT_CLEANING_STATUS = 18  # DreameVacuumStatus.SEGMENT_CLEANING
START_CUSTOM = (4, 1)  # DreameVacuumAction.START_CUSTOM
PIID_STATUS = 1  # DreameVacuumProperty.STATUS (4.1)
PIID_CLEANING_PROPERTIES = 10  # DreameVacuumProperty.CLEANING_PROPERTIES (4.10)

# ref: types.py SEGMENT_TYPE_CODE_TO_NAME (English) plus Russian/short aliases.
ROOM_TYPES: dict[int, tuple[str, ...]] = {
    0: ("Room", "комната"),
    1: ("Living Room", "гостиная", "зал", "living"),
    2: ("Primary Bedroom", "спальня", "основная спальня", "bedroom"),
    3: ("Study", "кабинет"),
    4: ("Kitchen", "кухня"),
    5: ("Dining Hall", "столовая", "dining"),
    6: ("Bathroom", "ванная", "ванна", "санузел", "туалет", "bath"),
    7: ("Balcony", "балкон", "лоджия"),
    8: ("Corridor", "коридор", "прихожая", "холл", "hall", "hallway"),
    9: ("Utility Room", "подсобка", "кладовая", "хозблок", "utility"),
    10: ("Closet", "гардероб", "гардеробная", "кладовка"),
    11: ("Meeting Room", "переговорная"),
    12: ("Office", "офис"),
    13: ("Fitness Area", "спортзал", "фитнес"),
    14: ("Recreation Area", "игровая", "зона отдыха"),
    15: ("Secondary Bedroom", "вторая спальня", "детская"),
}

SUCTION_LEVELS = {"quiet": 0, "standard": 1, "strong": 2, "turbo": 3}
WATER_LEVELS = {"low": 1, "medium": 2, "high": 3}

# DreameVacuumCleaningMode (Tasshack enum) and friendly aliases.
CLEANING_MODES = {"vacuum": 0, "mop": 1, "vacuum_and_mop": 2, "mop_after_vacuum": 3}
CLEANING_MODE_ALIASES = {
    "dry": "vacuum",
    "sweep": "vacuum",
    "sweeping": "vacuum",
    "\u0441\u0443\u0445\u0430\u044f": "vacuum",  # dry (ru)
    "wet": "mop",
    "mopping": "mop",
    "\u0432\u043b\u0430\u0436\u043d\u0430\u044f": "mop",  # wet (ru)
    "both": "vacuum_and_mop",
    "sweeping_and_mopping": "vacuum_and_mop",
    "mopping_after_sweeping": "mop_after_vacuum",
}
CLEANING_MODE_NAMES = {v: k for k, v in CLEANING_MODES.items()}
# CLEANING_MODE (4.23) on self-wash bases with mop lifting is a group value whose
# low two bits hold the mode, with vacuum and vacuum+mop swapped relative to the enum.
# ref: device.py _cleaning_mode_changed / _update_cleaning_mode / split_group_value
_LIFTING_MODE_TO_RAW = {0: 2, 1: 1, 2: 0, 3: 3}
_LIFTING_RAW_TO_MODE = {v: k for k, v in _LIFTING_MODE_TO_RAW.items()}


class RoomError(ValueError):
    """A room selector did not resolve to exactly one segment."""


@dataclass
class Room:
    id: int
    name: str
    type: int = 0
    custom_name: str | None = None
    neighbors: list[int] = field(default_factory=list)

    @property
    def aliases(self) -> list[str]:
        out = [self.name]
        if self.custom_name and self.custom_name != self.name:
            out.append(self.custom_name)
        if self.type:
            out.extend(ROOM_TYPES.get(self.type, ()))
        seen: list[str] = []
        for a in out:
            if a and a not in seen:
                seen.append(a)
        return seen

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "type": ROOM_TYPES.get(self.type, ("Room",))[0],
            "aliases": self.aliases,
            "neighbors": self.neighbors,
        }


def rooms_from_map(map_data: Any) -> list[Room]:
    """Build Room records from a decoded Tasshack MapData."""
    segments = getattr(map_data, "segments", None) or {}
    rooms: list[Room] = []
    for sid, seg in segments.items():
        try:
            rid = int(getattr(seg, "id", sid))
        except (TypeError, ValueError):
            continue
        rtype = int(getattr(seg, "type", 0) or 0)
        custom = getattr(seg, "custom_name", None) or None
        name = getattr(seg, "name", None) or custom
        if not name:
            base = ROOM_TYPES.get(rtype, ("Room",))[0]
            idx = int(getattr(seg, "index", 0) or 0)
            name = f"{base} {idx + 1}" if rtype and idx > 0 else (base if rtype else f"Room {rid}")
        neighbors = [int(n) for n in (getattr(seg, "neighbors", None) or []) if str(n).lstrip("-").isdigit()]
        rooms.append(Room(id=rid, name=str(name), type=rtype, custom_name=custom, neighbors=neighbors))
    rooms.sort(key=lambda r: r.id)
    return rooms


def _norm(s: str) -> str:
    s = s.casefold().replace("\u0451", "\u0435")  # Cyrillic yo -> ye
    return re.sub(r"[\s_\-]+", " ", s).strip()


def resolve_room(selector: int | str, rooms: list[Room]) -> Room:
    """Map an id, name or alias ("кухня", "Kitchen", "3") to exactly one room."""
    if not rooms:
        raise RoomError("the saved map has no rooms (finish a mapping run in the Dreame app first)")
    by_id = {r.id: r for r in rooms}
    if isinstance(selector, bool):
        raise RoomError(f"invalid room: {selector!r}")
    if isinstance(selector, int) or (isinstance(selector, str) and selector.strip().isdigit()):
        rid = int(selector)
        if rid in by_id:
            return by_id[rid]
        raise RoomError(f"no room with id {rid}; rooms: {_listing(rooms)}")

    want = _norm(str(selector))
    if not want:
        raise RoomError("empty room name")
    # 1) exact name / custom name, 2) exact alias, 3) unique prefix/substring.
    for tier in (
        lambda r: want in {_norm(r.name), _norm(r.custom_name or "")},
        lambda r: want in {_norm(a) for a in r.aliases},
        lambda r: any(_norm(a).startswith(want) or want in _norm(a) for a in r.aliases),
    ):
        hits = [r for r in rooms if tier(r)]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise RoomError(f"room {selector!r} is ambiguous: {_listing(hits)}; pass the room id")
    raise RoomError(f"no room matches {selector!r}; rooms: {_listing(rooms)}")


def _listing(rooms: list[Room]) -> str:
    return ", ".join(f"{r.id}={r.name}" for r in rooms)


def parse_level(value: int | str | None, table: dict[str, int], what: str) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        if value in table.values():
            return value
    elif isinstance(value, str):
        v = value.strip().casefold()
        if v in table:
            return table[v]
        if v.isdigit() and int(v) in table.values():
            return int(v)
    raise RoomError(f"invalid {what} {value!r}; use one of {sorted(table)} or {sorted(table.values())}")


def water_from_wetness(wetness: int | None) -> int | None:
    """Mop-pad humidity (1..3) from WETNESS_LEVEL (28.1), as the Tasshack device layer derives it."""
    if not wetness:
        return None
    if wetness > 32:
        return 3 if wetness > 200 else (1 if wetness < 200 else 2)
    if wetness > 26:
        return 3
    if wetness < 6:
        return 1
    return 2


def build_segment_payload(
    room_ids: list[int],
    repeats: int,
    suction: int,
    water: int,
    customized_capability: bool = True,
) -> list[dict[str, Any]]:
    """MIoT `in` list for START_CUSTOM segment cleaning."""
    selects = [
        [rid, max(1, min(3, int(repeats))), int(suction), int(water), 1 if customized_capability else i + 1]
        for i, rid in enumerate(room_ids)
    ]
    value = json.dumps({"selects": selects}, separators=(",", ":"))
    return [
        {"piid": PIID_STATUS, "value": SEGMENT_CLEANING_STATUS},
        {"piid": PIID_CLEANING_PROPERTIES, "value": value},
    ]


def parse_cleaning_mode(value: str | None) -> int | None:
    """'vacuum' | 'mop' | 'vacuum_and_mop' | 'mop_after_vacuum' (or dry/wet/both) -> enum value."""
    if value is None or str(value).strip() == "":
        return None
    v = _norm(str(value)).replace(" ", "_")
    v = CLEANING_MODE_ALIASES.get(v, v)
    if v in CLEANING_MODES:
        return CLEANING_MODES[v]
    raise RoomError(f"invalid mode {value!r}; use one of {sorted(CLEANING_MODES)} (or dry/wet/both)")


def lifting_mode_from_raw(raw: int) -> int:
    """Enum cleaning mode from the 4.23 group value (mop-lifting self-wash bases)."""
    return _LIFTING_RAW_TO_MODE[int(raw) & 0x03]


def lifting_raw_with_mode(raw: int, mode: int) -> int:
    """4.23 group value with the mode bits replaced, other settings kept."""
    return (int(raw) & ~0x03) | _LIFTING_MODE_TO_RAW[int(mode)]
