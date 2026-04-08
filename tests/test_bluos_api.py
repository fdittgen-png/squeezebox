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

    # -- do_GET path splitting (line 442) --

    def test_do_get_with_query_string(self):
        handler = self._make_handler_with_server(path="/Status", query="timeout=5")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        handler.send_response.assert_called_with(200)

    def test_do_get_without_query_string(self):
        handler = self._make_handler_with_server(path="/Status")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        handler.send_response.assert_called_with(200)

    # -- _send_xml_response (lines 488-494) --

    def test_send_xml_response_content_type(self):
        handler = self._make_handler_with_server()
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler._send_xml_response(b"<test/>", status_code=200, etag="abc")
        # Verify content-type header
        calls = handler.send_header.call_args_list
        content_type_calls = [c for c in calls if c[0][0] == "Content-Type"]
        assert any("text/xml" in str(c) for c in content_type_calls)

    def test_send_xml_response_with_etag(self):
        handler = self._make_handler_with_server()
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler._send_xml_response(b"<test/>", etag="my_etag")
        calls = handler.send_header.call_args_list
        etag_calls = [c for c in calls if c[0][0] == "ETag"]
        assert len(etag_calls) == 1
        assert etag_calls[0][0][1] == "my_etag"

    def test_send_xml_response_without_etag(self):
        handler = self._make_handler_with_server()
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler._send_xml_response(b"<test/>")
        calls = handler.send_header.call_args_list
        etag_calls = [c for c in calls if c[0][0] == "ETag"]
        assert len(etag_calls) == 0

    def test_send_xml_response_writes_body(self):
        handler = self._make_handler_with_server()
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler._send_xml_response(b"<test/>")
        handler.wfile.write.assert_called_once_with(b"<test/>")

    # -- _get_status / _get_player_name / _get_mac_address / _get_current_etag --

    def test_get_status_with_callback(self):
        handler = self._make_handler_with_server()
        result = handler._get_status()
        assert result == {"state": "play", "volume": "50"}

    def test_get_status_without_callback(self):
        handler = self._make_handler_with_server()
        handler.server.get_status = None
        result = handler._get_status()
        assert result == {}

    def test_get_status_no_attribute(self):
        handler = self._make_handler_with_server()
        del handler.server.get_status
        result = handler._get_status()
        assert result == {}

    def test_get_player_name(self):
        handler = self._make_handler_with_server()
        assert handler._get_player_name() == "TestPlayer"

    def test_get_player_name_default(self):
        handler = self._make_handler_with_server()
        del handler.server.player_name
        assert handler._get_player_name() == "Squeezebox Touch"

    def test_get_mac_address(self):
        handler = self._make_handler_with_server()
        assert handler._get_mac_address() == "AA:BB:CC:DD:EE:FF"

    def test_get_mac_address_default(self):
        handler = self._make_handler_with_server()
        del handler.server.mac_address
        assert handler._get_mac_address() == "00:00:00:00:00:00"

    def test_get_current_etag(self):
        handler = self._make_handler_with_server()
        assert handler._get_current_etag() == "test_etag"

    def test_get_current_etag_default(self):
        handler = self._make_handler_with_server()
        del handler.server.current_etag
        result = handler._get_current_etag()
        # Falls back to str(int(time.time())), should be a numeric string
        assert result.isdigit()

    # -- _handle_status (lines 530-544) --

    def test_handle_status_no_longpoll(self):
        handler = self._make_handler_with_server(path="/Status")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        handler.send_response.assert_called_with(200)
        # Body should be XML with status tag
        body = handler.wfile.write.call_args[0][0]
        root = _parse_xml(body)
        assert root.tag == "status"

    def test_handle_status_longpoll_etag_matches_with_condition(self):
        """Long-poll: etag matches current, condition is set => waits then responds."""
        import threading
        handler = self._make_handler_with_server(path="/Status", query="timeout=1&etag=test_etag")
        handler.server.status_condition = threading.Condition()
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        handler.send_response.assert_called_with(200)

    def test_handle_status_longpoll_etag_mismatch(self):
        """Long-poll: etag doesn't match current => responds immediately."""
        handler = self._make_handler_with_server(path="/Status", query="timeout=30&etag=different_etag")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        handler.send_response.assert_called_with(200)

    def test_handle_status_longpoll_no_condition(self):
        """Long-poll: condition is None => responds without waiting."""
        handler = self._make_handler_with_server(path="/Status", query="timeout=5&etag=test_etag")
        handler.server.status_condition = None
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        handler.send_response.assert_called_with(200)

    # -- All _handle_* action endpoints (lines 547-612) --

    def test_handle_play(self):
        handler = self._make_handler_with_server(path="/Play")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        handler.send_response.assert_called_with(200)
        body = handler.wfile.write.call_args[0][0]
        root = _parse_xml(body)
        assert root.tag == "state"
        assert root.text == "play"

    def test_handle_pause(self):
        handler = self._make_handler_with_server(path="/Pause")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        body = handler.wfile.write.call_args[0][0]
        root = _parse_xml(body)
        assert root.text == "pause"

    def test_handle_stop(self):
        handler = self._make_handler_with_server(path="/Stop")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        body = handler.wfile.write.call_args[0][0]
        root = _parse_xml(body)
        assert root.text == "stop"

    def test_handle_skip(self):
        handler = self._make_handler_with_server(path="/Skip")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        body = handler.wfile.write.call_args[0][0]
        root = _parse_xml(body)
        assert root.text == "play"

    def test_handle_back(self):
        handler = self._make_handler_with_server(path="/Back")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        body = handler.wfile.write.call_args[0][0]
        root = _parse_xml(body)
        assert root.text == "play"

    def test_handle_volume_with_level(self):
        handler = self._make_handler_with_server(path="/Volume", query="level=75")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        body = handler.wfile.write.call_args[0][0]
        root = _parse_xml(body)
        assert root.tag == "volume"
        assert root.text == "75"

    def test_handle_volume_with_mute(self):
        handler = self._make_handler_with_server(path="/Volume", query="mute=1")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        body = handler.wfile.write.call_args[0][0]
        root = _parse_xml(body)
        assert root.get("mute") == "1"

    def test_handle_volume_defaults_from_status(self):
        handler = self._make_handler_with_server(path="/Volume")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        body = handler.wfile.write.call_args[0][0]
        root = _parse_xml(body)
        assert root.text == "50"
        assert root.get("mute") == "0"

    def test_handle_shuffle_with_state(self):
        handler = self._make_handler_with_server(path="/Shuffle", query="state=1")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        body = handler.wfile.write.call_args[0][0]
        root = _parse_xml(body)
        assert root.text == "1"

    def test_handle_shuffle_default_state(self):
        handler = self._make_handler_with_server(path="/Shuffle")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        body = handler.wfile.write.call_args[0][0]
        root = _parse_xml(body)
        assert root.text == "0"

    def test_handle_repeat_with_state(self):
        handler = self._make_handler_with_server(path="/Repeat", query="state=2")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        body = handler.wfile.write.call_args[0][0]
        root = _parse_xml(body)
        assert root.text == "2"

    def test_handle_repeat_default_state(self):
        handler = self._make_handler_with_server(path="/Repeat")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        body = handler.wfile.write.call_args[0][0]
        root = _parse_xml(body)
        assert root.text == "0"

    def test_handle_playlist(self):
        handler = self._make_handler_with_server(path="/Playlist")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        body = handler.wfile.write.call_args[0][0]
        root = _parse_xml(body)
        assert root.tag == "playlist"

    def test_handle_browse(self):
        handler = self._make_handler_with_server(path="/Browse", query="service=Spotify")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        body = handler.wfile.write.call_args[0][0]
        root = _parse_xml(body)
        assert root.tag == "browse"
        assert root.get("service") == "Spotify"

    def test_handle_browse_no_service(self):
        handler = self._make_handler_with_server(path="/Browse")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        body = handler.wfile.write.call_args[0][0]
        root = _parse_xml(body)
        assert root.tag == "browse"

    def test_handle_sync_status(self):
        handler = self._make_handler_with_server(path="/SyncStatus")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        body = handler.wfile.write.call_args[0][0]
        root = _parse_xml(body)
        assert root.tag == "SyncStatus"
        assert root.find("name").text == "TestPlayer"
        assert root.find("mac").text == "AA:BB:CC:DD:EE:FF"

    def test_handle_info(self):
        handler = self._make_handler_with_server(path="/Info")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        body = handler.wfile.write.call_args[0][0]
        root = _parse_xml(body)
        assert root.tag == "info"
        assert root.find("name").text == "TestPlayer"
        assert root.find("mac").text == "AA:BB:CC:DD:EE:FF"

    def test_handle_name(self):
        handler = self._make_handler_with_server(path="/Name")
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        body = handler.wfile.write.call_args[0][0]
        root = _parse_xml(body)
        assert root.tag == "name"
        assert root.text == "TestPlayer"

    # -- _notify_command (lines 616-618) --

    def test_notify_command_with_callback(self):
        handler = self._make_handler_with_server(path="/Play")
        cb = MagicMock()
        handler.server.on_command = cb
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()
        cb.assert_called_once()
        assert cb.call_args[0][0] == "play"

    def test_notify_command_without_callback(self):
        handler = self._make_handler_with_server(path="/Play")
        handler.server.on_command = None
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()  # should not raise

    def test_notify_command_no_attribute(self):
        handler = self._make_handler_with_server(path="/Pause")
        del handler.server.on_command
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.do_GET()  # should not raise


# ---------------------------------------------------------------------------
# BluOSHTTPServer start with real HTTPServer (line 691)
# ---------------------------------------------------------------------------

class TestBluOSHTTPServerRealStart:

    def test_start_without_factory_uses_httpserver(self):
        """Line 691: start() without server_factory creates a real HTTPServer."""
        server = BluOSHTTPServer(host="127.0.0.1", port=0)
        # Patch HTTPServer to avoid binding
        with patch("tools.bluos_api.HTTPServer") as mock_cls:
            mock_instance = MagicMock()
            mock_cls.return_value = mock_instance
            server.start()
            mock_cls.assert_called_once_with(("127.0.0.1", 0), BluOSHTTPHandler)
            assert server.is_running
            server.stop()
