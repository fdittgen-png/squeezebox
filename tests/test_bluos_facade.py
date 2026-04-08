"""Tests for tools.bluos_facade module.

Tests cover:
- LMS command formatting and response parsing
- XML response generation for each endpoint
- LSDP packet formatting and parsing
- Status mapping (LMS state -> BluOS state)
- Volume conversion
- BluOSStatus dataclass
- BluOSAPIHandler endpoint routing
- LSDPResponder lifecycle
- BluOSFacade orchestrator
- Edge cases (empty data, invalid packets, boundary values)
"""

import asyncio
import os
import socket
import struct
import urllib.parse
from http.server import HTTPServer
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch, PropertyMock
from xml.etree.ElementTree import fromstring

import pytest

from tools.bluos_facade import (
    BluOSAPIHandler,
    BluOSFacade,
    BluOSHTTPServer,
    BluOSStatus,
    DEFAULT_ALLOWED_HOSTS,
    LMSClient,
    LSDPResponder,
    PlayState,
    BLUOS_API_PORT,
    BLUOS_VERSION,
    DEFAULT_MODEL,
    DEFAULT_MODEL_NAME,
    LSDP_MAGIC,
    LSDP_PORT,
    LSDP_TYPE_QUERY,
    LSDP_TYPE_RESPONSE,
    LSDP_VERSION,
    LMS_CLI_PORT,
    _is_host_allowed,
    build_action_response_xml,
    build_browse_xml,
    build_info_xml,
    build_lsdp_response,
    build_name_xml,
    build_playlist_xml,
    build_status_xml,
    build_sync_status_xml,
    build_volume_xml,
    bluos_volume_to_lms,
    lms_state_to_bluos,
    lms_volume_to_bluos,
    parse_lsdp_packet,
    xml_to_bytes,
    _add_text_elem,
)


# ---------------------------------------------------------------------------
# State mapping
# ---------------------------------------------------------------------------

class TestStateMappings:

    def test_play_state_mapping(self):
        assert lms_state_to_bluos("play") == PlayState.PLAY

    def test_pause_state_mapping(self):
        assert lms_state_to_bluos("pause") == PlayState.PAUSE

    def test_stop_state_mapping(self):
        assert lms_state_to_bluos("stop") == PlayState.STOP

    def test_unknown_state_defaults_to_stop(self):
        assert lms_state_to_bluos("unknown") == PlayState.STOP

    def test_empty_state_defaults_to_stop(self):
        assert lms_state_to_bluos("") == PlayState.STOP


# ---------------------------------------------------------------------------
# Volume conversion
# ---------------------------------------------------------------------------

class TestVolumeConversion:

    def test_lms_to_bluos_normal(self):
        assert lms_volume_to_bluos(50) == 50

    def test_lms_to_bluos_zero(self):
        assert lms_volume_to_bluos(0) == 0

    def test_lms_to_bluos_max(self):
        assert lms_volume_to_bluos(100) == 100

    def test_lms_to_bluos_clamp_high(self):
        assert lms_volume_to_bluos(150) == 100

    def test_lms_to_bluos_clamp_low(self):
        assert lms_volume_to_bluos(-10) == 0

    def test_bluos_to_lms_normal(self):
        assert bluos_volume_to_lms(75) == 75

    def test_bluos_to_lms_clamp_high(self):
        assert bluos_volume_to_lms(200) == 100

    def test_bluos_to_lms_clamp_low(self):
        assert bluos_volume_to_lms(-5) == 0


# ---------------------------------------------------------------------------
# BluOSStatus
# ---------------------------------------------------------------------------

class TestBluOSStatus:

    def test_defaults(self):
        status = BluOSStatus()
        assert status.state == PlayState.STOP
        assert status.title == ""
        assert status.artist == ""
        assert status.album == ""
        assert status.volume == 50
        assert status.mute is False
        assert status.shuffle is False
        assert status.repeat == 0
        assert status.player_name == "Squeezebox Touch"

    def test_custom_values(self):
        status = BluOSStatus(
            state=PlayState.PLAY,
            title="Comfortably Numb",
            artist="Pink Floyd",
            album="The Wall",
            volume=80,
        )
        assert status.state == PlayState.PLAY
        assert status.title == "Comfortably Numb"
        assert status.artist == "Pink Floyd"
        assert status.volume == 80

    def test_to_xml_element(self):
        status = BluOSStatus(
            state=PlayState.PLAY,
            title="Test Song",
            volume=65,
        )
        elem = status.to_xml_element()
        assert elem.tag == "status"
        assert elem.find("state").text == "play"
        assert elem.find("title1").text == "Test Song"
        assert elem.find("volume").text == "65"


# ---------------------------------------------------------------------------
# XML response builders
# ---------------------------------------------------------------------------

class TestBuildStatusXml:

    def test_basic_status(self):
        status = BluOSStatus(
            state=PlayState.PLAY,
            title="Test",
            artist="Artist",
            album="Album",
            volume=50,
            etag="12345",
        )
        elem = build_status_xml(status)
        assert elem.tag == "status"
        assert elem.get("etag") == "12345"
        assert elem.find("state").text == "play"
        assert elem.find("title1").text == "Test"
        assert elem.find("title2").text == "Artist"
        assert elem.find("title3").text == "Album"
        assert elem.find("volume").text == "50"

    def test_mute_flag(self):
        status = BluOSStatus(mute=True)
        elem = build_status_xml(status)
        assert elem.find("mute").text == "1"

    def test_mute_off(self):
        status = BluOSStatus(mute=False)
        elem = build_status_xml(status)
        assert elem.find("mute").text == "0"

    def test_shuffle_on(self):
        status = BluOSStatus(shuffle=True)
        elem = build_status_xml(status)
        assert elem.find("shuffle").text == "1"

    def test_repeat_value(self):
        status = BluOSStatus(repeat=2)
        elem = build_status_xml(status)
        assert elem.find("repeat").text == "2"

    def test_time_fields(self):
        status = BluOSStatus(total_length=300, current_position=120)
        elem = build_status_xml(status)
        assert elem.find("totlen").text == "300"
        assert elem.find("secs").text == "120"

    def test_playlist_fields(self):
        status = BluOSStatus(playlist_index=3, playlist_length=15)
        elem = build_status_xml(status)
        assert elem.find("song").text == "3"
        assert elem.find("playlistLength").text == "15"


