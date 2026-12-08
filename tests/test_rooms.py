"""Room (segment) cleaning: name resolution, payload shape, client flow (mocked)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from dreame_mcp import client as client_mod
from dreame_mcp.client import DreameHomeClient
from dreame_mcp.portmanteau import _format_clean_rooms_md, split_rooms
from dreame_mcp.rooms import (
    Room,
    RoomError,
    build_segment_payload,
    lifting_mode_from_raw,
    lifting_raw_with_mode,
    parse_cleaning_mode,
    parse_level,
    resolve_room,
    rooms_from_map,
    water_from_wetness,
)


def _seg(id, name=None, custom_name=None, type=0, index=0, neighbors=()):
    return SimpleNamespace(id=id, name=name, custom_name=custom_name, type=type, index=index, neighbors=list(neighbors))


MAP = SimpleNamespace(
    segments={
        2: _seg(2, "Спальня", "Спальня", 0, neighbors=[3, 5]),
        3: _seg(3, "Kitchen", None, 4),
        4: _seg(4, "Bathroom", None, 6),
        5: _seg(5, "Corridor", None, 8),
        1: _seg(1, "Closet", None, 10),
    }
)


@pytest.fixture
def rooms() -> list[Room]:
    return rooms_from_map(MAP)


def test_rooms_from_map_sorted_with_aliases(rooms):
    assert [r.id for r in rooms] == [1, 2, 3, 4, 5]
    kitchen = rooms[2]
    assert kitchen.name == "Kitchen"
    assert "кухня" in kitchen.aliases
    # Untyped custom-named room gets no generic "Room/комната" alias.
    assert rooms[1].aliases == ["Спальня"]


@pytest.mark.parametrize(
    ("selector", "expected"),
    [
        (3, 3),
        ("3", 3),
        ("Kitchen", 3),
        ("кухня", 3),
        ("КУХНЯ", 3),
        ("спальня", 2),
        ("коридор", 5),
        ("прихожая", 5),
        ("ванная", 4),
        ("туалет", 4),
        ("гардероб", 1),
        ("bath", 4),
    ],
)
def test_resolve_room(rooms, selector, expected):
    assert resolve_room(selector, rooms).id == expected


def test_resolve_room_errors(rooms):
    with pytest.raises(RoomError, match="no room with id 9"):
        resolve_room(9, rooms)
    with pytest.raises(RoomError, match="no room matches"):
        resolve_room("балкон", rooms)
    with pytest.raises(RoomError, match="no rooms"):
        resolve_room("kitchen", [])


def test_resolve_room_ambiguous():
    rooms = [Room(1, "Bedroom 1", 2), Room(2, "Bedroom 2", 2)]
    with pytest.raises(RoomError, match="ambiguous"):
        resolve_room("спальня", rooms)
    assert resolve_room("bedroom 2", rooms).id == 2


def test_payload_matches_tasshack_start_custom():
    payload = build_segment_payload([3, 5], repeats=2, suction=1, water=2)
    assert payload[0] == {"piid": 1, "value": 18}
    assert payload[1]["piid"] == 10
    assert json.loads(payload[1]["value"]) == {"selects": [[3, 2, 1, 2, 1], [5, 2, 1, 2, 1]]}
    assert " " not in payload[1]["value"]


def test_levels():
    assert parse_level("turbo", {"quiet": 0, "turbo": 3}, "suction") == 3
    assert parse_level(None, {"quiet": 0}, "suction") is None
    with pytest.raises(RoomError):
        parse_level("max", {"quiet": 0}, "suction")
    assert water_from_wetness(18) == 2
    assert water_from_wetness(3) == 1
    assert water_from_wetness(30) == 3
    assert water_from_wetness(None) is None


def test_split_rooms():
    assert split_rooms("Kitchen, коридор") == ["Kitchen", "коридор"]
    assert split_rooms([3.0, "5"]) == [3, "5"]
    assert split_rooms(None) == []


def test_cleaning_mode_encoding():
    assert parse_cleaning_mode("dry") == 0
    assert parse_cleaning_mode("сухая") == 0
    assert parse_cleaning_mode("Vacuum and mop") == 2
    assert parse_cleaning_mode(None) is None
    with pytest.raises(RoomError):
        parse_cleaning_mode("steam")
    # L40s Ultra: raw 2 = vacuum only, raw 0 = vacuum + mop; high bytes are kept.
    assert lifting_mode_from_raw(2) == 0
    assert lifting_mode_from_raw(0) == 2
    assert lifting_mode_from_raw(0x1402) == 0
    assert lifting_raw_with_mode(0x1400, 0) == 0x1402
    assert lifting_raw_with_mode(0x1402, 2) == 0x1400
    assert lifting_raw_with_mode(0x1402, 1) == 0x1401


class _FakeClient(DreameHomeClient):
    def __init__(self, raw_mode=2, lifting=True, set_code=0):
        super().__init__(username="u", password="p")
        self._protocol = object()
        self._did = "123"
        self.sent: list = []
        self.set_props: list = []
        self.raw_mode = raw_mode
        self.lifting = lifting
        self.set_code = set_code

    def _fetch_map_raw_sync(self):
        return b"MAP", "obj", [], "ru"

    def _decode_map(self, raw):
        return MAP

    def _safe_call(self, method, *args, **kwargs):
        cmd = args[0]
        if cmd == "get_properties":
            out = [
                {"siid": 4, "piid": 4, "value": 2},
                {"siid": 4, "piid": 5, "value": 2},
                {"siid": 28, "piid": 1, "value": 3},
                {"siid": 4, "piid": 23, "value": self.raw_mode},
            ]
            if self.lifting:
                out += [{"siid": 4, "piid": 25, "value": 0}, {"siid": 15, "piid": 3, "value": 1}]
            return out
        if cmd == "set_properties":
            self.set_props.append(args[1])
            return [{"siid": 4, "piid": 23, "code": self.set_code}]
        self.sent.append(args[1])
        return {"code": 0}


def test_clean_rooms_flow_uses_robot_defaults():
    c = _FakeClient()
    out = c._clean_rooms_sync(["кухня", "Corridor", 3])
    assert out["success"], out
    assert out["room_ids"] == [3, 5]
    assert out["rooms"] == ["Kitchen", "Corridor"]
    action = c.sent[0]
    assert (action["siid"], action["aiid"], action["did"]) == (4, 1, "123")
    sel = json.loads(action["in"][1]["value"])["selects"]
    # suction 4.4 = 2, water from wetness 3 -> 1
    assert sel == [[3, 1, 2, 1, 1], [5, 1, 2, 1, 1]]
    assert "Kitchen, Corridor" in _format_clean_rooms_md(out)
    assert out["mode"] == "vacuum"
    assert out["mode_changed_from"] is None
    assert c.set_props == []


def test_clean_rooms_keeps_mode_when_already_set():
    c = _FakeClient(raw_mode=2)
    out = c._clean_rooms_sync(["кухня"], mode="dry")
    assert out["success"] and out["mode"] == "vacuum"
    assert c.set_props == []


def test_clean_rooms_switches_mode_before_start():
    c = _FakeClient(raw_mode=0x1400)
    out = c._clean_rooms_sync(["кухня"], mode="vacuum")
    assert out["success"], out
    assert c.set_props == [[{"did": "123", "siid": 4, "piid": 23, "value": 0x1402}]]
    assert out["mode_changed_from"] == "vacuum_and_mop"
    assert "switched from vacuum_and_mop to vacuum" in _format_clean_rooms_md(out)


def test_clean_rooms_mode_failures_send_nothing():
    c = _FakeClient(raw_mode=0, lifting=False)
    out = c._clean_rooms_sync(["кухня"], mode="vacuum")
    assert not out["success"] and "mop lifting" in out["error"]
    c = _FakeClient(raw_mode=0, set_code=-1)
    out = c._clean_rooms_sync(["кухня"], mode="vacuum")
    assert not out["success"] and "could not switch" in out["error"]
    assert c.sent == []
    assert "invalid mode" in _FakeClient()._clean_rooms_sync(["кухня"], mode="steam")["error"]


def test_clean_rooms_rejects_unknown_room_without_sending():
    c = _FakeClient()
    out = c._clean_rooms_sync(["балкон"], suction="turbo", water="high")
    assert not out["success"]
    assert "no room matches" in out["error"]
    assert c.sent == []
    assert "5=Corridor" in _format_clean_rooms_md(out)


def test_clean_rooms_bad_inputs():
    c = _FakeClient()
    assert "repeats" in c._clean_rooms_sync(["kitchen"], repeats=5)["error"]
    assert "suction" in c._clean_rooms_sync(["kitchen"], suction="max")["error"]
    assert "no rooms" in c._clean_rooms_sync([])["error"]


def test_clean_rooms_reports_robot_rejection():
    c = _FakeClient()
    c._safe_call = lambda m, cmd, *a: [{"siid": 4, "piid": 4, "value": 1}] if cmd == "get_properties" else {"code": -1}
    out = c._clean_rooms_sync([5], suction="quiet", water="low")
    assert not out["success"]
    assert "rejected" in out["error"]


def test_decode_map_normalises_cleaning_sequence(monkeypatch):
    mdl = SimpleNamespace(cleaning_sequence={"1": 3, "2": 1, "x": 9})

    class _Dec:
        @staticmethod
        def decode_map(*a):
            return (mdl, None)

    monkeypatch.setattr(client_mod, "_map_decoder_cls", _Dec)
    c = DreameHomeClient(username="u", password="p")
    assert c._decode_map(b"x") is mdl
    assert mdl.cleaning_sequence == {1: 3, 2: 1}
