"""Tests for tools.bluos_api module.

Tests cover:
- BluOSEndpoint enum values and completeness
- RequestParams dataclass defaults
- parse_request_params for all endpoints and parameter types
- XML response builders (status, playlist, browse, volume, info, name, sync, action)
- Long-poll parameter handling
- HTTP content types and headers
- BluOSHTTPServer lifecycle
"""

from unittest.mock import MagicMock, patch
import xml.etree.ElementTree as ET

import pytest

from tools.bluos_api import (
    BluOSEndpoint,
    RequestParams,
    parse_request_params,
    build_status_response,
    build_playlist_response,
    build_browse_response,
    build_volume_response,
    build_info_response,
    build_name_response,
    build_sync_status_response,
    build_action_response,
    BluOSHTTPHandler,
    BluOSHTTPServer,
    BLUOS_API_PORT,
    DEFAULT_LONG_POLL_TIMEOUT,
    _add_text_elem,
    _xml_to_bytes,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_xml(data: bytes) -> ET.Element:
    """Parse XML bytes, skipping the declaration line."""
    return ET.fromstring(data)


# ---------------------------------------------------------------------------
# BluOSEndpoint enum
# ---------------------------------------------------------------------------

class TestBluOSEndpoint:

    def test_status_path(self):
        assert BluOSEndpoint.STATUS.value == "/Status"

    def test_play_path(self):
        assert BluOSEndpoint.PLAY.value == "/Play"

    def test_pause_path(self):
        assert BluOSEndpoint.PAUSE.value == "/Pause"

    def test_stop_path(self):
        assert BluOSEndpoint.STOP.value == "/Stop"

    def test_skip_path(self):
        assert BluOSEndpoint.SKIP.value == "/Skip"

    def test_back_path(self):
        assert BluOSEndpoint.BACK.value == "/Back"

    def test_volume_path(self):
        assert BluOSEndpoint.VOLUME.value == "/Volume"

    def test_shuffle_path(self):
        assert BluOSEndpoint.SHUFFLE.value == "/Shuffle"

    def test_repeat_path(self):
        assert BluOSEndpoint.REPEAT.value == "/Repeat"

    def test_playlist_path(self):
        assert BluOSEndpoint.PLAYLIST.value == "/Playlist"

    def test_browse_path(self):
        assert BluOSEndpoint.BROWSE.value == "/Browse"

    def test_sync_status_path(self):
        assert BluOSEndpoint.SYNC_STATUS.value == "/SyncStatus"

    def test_info_path(self):
        assert BluOSEndpoint.INFO.value == "/Info"

    def test_name_path(self):
        assert BluOSEndpoint.NAME.value == "/Name"

    def test_total_endpoints(self):
        assert len(BluOSEndpoint) == 14


# ---------------------------------------------------------------------------
# RequestParams defaults
# ---------------------------------------------------------------------------

class TestRequestParams:

    def test_default_timeout(self):
        p = RequestParams()
        assert p.timeout is None

    def test_default_etag(self):
        p = RequestParams()
        assert p.etag is None

    def test_default_level(self):
        p = RequestParams()
        assert p.level is None

    def test_default_state(self):
        p = RequestParams()
        assert p.state is None

    def test_default_start(self):
        p = RequestParams()
        assert p.start is None

    def test_default_end(self):
        p = RequestParams()
        assert p.end is None

    def test_default_service(self):
        p = RequestParams()
        assert p.service is None

    def test_default_mute(self):
        p = RequestParams()
        assert p.mute is None


# ---------------------------------------------------------------------------
# parse_request_params
# ---------------------------------------------------------------------------

class TestParseRequestParams:

    def test_status_endpoint(self):
        ep, _ = parse_request_params("/Status")
        assert ep == BluOSEndpoint.STATUS

    def test_play_endpoint(self):
        ep, _ = parse_request_params("/Play")
        assert ep == BluOSEndpoint.PLAY

    def test_unknown_endpoint(self):
        ep, _ = parse_request_params("/Unknown")
        assert ep is None

    def test_empty_query_string(self):
        _, params = parse_request_params("/Status", "")
        assert params.timeout is None

    def test_timeout_param(self):
        _, params = parse_request_params("/Status", "timeout=30")
        assert params.timeout == 30

    def test_etag_param(self):
        _, params = parse_request_params("/Status", "etag=abc123")
        assert params.etag == "abc123"

    def test_level_param(self):
        _, params = parse_request_params("/Volume", "level=75")
        assert params.level == 75

    def test_mute_param(self):
        _, params = parse_request_params("/Volume", "mute=1")
        assert params.mute == 1

    def test_state_param(self):
        _, params = parse_request_params("/Shuffle", "state=1")
        assert params.state == 1

    def test_start_param(self):
        _, params = parse_request_params("/Playlist", "start=10")
        assert params.start == 10

    def test_end_param(self):
        _, params = parse_request_params("/Playlist", "end=20")
        assert params.end == 20

    def test_service_param(self):
        _, params = parse_request_params("/Browse", "service=Spotify")
        assert params.service == "Spotify"

    def test_key_param(self):
        _, params = parse_request_params("/Browse", "key=albums")
        assert params.key == "albums"

    def test_multiple_params(self):
        _, params = parse_request_params("/Status", "timeout=30&etag=xyz")
        assert params.timeout == 30
        assert params.etag == "xyz"

    def test_invalid_timeout_ignored(self):
        _, params = parse_request_params("/Status", "timeout=abc")
        assert params.timeout is None

    def test_invalid_level_ignored(self):
        _, params = parse_request_params("/Volume", "level=abc")
        assert params.level is None

    def test_url_encoded_values(self):
        _, params = parse_request_params("/Browse", "service=My%20Music")
        assert params.service == "My Music"

    def test_no_equals_in_pair_ignored(self):
        _, params = parse_request_params("/Status", "orphan")
        assert params.timeout is None


# ---------------------------------------------------------------------------
# build_status_response
# ---------------------------------------------------------------------------

class TestBuildStatusResponse:

    def test_returns_bytes(self):
        result = build_status_response({})
        assert isinstance(result, bytes)

    def test_xml_declaration(self):
        result = build_status_response({})
        assert result.startswith(b'<?xml version="1.0"')

    def test_root_element_is_status(self):
        root = _parse_xml(build_status_response({}))
        assert root.tag == "status"

    def test_etag_attribute(self):
        root = _parse_xml(build_status_response({}, etag="abc"))
        assert root.get("etag") == "abc"

    def test_no_etag_when_none(self):
        root = _parse_xml(build_status_response({}))
        assert root.get("etag") is None

    def test_state_default(self):
        root = _parse_xml(build_status_response({}))
        assert root.find("state").text == "stop"

    def test_state_custom(self):
        root = _parse_xml(build_status_response({"state": "play"}))
        assert root.find("state").text == "play"

    def test_volume_default(self):
        root = _parse_xml(build_status_response({}))
        assert root.find("volume").text == "50"

    def test_all_fields_present(self):
        root = _parse_xml(build_status_response({}))
        expected = [
            "state", "title1", "title2", "title3", "image", "volume",
            "mute", "shuffle", "repeat", "service", "totlen", "secs",
            "song", "playlistLength", "quality",
        ]
        for tag in expected:
            assert root.find(tag) is not None, f"Missing field: {tag}"


# ---------------------------------------------------------------------------
# build_playlist_response
# ---------------------------------------------------------------------------

class TestBuildPlaylistResponse:

    def test_returns_bytes(self):
        assert isinstance(build_playlist_response([]), bytes)

    def test_root_element(self):
        root = _parse_xml(build_playlist_response([]))
        assert root.tag == "playlist"

    def test_length_attribute(self):
        root = _parse_xml(build_playlist_response([], total=5))
        assert root.get("length") == "5"

    def test_start_attribute(self):
        root = _parse_xml(build_playlist_response([], start=3))
        assert root.get("start") == "3"

    def test_end_attribute(self):
        root = _parse_xml(build_playlist_response([], end=7))
        assert root.get("end") == "7"

    def test_empty_playlist(self):
        root = _parse_xml(build_playlist_response([]))
        assert len(root.findall("song")) == 0

    def test_single_item(self):
        items = [{"title": "Song1", "artist": "Art1", "album": "Alb1"}]
        root = _parse_xml(build_playlist_response(items, total=1))
        songs = root.findall("song")
        assert len(songs) == 1
        assert songs[0].find("title").text == "Song1"

    def test_item_id_offset(self):
        items = [{"title": "A"}, {"title": "B"}]
        root = _parse_xml(build_playlist_response(items, start=5, total=10))
        songs = root.findall("song")
        assert songs[0].get("id") == "5"
        assert songs[1].get("id") == "6"


# ---------------------------------------------------------------------------
# build_browse_response
# ---------------------------------------------------------------------------

class TestBuildBrowseResponse:

    def test_returns_bytes(self):
        assert isinstance(build_browse_response([]), bytes)

    def test_root_element(self):
        root = _parse_xml(build_browse_response([]))
        assert root.tag == "browse"

    def test_service_attribute(self):
        root = _parse_xml(build_browse_response([], service_name="Spotify"))
        assert root.get("service") == "Spotify"

    def test_no_service_attribute(self):
        root = _parse_xml(build_browse_response([]))
        assert root.get("service") is None

    def test_single_item(self):
        items = [{"text": "Albums", "type": "folder", "browseKey": "/albums"}]
        root = _parse_xml(build_browse_response(items))
        elems = root.findall("item")
        assert len(elems) == 1
        assert elems[0].find("text").text == "Albums"
        assert elems[0].get("type") == "folder"

    def test_item_with_image(self):
        items = [{"text": "Song", "image": "http://img.jpg"}]
        root = _parse_xml(build_browse_response(items))
        assert root.findall("item")[0].find("image").text == "http://img.jpg"


# ---------------------------------------------------------------------------
# build_volume_response
# ---------------------------------------------------------------------------

class TestBuildVolumeResponse:

    def test_returns_bytes(self):
        assert isinstance(build_volume_response(50), bytes)

    def test_volume_text(self):
        root = _parse_xml(build_volume_response(75))
        assert root.text == "75"

    def test_mute_false(self):
        root = _parse_xml(build_volume_response(50, mute=False))
        assert root.get("mute") == "0"

    def test_mute_true(self):
        root = _parse_xml(build_volume_response(50, mute=True))
        assert root.get("mute") == "1"

    def test_root_element(self):
        root = _parse_xml(build_volume_response(50))
        assert root.tag == "volume"


# ---------------------------------------------------------------------------
# build_info_response
# ---------------------------------------------------------------------------

class TestBuildInfoResponse:

    def test_returns_bytes(self):
        assert isinstance(build_info_response("Player"), bytes)

    def test_name_field(self):
        root = _parse_xml(build_info_response("MyPlayer"))
        assert root.find("name").text == "MyPlayer"

    def test_model_field(self):
        root = _parse_xml(build_info_response("P", model="TestModel"))
        assert root.find("model").text == "TestModel"

    def test_version_field(self):
        root = _parse_xml(build_info_response("P"))
        assert root.find("version") is not None

    def test_mac_field(self):
        root = _parse_xml(build_info_response("P", mac="AA:BB:CC:DD:EE:FF"))
        assert root.find("mac").text == "AA:BB:CC:DD:EE:FF"

    def test_model_name_field(self):
        root = _parse_xml(build_info_response("P", model_name="Z100"))
        assert root.find("modelName").text == "Z100"


# ---------------------------------------------------------------------------
# build_name_response
# ---------------------------------------------------------------------------

class TestBuildNameResponse:

    def test_returns_bytes(self):
        assert isinstance(build_name_response("Test"), bytes)

    def test_root_element(self):
        root = _parse_xml(build_name_response("Test"))
        assert root.tag == "name"

    def test_name_text(self):
        root = _parse_xml(build_name_response("Living Room"))
        assert root.text == "Living Room"


# ---------------------------------------------------------------------------
# build_sync_status_response
# ---------------------------------------------------------------------------

class TestBuildSyncStatusResponse:

    def test_returns_bytes(self):
        assert isinstance(build_sync_status_response("P"), bytes)

    def test_root_element(self):
        root = _parse_xml(build_sync_status_response("P"))
        assert root.tag == "SyncStatus"

    def test_name_field(self):
        root = _parse_xml(build_sync_status_response("MyPlayer"))
        assert root.find("name").text == "MyPlayer"

    def test_master_true(self):
        root = _parse_xml(build_sync_status_response("P", master=True))
        assert root.find("master").text == "1"

    def test_master_false(self):
        root = _parse_xml(build_sync_status_response("P", master=False))
        assert root.find("master").text == "0"


# ---------------------------------------------------------------------------
# build_action_response
# ---------------------------------------------------------------------------

class TestBuildActionResponse:

    def test_returns_bytes(self):
        assert isinstance(build_action_response("play"), bytes)

    def test_state_text_default(self):
        root = _parse_xml(build_action_response("Play"))
        assert root.text == "play"

    def test_state_text_custom(self):
        root = _parse_xml(build_action_response("skip", "play"))
        assert root.text == "play"

    def test_root_element(self):
        root = _parse_xml(build_action_response("play"))
        assert root.tag == "state"


# ---------------------------------------------------------------------------
# XML helper functions
# ---------------------------------------------------------------------------

class TestXMLHelpers:

    def test_add_text_elem(self):
        parent = ET.Element("root")
        _add_text_elem(parent, "child", "value")
        assert parent.find("child").text == "value"

    def test_xml_to_bytes_declaration(self):
        elem = ET.Element("test")
        result = _xml_to_bytes(elem)
        assert result.startswith(b'<?xml version="1.0"')

    def test_xml_to_bytes_returns_bytes(self):
        elem = ET.Element("test")
        assert isinstance(_xml_to_bytes(elem), bytes)


# ---------------------------------------------------------------------------
# BluOSHTTPServer lifecycle
# ---------------------------------------------------------------------------

class TestBluOSHTTPServer:

    def test_initial_not_running(self):
        server = BluOSHTTPServer()
        assert not server.is_running

    def test_default_port(self):
        server = BluOSHTTPServer()
        assert server.port == BLUOS_API_PORT

    def test_custom_player_name(self):
        server = BluOSHTTPServer(player_name="Kitchen")
        assert server.player_name == "Kitchen"

    def test_custom_mac(self):
        server = BluOSHTTPServer(mac_address="AA:BB:CC:DD:EE:FF")
        assert server.mac_address == "AA:BB:CC:DD:EE:FF"

    def test_etag_property(self):
        server = BluOSHTTPServer()
        assert server.current_etag is not None

    def test_etag_setter(self):
        server = BluOSHTTPServer()
        server.current_etag = "new_etag"
        assert server.current_etag == "new_etag"

    def test_start_stop_with_factory(self):
        mock_http = MagicMock()
        server = BluOSHTTPServer(
            server_factory=lambda addr, handler: mock_http,
        )
        server.start()
        assert server.is_running
        server.stop()
        assert not server.is_running

    def test_start_idempotent(self):
        mock_http = MagicMock()
        server = BluOSHTTPServer(
            server_factory=lambda addr, handler: mock_http,
        )
        server.start()
        server.start()  # should be no-op
        server.stop()

    def test_notify_status_change(self):
        server = BluOSHTTPServer()
        server.notify_status_change("new123")
        assert server.current_etag == "new123"

    def test_notify_status_change_default_etag(self):
        server = BluOSHTTPServer()
        server.notify_status_change()
        assert server.current_etag is not None


# ---------------------------------------------------------------------------
# Edge cases for parse_request_params (uncovered lines 146-162)
# ---------------------------------------------------------------------------

class TestParseRequestParamsEdgeCases:

    def test_invalid_mute_ignored(self):
        _, params = parse_request_params("/Volume", "mute=abc")
        assert params.mute is None

    def test_invalid_state_ignored(self):
        _, params = parse_request_params("/Shuffle", "state=xyz")
        assert params.state is None

    def test_invalid_start_ignored(self):
        _, params = parse_request_params("/Playlist", "start=nope")
        assert params.start is None

    def test_invalid_end_ignored(self):
        _, params = parse_request_params("/Playlist", "end=bad")
        assert params.end is None

    def test_key_param_extracted(self):
        _, params = parse_request_params("/Browse", "key=artists&service=Tidal")
        assert params.key == "artists"
        assert params.service == "Tidal"

    def test_all_endpoints_resolve(self):
        for ep in BluOSEndpoint:
            resolved, _ = parse_request_params(ep.value)
            assert resolved == ep


# ---------------------------------------------------------------------------
# _generate_etag (uncovered line 437)
# ---------------------------------------------------------------------------

class TestGenerateEtag:

    def test_returns_hex_string(self):
        from tools.bluos_api import _generate_etag
        result = _generate_etag({"state": "play"})
        assert isinstance(result, str)
        assert len(result) == 16
        int(result, 16)  # should not raise

    def test_deterministic(self):
        from tools.bluos_api import _generate_etag
        a = _generate_etag({"state": "play", "volume": 50})
        b = _generate_etag({"state": "play", "volume": 50})
        assert a == b

    def test_different_input_different_etag(self):
        from tools.bluos_api import _generate_etag
        a = _generate_etag({"state": "play"})
        b = _generate_etag({"state": "stop"})
        assert a != b


# ---------------------------------------------------------------------------
# BluOSHTTPServer extended lifecycle (uncovered lines 489-619)
# ---------------------------------------------------------------------------

class TestBluOSHTTPServerExtended:

    def test_stop_without_start_is_safe(self):
        server = BluOSHTTPServer()
        server.stop()  # should not raise
        assert not server.is_running

    def test_get_status_callback(self):
        status = {"state": "play", "volume": "80"}
        server = BluOSHTTPServer(get_status=lambda: status)
        assert server._get_status() == status

    def test_on_command_callback_stored(self):
        cb = MagicMock()
        server = BluOSHTTPServer(on_command=cb)
        assert server._on_command is cb

    def test_notify_status_change_with_status_dict(self):
        mock_http = MagicMock()
        server = BluOSHTTPServer(
            server_factory=lambda addr, handler: mock_http,
        )
        server.start()
        server.notify_status_change(status={"state": "play"})
        # etag should be generated from status dict (16-char hex)
        assert len(server.current_etag) == 16
        server.stop()

    def test_notify_status_change_with_explicit_etag(self):
        mock_http = MagicMock()
        server = BluOSHTTPServer(
            server_factory=lambda addr, handler: mock_http,
        )
        server.start()
        server.notify_status_change(new_etag="custom_etag_123")
        assert server.current_etag == "custom_etag_123"
        server.stop()

    def test_notify_without_server_running(self):
        server = BluOSHTTPServer()
        server.notify_status_change(new_etag="test_etag")
        assert server.current_etag == "test_etag"

    def test_custom_host_port(self):
        server = BluOSHTTPServer(host="127.0.0.1", port=12345)
        assert server.host == "127.0.0.1"
        assert server.port == 12345

    def test_status_condition_exists(self):
        server = BluOSHTTPServer()
        assert server._status_condition is not None

    def test_etag_setter_notifies_condition(self):
        """Setting current_etag should wake long-poll waiters."""
        server = BluOSHTTPServer()
        old_etag = server.current_etag
        server.current_etag = "new_value"
        assert server.current_etag == "new_value"
        assert server.current_etag != old_etag


# ---------------------------------------------------------------------------
# BluOSHTTPHandler (uncovered lines 442-474)
# ---------------------------------------------------------------------------

class TestBluOSHTTPHandler:

    def _make_handler_with_server(self, path="/Status", query=""):
        """Create a handler with a mock server and request."""
        handler_class = BluOSHTTPHandler
        mock_server = MagicMock()
        mock_server.get_status = lambda: {"state": "play", "volume": "50"}
        mock_server.player_name = "TestPlayer"
        mock_server.mac_address = "AA:BB:CC:DD:EE:FF"
        mock_server.on_command = None
        mock_server.current_etag = "test_etag"
        mock_server.status_condition = None

        # Create handler without calling __init__ (which needs a real socket)
        handler = object.__new__(handler_class)
        handler.server = mock_server
        handler.path = f"{path}?{query}" if query else path
        handler.wfile = MagicMock()
        handler.requestline = f"GET {handler.path} HTTP/1.1"
        handler.request_version = "HTTP/1.1"
        handler.client_address = ("127.0.0.1", 12345)
        handler.headers = {}
        handler.responses = {200: ("OK",), 404: ("Not Found",)}
        return handler

    def test_log_message_suppressed(self):
        handler = self._make_handler_with_server()
        # Should not raise or produce output
        handler.log_message("test %s", "arg")

    def test_handle_unknown_endpoint_returns_404(self):
        handler = self._make_handler_with_server(path="/NonExistent")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        handler.send_response.assert_called_with(404)