class TestBuildVolumeXml:

    def test_volume_value(self):
        elem = build_volume_xml(75, False)
        assert elem.tag == "volume"
        assert elem.text == "75"
        assert elem.get("mute") == "0"

    def test_volume_muted(self):
        elem = build_volume_xml(50, True)
        assert elem.get("mute") == "1"


class TestBuildSyncStatusXml:

    def test_basic_sync(self):
        elem = build_sync_status_xml("My Player", "AA:BB:CC:DD:EE:FF")
        assert elem.tag == "SyncStatus"
        assert elem.find("name").text == "My Player"
        assert elem.find("mac").text == "AA:BB:CC:DD:EE:FF"
        assert elem.find("master").text == "1"

    def test_not_master(self):
        elem = build_sync_status_xml("P", "00:00:00:00:00:00", master=False)
        assert elem.find("master").text == "0"

    def test_with_slaves(self):
        slaves = [
            {"name": "Kitchen", "mac": "11:22:33:44:55:66"},
            {"name": "Bedroom", "mac": "AA:BB:CC:DD:EE:FF"},
        ]
        elem = build_sync_status_xml("Main", "00:00:00:00:00:00", slaves=slaves)
        slave_elems = elem.findall("slave")
        assert len(slave_elems) == 2
        assert slave_elems[0].get("name") == "Kitchen"
        assert slave_elems[1].get("mac") == "AA:BB:CC:DD:EE:FF"


class TestBuildInfoXml:

    def test_info_fields(self):
        elem = build_info_xml("My Touch", "AA:BB:CC:DD:EE:FF")
        assert elem.tag == "info"
        assert elem.find("name").text == "My Touch"
        assert elem.find("model").text == DEFAULT_MODEL
        assert elem.find("modelName").text == DEFAULT_MODEL_NAME
        assert elem.find("version").text == BLUOS_VERSION
        assert elem.find("mac").text == "AA:BB:CC:DD:EE:FF"


class TestBuildNameXml:

    def test_name_value(self):
        elem = build_name_xml("Living Room")
        assert elem.tag == "name"
        assert elem.text == "Living Room"


class TestBuildPlaylistXml:

    def test_empty_playlist(self):
        elem = build_playlist_xml([], 0, 0)
        assert elem.tag == "playlist"
        assert elem.get("length") == "0"
        assert len(elem.findall("song")) == 0

    def test_with_entries(self):
        entries = [
            {"title": "Song A", "artist": "Art A", "album": "Alb A"},
            {"title": "Song B", "artist": "Art B", "album": "Alb B"},
        ]
        elem = build_playlist_xml(entries, 0, 2)
        songs = elem.findall("song")
        assert len(songs) == 2
        assert songs[0].find("title").text == "Song A"
        assert songs[1].find("art").text == "Art B"
        assert songs[0].get("playing") == "1"
        assert songs[1].get("playing") is None

    def test_current_index(self):
        entries = [{"title": "A"}, {"title": "B"}, {"title": "C"}]
        elem = build_playlist_xml(entries, 1, 3)
        songs = elem.findall("song")
        assert songs[0].get("playing") is None
        assert songs[1].get("playing") == "1"
        assert songs[2].get("playing") is None


class TestBuildBrowseXml:

    def test_empty_browse(self):
        elem = build_browse_xml([])
        assert elem.tag == "browse"
        assert len(elem.findall("item")) == 0

    def test_with_items(self):
        items = [
            {"text": "Radio", "type": "menu", "browseKey": "radio"},
            {"text": "Favorites", "type": "menu"},
        ]
        elem = build_browse_xml(items)
        item_elems = elem.findall("item")
        assert len(item_elems) == 2
        assert item_elems[0].find("text").text == "Radio"
        assert item_elems[0].get("type") == "menu"
        assert item_elems[0].get("browseKey") == "radio"

    def test_with_image(self):
        items = [{"text": "Art", "image": "http://example.com/art.jpg"}]
        elem = build_browse_xml(items)
        assert elem.findall("item")[0].find("image").text == "http://example.com/art.jpg"


class TestBuildActionResponseXml:

    def test_play_action(self):
        elem = build_action_response_xml("play", "play")
        assert elem.tag == "state"
        assert elem.text == "play"

    def test_pause_action(self):
        elem = build_action_response_xml("pause", "pause")
        assert elem.text == "pause"

    def test_default_state(self):
        elem = build_action_response_xml("skip")
        assert elem.text == "skip"


class TestXmlToBytes:

    def test_produces_bytes(self):
        from xml.etree.ElementTree import Element
        elem = Element("test")
        elem.text = "hello"
        result = xml_to_bytes(elem)
        assert isinstance(result, bytes)
        assert b'<?xml version="1.0"' in result
        assert b"<test>hello</test>" in result

    def test_utf8_encoding(self):
        from xml.etree.ElementTree import Element
        elem = Element("name")
        elem.text = "Wohnzimmer"
        result = xml_to_bytes(elem)
        assert b"Wohnzimmer" in result


class TestAddTextElem:

    def test_creates_child(self):
        from xml.etree.ElementTree import Element
        parent = Element("root")
        child = _add_text_elem(parent, "child", "value")
        assert child.tag == "child"
        assert child.text == "value"
        assert parent.find("child") is child


# ---------------------------------------------------------------------------
# LMS Client
# ---------------------------------------------------------------------------

class TestLMSClientFormatCommand:

    def test_simple_command(self):
        client = LMSClient(player_id="00:04:20:ab:cd:ef")
        cmd = client.format_command("play")
        assert "00:04:20:ab:cd:ef" in cmd
        assert "play" in cmd

    def test_command_with_args(self):
        client = LMSClient(player_id="00:04:20:ab:cd:ef")
        cmd = client.format_command("mixer", "volume", "50")
        parts = cmd.split(" ")
        assert len(parts) == 4
        assert urllib.parse.unquote(parts[1]) == "mixer"
        assert urllib.parse.unquote(parts[2]) == "volume"
        assert urllib.parse.unquote(parts[3]) == "50"

    def test_playlist_command(self):
        client = LMSClient(player_id="AA:BB:CC:DD:EE:FF")
        cmd = client.format_command("playlist", "index", "+1")
        assert "playlist" in cmd
        assert "%2B1" in cmd  # +1 URL-encoded

    def test_status_command(self):
        client = LMSClient(player_id="00:00:00:00:00:00")
        cmd = client.format_command("status", "-", "1", "tags:aAlcdtK")
        assert "status" in cmd
        assert "tags" in cmd


class TestLMSClientParseStatus:

    def test_basic_status_parsing(self):
        client = LMSClient(player_id="00:04:20:ab:cd:ef")
        response = (
            "00:04:20:ab:cd:ef status - 1 tags:aAlcdtK "
            "mode:play title:Comfortably%20Numb artist:Pink%20Floyd "
            "album:The%20Wall duration:382 time:120 "
            "playlist_cur_index:3 playlist_tracks:12 "
            "playlist%20shuffle:1 playlist%20repeat:2"
        )
        status = client.parse_status_response(response)
        assert status.state == PlayState.PLAY
        assert status.title == "Comfortably Numb"
        assert status.artist == "Pink Floyd"
        assert status.album == "The Wall"
        assert status.total_length == 382
        assert status.current_position == 120
        assert status.playlist_index == 3
        assert status.playlist_length == 12
        assert status.shuffle is True
        assert status.repeat == 2

    def test_paused_status(self):
        client = LMSClient()
        response = "00:00:00:00:00:00 status - 1 mode:pause title:Test"
        status = client.parse_status_response(response)
        assert status.state == PlayState.PAUSE
        assert status.title == "Test"

    def test_stop_status(self):
        client = LMSClient()
        response = "00:00:00:00:00:00 status - 1 mode:stop"
        status = client.parse_status_response(response)
        assert status.state == PlayState.STOP

    def test_empty_response(self):
        client = LMSClient()
        status = client.parse_status_response("")
        assert status.state == PlayState.STOP
        assert status.title == ""

    def test_mute_status(self):
        client = LMSClient()
        response = "00:00:00:00:00:00 mixer%20muting:1 mode:play"
        status = client.parse_status_response(response)
        assert status.mute is True

    def test_artwork_url(self):
        client = LMSClient()
        response = "00:00:00:00:00:00 artwork_url:http://img.example.com/art.jpg mode:play"
        status = client.parse_status_response(response)
        assert status.image_url == "http://img.example.com/art.jpg"

    def test_volume_parsing(self):
        client = LMSClient()
        response = "00:00:00:00:00:00 mixer%20volume:75 mode:play"
        status = client.parse_status_response(response)
        assert status.volume == 75

    def test_bitrate_as_quality(self):
        client = LMSClient()
        response = "00:00:00:00:00:00 bitrate:320kbps mode:play"
        status = client.parse_status_response(response)
        assert status.quality == "320kbps"

    def test_etag_from_timestamp(self):
        client = LMSClient()
        response = "00:00:00:00:00:00 playlist_timestamp:9999 mode:stop"
        status = client.parse_status_response(response)
        assert status.etag == "9999"

    def test_float_duration(self):
        client = LMSClient()
        response = "00:00:00:00:00:00 duration:245.5 time:30.2 mode:play"
        status = client.parse_status_response(response)
        assert status.total_length == 245
        assert status.current_position == 30

    def test_invalid_volume_ignored(self):
        client = LMSClient()
        response = "00:00:00:00:00:00 mixer%20volume:abc mode:play"
        status = client.parse_status_response(response)
        assert status.volume == 50  # default

    def test_remote_title_as_service(self):
        client = LMSClient()
        response = "00:00:00:00:00:00 remote_title:Spotify mode:play"
        status = client.parse_status_response(response)
        assert status.service == "Spotify"


class TestLMSClientAsync:

    @pytest.mark.asyncio
    async def test_connect(self):
        mock_reader = AsyncMock()
        mock_writer = AsyncMock()
        mock_connect = AsyncMock(return_value=(mock_reader, mock_writer))
        client = LMSClient(connect_fn=mock_connect)
        await client.connect()
        assert client.connected
        mock_connect.assert_awaited_once_with("localhost", LMS_CLI_PORT)

    @pytest.mark.asyncio
    async def test_disconnect(self):
        mock_reader = AsyncMock()
        mock_writer = MagicMock()
        mock_writer.close = MagicMock()
        mock_connect = AsyncMock(return_value=(mock_reader, mock_writer))
        client = LMSClient(connect_fn=mock_connect)
        await client.connect()
        await client.disconnect()
        assert not client.connected
        mock_writer.close.assert_called_once()

    @pytest.mark.asyncio
    async def test_send_command(self):
        mock_reader = AsyncMock()
        mock_reader.readline = AsyncMock(
            return_value=b"00%3A00%3A00%3A00%3A00%3A00 play\n"
        )
        mock_writer = MagicMock()
        mock_writer.write = MagicMock()
        mock_writer.drain = AsyncMock()
        mock_connect = AsyncMock(return_value=(mock_reader, mock_writer))
        client = LMSClient(connect_fn=mock_connect)
        await client.connect()
        result = await client.send_command("play")
        assert "play" in result
        mock_writer.write.assert_called_once()

    @pytest.mark.asyncio
    async def test_send_command_not_connected(self):
        client = LMSClient()
        with pytest.raises(ConnectionError):
            await client.send_command("play")

    @pytest.mark.asyncio
    async def test_get_status(self):
        response = b"00%3A00%3A00%3A00%3A00%3A00 status - 1 mode%3Aplay title%3ATest\n"
        mock_reader = AsyncMock()
        mock_reader.readline = AsyncMock(return_value=response)
        mock_writer = MagicMock()
        mock_writer.write = MagicMock()
        mock_writer.drain = AsyncMock()
        mock_connect = AsyncMock(return_value=(mock_reader, mock_writer))
        client = LMSClient(connect_fn=mock_connect)
        await client.connect()
        status = await client.get_status()
        assert isinstance(status, BluOSStatus)

    @pytest.mark.asyncio
    async def test_play_command(self):
        mock_reader = AsyncMock()
        mock_reader.readline = AsyncMock(return_value=b"ok\n")
        mock_writer = MagicMock()
        mock_writer.write = MagicMock()
        mock_writer.drain = AsyncMock()
        mock_connect = AsyncMock(return_value=(mock_reader, mock_writer))
        client = LMSClient(connect_fn=mock_connect)
        await client.connect()
        await client.play()
        call_args = mock_writer.write.call_args[0][0].decode()
        assert "play" in call_args

    @pytest.mark.asyncio
    async def test_pause_command(self):
        mock_reader = AsyncMock()
        mock_reader.readline = AsyncMock(return_value=b"ok\n")
        mock_writer = MagicMock()
        mock_writer.write = MagicMock()
        mock_writer.drain = AsyncMock()
        mock_connect = AsyncMock(return_value=(mock_reader, mock_writer))
        client = LMSClient(connect_fn=mock_connect)
        await client.connect()
        await client.pause()
        call_args = mock_writer.write.call_args[0][0].decode()
        assert "pause" in call_args

    @pytest.mark.asyncio
    async def test_stop_command(self):
        mock_reader = AsyncMock()
        mock_reader.readline = AsyncMock(return_value=b"ok\n")
        mock_writer = MagicMock()
        mock_writer.write = MagicMock()
        mock_writer.drain = AsyncMock()
        mock_connect = AsyncMock(return_value=(mock_reader, mock_writer))
        client = LMSClient(connect_fn=mock_connect)
        await client.connect()
        await client.stop()
        call_args = mock_writer.write.call_args[0][0].decode()
        assert "stop" in call_args

    @pytest.mark.asyncio
    async def test_skip_command(self):
        mock_reader = AsyncMock()
        mock_reader.readline = AsyncMock(return_value=b"ok\n")
        mock_writer = MagicMock()
        mock_writer.write = MagicMock()
        mock_writer.drain = AsyncMock()
        mock_connect = AsyncMock(return_value=(mock_reader, mock_writer))
        client = LMSClient(connect_fn=mock_connect)
        await client.connect()
        await client.skip()
        call_args = mock_writer.write.call_args[0][0].decode()
        assert "playlist" in call_args
        assert "%2B1" in call_args

    @pytest.mark.asyncio
    async def test_back_command(self):
        mock_reader = AsyncMock()
        mock_reader.readline = AsyncMock(return_value=b"ok\n")
        mock_writer = MagicMock()
        mock_writer.write = MagicMock()
        mock_writer.drain = AsyncMock()
        mock_connect = AsyncMock(return_value=(mock_reader, mock_writer))
        client = LMSClient(connect_fn=mock_connect)
        await client.connect()
        await client.back()
        call_args = mock_writer.write.call_args[0][0].decode()
        assert "playlist" in call_args
        assert "-1" in call_args

    @pytest.mark.asyncio
    async def test_set_volume(self):
        mock_reader = AsyncMock()
        mock_reader.readline = AsyncMock(return_value=b"ok\n")
        mock_writer = MagicMock()
        mock_writer.write = MagicMock()
        mock_writer.drain = AsyncMock()
        mock_connect = AsyncMock(return_value=(mock_reader, mock_writer))
        client = LMSClient(connect_fn=mock_connect)
        await client.connect()
        await client.set_volume(80)
        call_args = mock_writer.write.call_args[0][0].decode()
        assert "mixer" in call_args
        assert "volume" in call_args
        assert "80" in call_args

    @pytest.mark.asyncio
    async def test_get_playlist(self):
        mock_reader = AsyncMock()
        mock_reader.readline = AsyncMock(return_value=b"ok\n")
        mock_writer = MagicMock()
        mock_writer.write = MagicMock()
        mock_writer.drain = AsyncMock()
        mock_connect = AsyncMock(return_value=(mock_reader, mock_writer))
        client = LMSClient(connect_fn=mock_connect)
        await client.connect()
        await client.get_playlist(0, 50)
        call_args = mock_writer.write.call_args[0][0].decode()
        assert "status" in call_args

    @pytest.mark.asyncio
    async def test_connected_property(self):
        client = LMSClient()
        assert not client.connected


# ---------------------------------------------------------------------------
# LSDP
# ---------------------------------------------------------------------------

class TestLSDPPackets:

    def test_build_response_packet(self):
        packet = build_lsdp_response("My Player", "Squeezebox Touch", 11000)
        assert packet[:4] == LSDP_MAGIC
        assert packet[4] == LSDP_VERSION
        assert packet[5] == LSDP_TYPE_RESPONSE
        port = struct.unpack(">H", packet[6:8])[0]
        assert port == 11000

    def test_build_response_contains_strings(self):
        packet = build_lsdp_response("My Player", "Squeezebox Touch")
        assert b"Squeezebox Touch\x00" in packet
        assert b"My Player\x00" in packet

    def test_parse_response_packet(self):
        packet = build_lsdp_response("Test", "Model", 11000)
        parsed = parse_lsdp_packet(packet)
        assert parsed is not None
        assert parsed["version"] == LSDP_VERSION
        assert parsed["type"] == LSDP_TYPE_RESPONSE
        assert parsed["port"] == 11000
        assert parsed["model"] == "Model"
        assert parsed["name"] == "Test"

    def test_parse_query_packet(self):
        packet = bytearray()
        packet.extend(LSDP_MAGIC)
        packet.append(LSDP_VERSION)
        packet.append(LSDP_TYPE_QUERY)
        packet.extend(struct.pack(">H", 0))
        packet.extend(b"\x00\x00")
        parsed = parse_lsdp_packet(bytes(packet))
        assert parsed is not None
        assert parsed["type"] == LSDP_TYPE_QUERY

    def test_parse_invalid_magic(self):
        packet = b"XXXX" + b"\x01\x01" + struct.pack(">H", 11000) + b"\x00\x00"
        assert parse_lsdp_packet(packet) is None

    def test_parse_too_short(self):
        assert parse_lsdp_packet(b"LSD") is None
        assert parse_lsdp_packet(b"LSDP\x01") is None
        assert parse_lsdp_packet(b"") is None

    def test_roundtrip(self):
        original_name = "Living Room"
        original_model = "Squeezebox Touch"
        original_port = 11000
        packet = build_lsdp_response(original_name, original_model, original_port)
        parsed = parse_lsdp_packet(packet)
        assert parsed["name"] == original_name
        assert parsed["model"] == original_model
        assert parsed["port"] == original_port

    def test_unicode_name(self):
        packet = build_lsdp_response("Wohnzimmer", "Model")
        parsed = parse_lsdp_packet(packet)
        assert parsed["name"] == "Wohnzimmer"

    def test_custom_port(self):
        packet = build_lsdp_response("Test", "Model", 8080)
        parsed = parse_lsdp_packet(packet)
        assert parsed["port"] == 8080


class TestLSDPResponder:

    def test_init_defaults(self):
        responder = LSDPResponder()
        assert responder.player_name == "Squeezebox Touch"
        assert responder.model == DEFAULT_MODEL
        assert responder.api_port == BLUOS_API_PORT

    def test_init_custom(self):
        responder = LSDPResponder(
            player_name="My Player",
            model="Custom",
            api_port=8080,
        )
        assert responder.player_name == "My Player"
        assert responder.model == "Custom"
        assert responder.api_port == 8080

    def test_handle_query_packet(self):
        mock_sock = MagicMock()
        responder = LSDPResponder(
            player_name="Test",
            socket_factory=lambda: mock_sock,
        )
        # Build a query packet
        query = bytearray()
        query.extend(LSDP_MAGIC)
        query.append(LSDP_VERSION)
        query.append(LSDP_TYPE_QUERY)
        query.extend(struct.pack(">H", 0))
        query.extend(b"\x00\x00")

        responder._socket = mock_sock
        responder._handle_packet(bytes(query), ("192.168.1.100", 12345))
        mock_sock.sendto.assert_called_once()
        sent_data = mock_sock.sendto.call_args[0][0]
        parsed = parse_lsdp_packet(sent_data)
        assert parsed["name"] == "Test"
        assert parsed["type"] == LSDP_TYPE_RESPONSE

    def test_ignore_response_packet(self):
        mock_sock = MagicMock()
        responder = LSDPResponder(socket_factory=lambda: mock_sock)
        response = build_lsdp_response("Other", "Model")
        responder._socket = mock_sock
        responder._handle_packet(response, ("192.168.1.100", 12345))
        mock_sock.sendto.assert_not_called()

    def test_ignore_invalid_packet(self):
        mock_sock = MagicMock()
        responder = LSDPResponder(socket_factory=lambda: mock_sock)
        responder._socket = mock_sock
        responder._handle_packet(b"garbage", ("192.168.1.100", 12345))
        mock_sock.sendto.assert_not_called()

    def test_start_and_stop(self):
        mock_sock = MagicMock()
        # Use socket.timeout so the listen loop just retries until stopped
        mock_sock.recvfrom = MagicMock(side_effect=socket.timeout)
        responder = LSDPResponder(socket_factory=lambda: mock_sock)
        responder.start()
        assert responder._running
        assert responder._thread is not None
        # Set _running to False before closing socket to avoid race
        responder._running = False
        import time
        time.sleep(1.5)  # wait for the timeout loop to see _running=False
        responder.stop()
        assert not responder._running
        mock_sock.bind.assert_called_once_with(("0.0.0.0", LSDP_PORT))


# ---------------------------------------------------------------------------
# BluOS API Handler
# ---------------------------------------------------------------------------

class TestBluOSAPIHandler:

    def _make_handler(
        self,
        path="/Status",
        status=None,
        auth_disabled=True,
        auth_token="test-token",
        allowed_hosts=None,
        client_address=("127.0.0.1", 12345),
        authorization=None,
    ):
        """Create a handler with mocked server and request.

        By default ``auth_disabled=True`` so that existing endpoint tests
        keep passing without needing to supply credentials.
        """
        handler_class = BluOSAPIHandler

        # Mock the request
        mock_request = MagicMock()
        mock_request.makefile.return_value = BytesIO()

        # Mock the server
        mock_server = MagicMock()
        mock_server.status = status or BluOSStatus()
        mock_server.auth_token = auth_token
        mock_server.auth_disabled = auth_disabled
        mock_server.allowed_hosts = allowed_hosts if allowed_hosts is not None else list(DEFAULT_ALLOWED_HOSTS)

        # Create handler without calling __init__ fully
        handler = handler_class.__new__(handler_class)
        handler.server = mock_server
        handler.path = path
        handler.client_address = client_address

        # Build headers dict; support Authorization header
        headers = {}
        if authorization:
            headers["Authorization"] = authorization
        handler.headers = headers

        handler.requestline = f"GET {path} HTTP/1.1"
        handler.request_version = "HTTP/1.1"
        handler.command = "GET"

        # Mock response methods
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.wfile = BytesIO()
        handler.log_message = MagicMock()

        return handler

    def test_status_endpoint(self):
        handler = self._make_handler("/Status")
        handler.do_GET()
        handler.send_response.assert_called_with(200)
        output = handler.wfile.getvalue()
        root = fromstring(output.split(b"\n", 1)[1])
        assert root.tag == "status"

    def test_volume_endpoint(self):
        status = BluOSStatus(volume=65)
        handler = self._make_handler("/Volume", status=status)
        handler.do_GET()
        output = handler.wfile.getvalue()
        root = fromstring(output.split(b"\n", 1)[1])
        assert root.tag == "volume"
        assert root.text == "65"

    def test_volume_with_level_param(self):
        handler = self._make_handler("/Volume?level=80")
        handler.do_GET()
        output = handler.wfile.getvalue()
        root = fromstring(output.split(b"\n", 1)[1])
        assert root.text == "80"

    def test_volume_with_invalid_level(self):
        handler = self._make_handler("/Volume?level=abc")
        handler.do_GET()
        handler.send_response.assert_called_with(200)

    def test_play_endpoint(self):
        handler = self._make_handler("/Play")
        handler.do_GET()
        output = handler.wfile.getvalue()
        root = fromstring(output.split(b"\n", 1)[1])
        assert root.tag == "state"
        assert root.text == "play"

    def test_pause_endpoint(self):
        handler = self._make_handler("/Pause")
        handler.do_GET()
        output = handler.wfile.getvalue()
        root = fromstring(output.split(b"\n", 1)[1])
        assert root.text == "pause"

    def test_stop_endpoint(self):
        handler = self._make_handler("/Stop")
        handler.do_GET()
        output = handler.wfile.getvalue()
        root = fromstring(output.split(b"\n", 1)[1])
        assert root.text == "stop"

    def test_skip_endpoint(self):
        handler = self._make_handler("/Skip")
        handler.do_GET()
        output = handler.wfile.getvalue()
        root = fromstring(output.split(b"\n", 1)[1])
        assert root.text == "play"

    def test_back_endpoint(self):
        handler = self._make_handler("/Back")
        handler.do_GET()
        output = handler.wfile.getvalue()
        root = fromstring(output.split(b"\n", 1)[1])
        assert root.text == "play"

    def test_playlist_endpoint(self):
        handler = self._make_handler("/Playlist")
        handler.do_GET()
        output = handler.wfile.getvalue()
        root = fromstring(output.split(b"\n", 1)[1])
        assert root.tag == "playlist"

    def test_browse_endpoint(self):
        handler = self._make_handler("/Browse")
        handler.do_GET()
        output = handler.wfile.getvalue()
        root = fromstring(output.split(b"\n", 1)[1])
        assert root.tag == "browse"

    def test_sync_status_endpoint(self):
        status = BluOSStatus(player_name="Test", mac_address="AA:BB:CC:DD:EE:FF")
        handler = self._make_handler("/SyncStatus", status=status)
        handler.do_GET()
        output = handler.wfile.getvalue()
        root = fromstring(output.split(b"\n", 1)[1])
        assert root.tag == "SyncStatus"
        assert root.find("name").text == "Test"

    def test_info_endpoint(self):
        status = BluOSStatus(player_name="MyTouch", mac_address="11:22:33:44:55:66")
        handler = self._make_handler("/Info", status=status)
        handler.do_GET()
        output = handler.wfile.getvalue()
        root = fromstring(output.split(b"\n", 1)[1])
        assert root.tag == "info"
        assert root.find("name").text == "MyTouch"

    def test_name_endpoint(self):
        status = BluOSStatus(player_name="Living Room")
        handler = self._make_handler("/Name", status=status)
        handler.do_GET()
        output = handler.wfile.getvalue()
        root = fromstring(output.split(b"\n", 1)[1])
        assert root.tag == "name"
        assert root.text == "Living Room"

    def test_unknown_endpoint_404(self):
        handler = self._make_handler("/Unknown")
        handler.do_GET()
        handler.send_response.assert_called_with(404)

    def test_query_params_parsing(self):
        handler = self._make_handler("/Status?timeout=60&etag=12345")
        params = handler._parse_query_params()
        assert params["timeout"] == "60"
        assert params["etag"] == "12345"

    def test_query_params_empty(self):
        handler = self._make_handler("/Status")
        params = handler._parse_query_params()
        assert params == {}

    def test_query_params_no_value(self):
        handler = self._make_handler("/Status?polling")
        params = handler._parse_query_params()
        assert "polling" in params

    def test_get_status_no_server_status(self):
        handler = self._make_handler("/Status")
        handler.server.status = None
        handler.do_GET()
        handler.send_response.assert_called_with(200)

    def test_content_type_header(self):
        handler = self._make_handler("/Status")
        handler.do_GET()
        header_calls = [
            call for call in handler.send_header.call_args_list
            if call[0][0] == "Content-Type"
        ]
        assert len(header_calls) == 1
        assert "application/xml" in header_calls[0][0][1]


# ---------------------------------------------------------------------------
# BluOS API Handler Authentication
# ---------------------------------------------------------------------------

class TestBluOSAPIHandlerAuth:
    """Tests for token-based authentication on the HTTP handler."""

    def _make_handler(
        self,
        path="/Status",
        status=None,
        auth_disabled=False,
        auth_token="secret-token-123",
        allowed_hosts=None,
        client_address=("203.0.113.50", 9999),
        authorization=None,
    ):
        """Create a handler with auth enabled and a non-local client IP."""
        handler_class = BluOSAPIHandler

        mock_server = MagicMock()
        mock_server.status = status or BluOSStatus()
        mock_server.auth_token = auth_token
        mock_server.auth_disabled = auth_disabled
        mock_server.allowed_hosts = allowed_hosts if allowed_hosts is not None else list(DEFAULT_ALLOWED_HOSTS)

        handler = handler_class.__new__(handler_class)
        handler.server = mock_server
        handler.path = path
        handler.client_address = client_address

        headers = {}
        if authorization:
            headers["Authorization"] = authorization
        handler.headers = headers

        handler.requestline = f"GET {path} HTTP/1.1"
        handler.request_version = "HTTP/1.1"
        handler.command = "GET"
        handler.send_response = MagicMock()
        handler.send_header = MagicMock()
        handler.end_headers = MagicMock()
        handler.wfile = BytesIO()
        handler.log_message = MagicMock()
        return handler

    def test_unauthenticated_request_returns_401(self):
        handler = self._make_handler()
        handler.do_GET()
        handler.send_response.assert_called_with(401)
        assert handler.wfile.getvalue() == b"Unauthorized"

    def test_bearer_token_header_succeeds(self):
        handler = self._make_handler(
            authorization="Bearer secret-token-123",
        )
        handler.do_GET()
        handler.send_response.assert_called_with(200)

    def test_wrong_bearer_token_returns_401(self):
        handler = self._make_handler(
            authorization="Bearer wrong-token",
        )
        handler.do_GET()
        handler.send_response.assert_called_with(401)

    def test_query_param_token_succeeds(self):
        handler = self._make_handler(
            path="/Status?token=secret-token-123",
        )
        handler.do_GET()
        handler.send_response.assert_called_with(200)

    def test_wrong_query_param_token_returns_401(self):
        handler = self._make_handler(
            path="/Status?token=bad-token",
        )
        handler.do_GET()
        handler.send_response.assert_called_with(401)

    def test_auth_disabled_bypasses_check(self):
        handler = self._make_handler(auth_disabled=True)
        handler.do_GET()
        handler.send_response.assert_called_with(200)

    def test_auth_disabled_env_var(self):
        with patch.dict(os.environ, {"BLUOS_AUTH_DISABLED": "1"}):
            # Need to check via the handler; simulate by setting flag
            handler = self._make_handler(auth_disabled=True)
            handler.do_GET()
            handler.send_response.assert_called_with(200)

    def test_localhost_allowed_without_token(self):
        handler = self._make_handler(
            client_address=("127.0.0.1", 12345),
        )
        handler.do_GET()
        handler.send_response.assert_called_with(200)

    def test_ipv6_localhost_allowed(self):
        handler = self._make_handler(
            client_address=("::1", 12345),
        )
        handler.do_GET()
        handler.send_response.assert_called_with(200)

    def test_local_subnet_allowed(self):
        handler = self._make_handler(
            client_address=("192.168.1.42", 12345),
        )
        handler.do_GET()
        handler.send_response.assert_called_with(200)

    def test_external_ip_rejected(self):
        handler = self._make_handler(
            client_address=("203.0.113.50", 9999),
            allowed_hosts=["127.0.0.1"],
        )
        handler.do_GET()
        handler.send_response.assert_called_with(401)

    def test_post_unauthenticated_returns_401(self):
        handler = self._make_handler(path="/Play")
        handler.do_POST()
        handler.send_response.assert_called_with(401)

    def test_post_authenticated_succeeds(self):
        handler = self._make_handler(
            path="/Play",
            authorization="Bearer secret-token-123",
        )
        handler.do_POST()
        handler.send_response.assert_called_with(200)

    def test_www_authenticate_header_on_401(self):
        handler = self._make_handler()
        handler.do_GET()
        header_calls = [
            call for call in handler.send_header.call_args_list
            if call[0][0] == "WWW-Authenticate"
        ]
        assert len(header_calls) == 1
        assert header_calls[0][0][1] == "Bearer"


class TestIsHostAllowed:

    def test_exact_ipv4_match(self):
        assert _is_host_allowed("127.0.0.1", ["127.0.0.1"]) is True

    def test_exact_ipv4_no_match(self):
        assert _is_host_allowed("10.0.0.1", ["127.0.0.1"]) is False

    def test_cidr_match(self):
        assert _is_host_allowed("192.168.1.50", ["192.168.0.0/16"]) is True

    def test_cidr_no_match(self):
        assert _is_host_allowed("203.0.113.1", ["192.168.0.0/16"]) is False

    def test_ipv6_localhost(self):
        assert _is_host_allowed("::1", ["::1"]) is True

    def test_empty_list(self):
        assert _is_host_allowed("127.0.0.1", []) is False

    def test_invalid_client_ip(self):
        assert _is_host_allowed("not-an-ip", ["127.0.0.1"]) is False

    def test_invalid_entry_skipped(self):
        assert _is_host_allowed("127.0.0.1", ["bad-entry", "127.0.0.1"]) is True


class TestBluOSHTTPServer:

    def test_generates_token(self):
        with patch.object(HTTPServer, "__init__", return_value=None):
            server = BluOSHTTPServer(("0.0.0.0", 11000), BluOSAPIHandler)
            assert server.auth_token
            assert len(server.auth_token) > 10

    def test_custom_token(self):
        with patch.object(HTTPServer, "__init__", return_value=None):
            server = BluOSHTTPServer(
                ("0.0.0.0", 11000), BluOSAPIHandler, auth_token="my-token"
            )
            assert server.auth_token == "my-token"

    def test_auth_disabled_flag(self):
        with patch.object(HTTPServer, "__init__", return_value=None):
            server = BluOSHTTPServer(
                ("0.0.0.0", 11000), BluOSAPIHandler, auth_disabled=True
            )
            assert server.auth_disabled is True

    def test_auth_disabled_env_var(self):
        with patch.object(HTTPServer, "__init__", return_value=None):
            with patch.dict(os.environ, {"BLUOS_AUTH_DISABLED": "1"}):
                server = BluOSHTTPServer(
                    ("0.0.0.0", 11000), BluOSAPIHandler
                )
                assert server.auth_disabled is True

    def test_custom_allowed_hosts(self):
        with patch.object(HTTPServer, "__init__", return_value=None):
            server = BluOSHTTPServer(
                ("0.0.0.0", 11000),
                BluOSAPIHandler,
                allowed_hosts=["10.0.0.0/8"],
            )
            assert server.allowed_hosts == ["10.0.0.0/8"]

    def test_default_allowed_hosts(self):
        with patch.object(HTTPServer, "__init__", return_value=None):
            server = BluOSHTTPServer(("0.0.0.0", 11000), BluOSAPIHandler)
            assert "127.0.0.1" in server.allowed_hosts
            assert "::1" in server.allowed_hosts


# ---------------------------------------------------------------------------
# BluOS Facade (orchestrator)
# ---------------------------------------------------------------------------

class TestBluOSFacade:

    def test_init_defaults(self):
        facade = BluOSFacade()
        assert facade.player_name == "Squeezebox Touch"
        assert facade.mac_address == "00:00:00:00:00:00"
        assert facade.lms_host == "localhost"
        assert facade.api_port == BLUOS_API_PORT

    def test_init_custom(self):
        facade = BluOSFacade(
            player_name="My Player",
            mac_address="AA:BB:CC:DD:EE:FF",
            lms_host="192.168.1.10",
            api_port=9999,
        )
        assert facade.player_name == "My Player"
        assert facade.mac_address == "AA:BB:CC:DD:EE:FF"
        assert facade.lms_host == "192.168.1.10"
        assert facade.api_port == 9999

    def test_dependency_injection(self):
        mock_lms = MagicMock(spec=LMSClient)
        mock_lsdp = MagicMock(spec=LSDPResponder)
        facade = BluOSFacade(
            lms_client=mock_lms,
            lsdp_responder=mock_lsdp,
        )
        assert facade.lms_client is mock_lms
        assert facade.lsdp_responder is mock_lsdp

    def test_initial_status(self):
        facade = BluOSFacade(player_name="Test", mac_address="AA:BB:CC:DD:EE:FF")
        assert facade.status.player_name == "Test"
        assert facade.status.mac_address == "AA:BB:CC:DD:EE:FF"
        assert facade.status.state == PlayState.STOP

    @pytest.mark.asyncio
    async def test_handle_play(self):
        mock_lms = AsyncMock(spec=LMSClient)
        facade = BluOSFacade(lms_client=mock_lms)
        result = await facade.handle_play()
        mock_lms.play.assert_awaited_once()
        assert result.state == PlayState.PLAY

    @pytest.mark.asyncio
    async def test_handle_pause(self):
        mock_lms = AsyncMock(spec=LMSClient)
        facade = BluOSFacade(lms_client=mock_lms)
        result = await facade.handle_pause()
        mock_lms.pause.assert_awaited_once()
        assert result.state == PlayState.PAUSE

    @pytest.mark.asyncio
    async def test_handle_stop(self):
        mock_lms = AsyncMock(spec=LMSClient)
        facade = BluOSFacade(lms_client=mock_lms)
        result = await facade.handle_stop()
        mock_lms.stop.assert_awaited_once()
        assert result.state == PlayState.STOP

    @pytest.mark.asyncio
    async def test_handle_skip(self):
        mock_lms = AsyncMock(spec=LMSClient)
        facade = BluOSFacade(lms_client=mock_lms)
        await facade.handle_skip()
        mock_lms.skip.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_handle_back(self):
        mock_lms = AsyncMock(spec=LMSClient)
        facade = BluOSFacade(lms_client=mock_lms)
        await facade.handle_back()
        mock_lms.back.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_handle_volume(self):
        mock_lms = AsyncMock(spec=LMSClient)
        facade = BluOSFacade(lms_client=mock_lms)
        result = await facade.handle_volume(85)
        mock_lms.set_volume.assert_awaited_once_with(85)
        assert result.volume == 85

    @pytest.mark.asyncio
    async def test_handle_volume_clamped(self):
        mock_lms = AsyncMock(spec=LMSClient)
        facade = BluOSFacade(lms_client=mock_lms)
        result = await facade.handle_volume(150)
        assert result.volume == 100

    @pytest.mark.asyncio
    async def test_start_and_stop(self):
        mock_lms = AsyncMock(spec=LMSClient)
        mock_lsdp = MagicMock(spec=LSDPResponder)
        mock_http = MagicMock()
        mock_http.serve_forever = MagicMock()
        mock_http.shutdown = MagicMock()

        facade = BluOSFacade(
            lms_client=mock_lms,
            lsdp_responder=mock_lsdp,
            http_server=mock_http,
        )
        await facade.start()
        mock_lms.connect.assert_awaited_once()
        mock_lsdp.start.assert_called_once()

        # Give poll task a moment, then stop
        await asyncio.sleep(0.01)
        await facade.stop()
        mock_http.shutdown.assert_called_once()
        mock_lsdp.stop.assert_called_once()
        mock_lms.disconnect.assert_awaited_once()


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

class TestEdgeCases:

    def test_play_state_enum_values(self):
        assert PlayState.PLAY.value == "play"
        assert PlayState.PAUSE.value == "pause"
        assert PlayState.STOP.value == "stop"
        assert PlayState.STREAM.value == "stream"

    def test_status_xml_all_defaults(self):
        """Ensure default status produces valid XML."""
        status = BluOSStatus()
        elem = build_status_xml(status)
        xml_bytes = xml_to_bytes(elem)
        parsed = fromstring(xml_bytes.split(b"\n", 1)[1])
        assert parsed.tag == "status"
        assert parsed.find("state").text == "stop"

    def test_lsdp_response_default_port(self):
        packet = build_lsdp_response("Test")
        parsed = parse_lsdp_packet(packet)
        assert parsed["port"] == BLUOS_API_PORT

    def test_empty_playlist_xml(self):
        elem = build_playlist_xml([], 0, 0)
        xml_bytes = xml_to_bytes(elem)
        parsed = fromstring(xml_bytes.split(b"\n", 1)[1])
        assert parsed.get("length") == "0"

    def test_special_characters_in_title(self):
        status = BluOSStatus(title='Song "With" <Special> & Chars')
        elem = build_status_xml(status)
        xml_bytes = xml_to_bytes(elem)
        # Should not raise during XML serialization
        parsed = fromstring(xml_bytes.split(b"\n", 1)[1])
        assert "&" in parsed.find("title1").text

    def test_volume_boundary_zero(self):
        assert lms_volume_to_bluos(0) == 0
        assert bluos_volume_to_lms(0) == 0

    def test_volume_boundary_hundred(self):
        assert lms_volume_to_bluos(100) == 100
        assert bluos_volume_to_lms(100) == 100

    def test_lms_client_default_port(self):
        client = LMSClient()
        assert client.port == LMS_CLI_PORT

    def test_constants(self):
        assert BLUOS_API_PORT == 11000
        assert LSDP_PORT == 11430
        assert LMS_CLI_PORT == 9090
        assert LSDP_MAGIC == b"LSDP"

    def test_sync_status_empty_slaves(self):
        elem = build_sync_status_xml("P", "00:00:00:00:00:00", slaves=[])
        assert len(elem.findall("slave")) == 0

    def test_browse_item_minimal(self):
        items = [{"text": "Minimal"}]
        elem = build_browse_xml(items)
        item = elem.findall("item")[0]
        assert item.find("text").text == "Minimal"
        assert item.get("type") is None

    def test_playlist_entry_missing_keys(self):
        entries = [{}]
        elem = build_playlist_xml(entries, 0, 1)
        song = elem.findall("song")[0]
        assert song.find("title").text == ""

    def test_lms_parse_mac_address_skip(self):
        """Ensure MAC address hex pairs in response don't pollute tags."""
        client = LMSClient(player_id="AA:BB:CC:DD:EE:FF")
        response = "AA:BB:CC:DD:EE:FF mode:play"
        status = client.parse_status_response(response)
        assert status.state == PlayState.PLAY
