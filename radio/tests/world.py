#!/usr/bin/env python3
"""A small house for the Radio to live in: a station directory with streams, a music server that speaks
Slimproto and JSON, and a BluOS player. Written from the published protocol descriptions, not from the
Radio's own code, so that the two check each other. Everything received is written to a log.

Usage: world.py OWN_IP BROADCAST LOGFILE   (run it in its own network namespace, see run-world.sh)
"""
import json, os, socket, socketserver, struct, sys, threading, time, urllib.parse, zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

IP, BCAST, LOG = sys.argv[1:4]
BIND = os.environ.get("WORLD_BIND", IP)  # differs when the Radio reaches this machine by another address
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
lock = threading.Lock()


def log(*a):
    with lock, open(LOG, "a") as f:
        f.write(" ".join(str(x) for x in a) + "\n")


def data(n):
    with open(os.path.join(DATA, n), "rb") as f:
        return f.read()


def png(w, h, rgb):
    raw = b"".join(b"\0" + b"".join(bytes((rgb[0] * (x + 60) // (w + 60), rgb[1] * (y + 60) // (h + 60), rgb[2])) for x in range(w)) for y in range(h))
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b"")


NAMES = ["Bayern Test 1", "Deutschlandfunk Beispiel", "Radio Mustermann mit einem wirklich sehr langen Namen", "Jazz im Keller", "Klassik Probe",
         "Nordlicht FM", "Rock Muster", "Schlager Attrappe", "Alpenradio", "Hafen Welle", "Electro Demo", "Café Sonntag"]


def stations():
    r = []
    for i, n in enumerate(NAMES):
        r.append(dict(stationuuid="u%d" % i, name=n, url="http://%s:8000/stream/%d" % (IP, i), url_resolved="http://%s:8000/stream/%d" % (IP, i),
                      favicon="" if i % 4 == 3 else "http://%s:8000/logo/%d.png" % (IP, i), countrycode="DE", country="Germany",
                      codec="MP3" if i != 4 else "AAC", tags="test", bitrate=128, hls=0))
    r.append(dict(r[0], stationuuid="low", bitrate=48))
    r.append(dict(stationuuid="bad", name="Verschwundene Station", url="http://%s:8000/nothing" % IP, url_resolved="", favicon="", countrycode="DE", codec="MP3", bitrate=128, tags=""))
    return r


class Quiet(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def out(self, body, ctype="application/json", status=200):
        if isinstance(body, str):
            body = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Radio(Quiet):
    def do_GET(self):
        log("radio", self.path)
        if self.path.startswith("/json"):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            s = stations()
            if "name" in q:
                s = [x for x in s if q["name"][0].lower() in x["name"].lower()]
            return self.out(json.dumps(s))
        if self.path.startswith("/logo"):
            i = int(self.path[6:-4])
            return self.out(png(180, 140 if i % 3 else 180, [(230, 80, 60), (60, 160, 230), (90, 200, 90), (240, 200, 60)][i % 4]), "image/png")
        if self.path.startswith("/stream/"):
            i = int(self.path[8:])
            meta = self.headers.get("Icy-MetaData") == "1"
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg" if i != 4 else "audio/aac")
            if meta:
                self.send_header("icy-metaint", "8000")
            self.send_header("icy-name", NAMES[i])
            self.send_header("Connection", "close")
            self.end_headers()
            body = data("tone.mp3" if i != 4 else "tone.aac")
            pos, start, sent = 0, time.time(), 0
            title = "StreamTitle='Beispielband - Ein Lied mit einem ziemlich langen Titel zum Ausprobieren';".encode()
            title += b"\0" * (-len(title) % 16)
            try:
                while True:
                    b = (body * 2)[pos:pos + 8000]
                    pos = (pos + 8000) % len(body)
                    self.wfile.write(b)
                    if meta:
                        self.wfile.write(bytes([len(title) // 16]) + title if sent == 0 else b"\0")
                    sent += 8000
                    ahead = sent / 16000 - 8 - (time.time() - start)
                    if ahead > 0:
                        time.sleep(ahead)
            except OSError:
                return
        self.out("gone", "text/plain", 404)


# ---- Music server ----
class Server:
    playing = "stop"
    started = 0
    conn = None
    volume = 40
    track = 0
    heard = ready = False


T = ["Erstes Stück", "Zweites Stück mit längerem Namen", "Drittes Stück"]


def slim_send(op, d):
    if Server.conn:
        Server.conn.sendall(struct.pack(">H", len(d) + 4) + op + d)


def strm(cmd, extra=b"", fmt=b"m", rate=b"?", gain=0):
    slim_send(b"strm", cmd + b"1" + fmt + b"???" + b"?" + bytes([10, 0, 0]) + b"0" + bytes([0, 5, 0]) + struct.pack(">IHI", gain, 9000, 0) + extra)


def play(n):
    Server.track, Server.playing, Server.started = n % 3, "play", time.time()
    Server.heard = Server.ready = False
    strm(b"s", b"GET /file.mp3?n=%d HTTP/1.0\r\n\r\n" % n)


def slim_tcp():
    s = socket.create_server((BIND, 3483))
    while True:
        c, a = s.accept()
        c.settimeout(None)
        try:
            buf = b""
            while True:
                b = c.recv(4096)
                if not b:
                    break
                buf += b
                while len(buf) >= 8:
                    n = struct.unpack(">I", buf[4:8])[0]
                    if len(buf) < 8 + n:
                        break
                    op, d, buf = buf[:4], buf[8:8 + n], buf[8 + n:]
                    if op == b"HELO":
                        log("slim HELO device", d[0], "mac", d[2:8].hex(), "caps", d[36:].decode("latin1"))
                        Server.conn = c
                        strm(b"q")
                        slim_send(b"setd", b"\0")
                        slim_send(b"aude", b"\1\1")
                        slim_send(b"audg", struct.pack(">IIBBII", 0, 0, 1, 255, 6554, 6554))
                    elif op == b"STAT":
                        ev = d[:4].decode("latin1")
                        log("slim STAT", ev, "ms", struct.unpack(">I", d[43:47])[0])
                        # The next track goes out once the last one sent is both decoded and heard.
                        Server.heard |= ev == "STMs"
                        Server.ready |= ev == "STMd"
                        if Server.heard and Server.ready and Server.playing == "play":
                            play(Server.track + 1)
                    else:
                        log("slim", op.decode("latin1"), d[:60])
        except OSError:
            pass
        Server.conn = None
        log("slim gone")


def slim_udp():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("", 3483))
    while True:
        d, a = s.recvfrom(1500)
        if d[:1] == b"e":
            r = b"E"
            for k, v in ((b"NAME", b"Musikzimmer"), (b"JSON", b"9000"), (b"VERS", b"9.0.2"), (b"UUID", b"0000-1111")):
                r += k + bytes([len(v)]) + v
            s.sendto(r, a)


def menu(items, **k):
    return dict(k, offset=0, count=k.get("count", len(items)), item_loop=items)


class Lms(Quiet):
    def do_GET(self):
        log("lms GET", self.path)
        if self.path.startswith("/file"):
            return self.out(data("tone.mp3") * 3, "audio/mpeg")
        self.out(png(200, 200, (200, 120, 200)), "image/png")

    def do_POST(self):
        q = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        cmd = [str(x) for x in q["params"][1]]
        log("lms", " ".join(cmd))
        r = {}
        if cmd[0] == "menu":
            r = menu([
                {"id": "myMusicArtists", "node": "myMusic", "text": "Artists", "weight": 10, "actions": {"go": {"cmd": ["browselibrary", "items"], "params": {"mode": "artists", "menu": 1}}}},
                {"id": "ytmusic", "node": "home", "text": "YouTube Music", "weight": 20, "actions": {"go": {"cmd": ["ytmusic", "items"], "params": {"menu": "ytmusic"}}}},
                {"id": "favorites", "node": "home", "text": "Favorites", "weight": 5, "actions": {"go": {"cmd": ["favorites", "items"], "params": {"menu": "favorites"}}}},
                {"id": "search", "node": "home", "text": "Search", "weight": 30, "input": {"len": 1, "title": "Search music"}, "actions": {"go": {"cmd": ["search", "items"], "params": {"menu": "search", "search": "__TAGGEDINPUT__"}}}},
                {"id": "episode", "node": "home", "text": "Episode", "weight": 40, "window": {"icon-id": "plugins/episode.png"}, "actions": {"go": {"cmd": ["episode", "items"]}}},
                {"id": "settingsAlarm", "node": "settings", "text": "Alarm", "actions": {"go": {"cmd": ["alarmsettings"]}}}])
        elif cmd[0] == "status" and "menu:menu" not in cmd:
            t = time.time() - Server.started if Server.playing == "play" else 0
            r = {"mode": Server.playing, "time": t, "duration": 215, "playlist_tracks": 3, "mixer volume": Server.volume,
                 "playlist_loop": [{"title": T[Server.track], "artist": "Die Attrappen", "album": "Probealbum", "url": "file:///music/%d.flac" % Server.track, "coverid": "c%d" % Server.track}]}
        elif cmd[:2] == ["episode", "items"]:
            r = menu([{"text": t, "style": "item_" + v, "actions": {"go": {"cmd": ["episode", "playlist", v], "nextWindow": w}}}
                      for t, v, w in (("Add to end", "add", "parentNoRefresh"), ("Play next", "insert", "parentNoRefresh"), ("Start", "play", "nowPlaying"))])
        elif cmd[1:2] == ["items"] or cmd[0] == "status":
            tag = [c for c in cmd if c.startswith("search:")]
            start = int(cmd[2]) if len(cmd) > 2 and cmd[2].isdigit() else 0
            total = 230 if cmd[0] == "browselibrary" else 3
            items = [{"text": ("%s %d" % (tag[0][7:] if tag else "Eintrag", i)) + "\nDie Attrappen", "icon-id": "x%d" % i, "params": {"item_id": i}, "style": "itemplay"} for i in range(start, min(total, start + 100))]
            r = menu(items, count=total, base={"actions": {"go": {"cmd": [cmd[0], "playlist", "play"], "itemsParams": "params", "nextWindow": "nowPlaying"},
                                             "play": {"cmd": [cmd[0], "playlist", "play"], "itemsParams": "params"},
                                             "add": {"cmd": [cmd[0], "playlist", "add"], "itemsParams": "params"}}})
        elif "play" in cmd:
            play(0)
        elif cmd[0] == "stop":
            Server.playing = "stop"
            strm(b"q")
        elif cmd[0] == "pause":
            Server.playing = "pause" if Server.playing == "play" else "play"
            strm(b"p" if Server.playing == "pause" else b"u")
        elif cmd[0] == "button":
            play(Server.track + (1 if cmd[1] == "jump_fwd" else 2))
        elif cmd[:2] == ["mixer", "volume"]:
            Server.volume = int(cmd[2])
        self.out(json.dumps({"id": q.get("id"), "result": r}))


# ---- BluOS player ----
class P:
    state, vol, tag, title = "pause", 25, 1, "Abendkonzert"


cond = threading.Condition()


class Blu(Quiet):
    def do_GET(self):
        log("blu", self.path)
        u = urllib.parse.urlparse(self.path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        with cond:
            if u.path == "/Status":
                if q.get("etag") == str(P.tag):
                    cond.wait_for(lambda: q["etag"] != str(P.tag), float(q.get("timeout", 100)))
                return self.out('<status etag="%d"><album>Album</album><artist>Orchester</artist><canSeek>1</canSeek><image>/Artwork?x=1</image><mute>0</mute><prid>1</prid><secs>12</secs><service>TuneIn</service>'
                                '<serviceName>YouTube Music</serviceName><state>%s</state><streamFormat>AAC 256</streamFormat><title1>%s</title1><title2>Orchester</title2><title3>Album</title3><totlen>300</totlen><volume>%d</volume></status>'
                                % (P.tag, P.state, P.title, P.vol), "text/xml")
            if u.path == "/Presets":
                return self.out('<presets prid="1"><preset id="1" name="Morgenradio" url="x" image="/i/1.png"/><preset id="2" name="Abendradio" url="y"/></presets>', "text/xml")
            if u.path == "/Browse":
                if "key" not in q:
                    return self.out('<browse sid="0" type="menu"><item text="Amazon Music" image="/i/a.png" browseKey="Amazon:" type="link"/><item text="YouTube Music" image="/i/y.png" browseKey="YT:" type="link"/></browse>', "text/xml")
                return self.out('<browse serviceName="S" searchKey="YT:search" type="menu"><category text="Für dich"><item text="Mischung &amp; mehr" text2="50 Titel" playURL="/Add?id=7&amp;playnow=1" type="playlist"/></category></browse>', "text/xml")
            if u.path in ("/Artwork",) or u.path.startswith("/i/"):
                return self.out(png(150, 150, (60, 90, 220)), "image/png")
            if u.path in ("/Play", "/Add", "/Preset"):
                P.state = "play"
            if u.path in ("/Pause", "/Stop"):
                P.state = u.path[1:].lower()
            if u.path == "/Volume" and "level" in q:
                P.vol = int(q["level"])
            if u.path == "/Skip":
                P.title = "Zugabe"
            P.tag += 1
            cond.notify_all()
        self.out("<ok/>", "text/xml")


# ---- A phone that sends by AirPlay (classic, unencrypted PCM) ----
def phone(radio):
    time.sleep(4)
    ctl, tim, aud = [socket.socket(socket.AF_INET, socket.SOCK_DGRAM) for _ in range(3)]
    for k in (ctl, tim, aud):
        k.bind((IP, 0))
    c = socket.create_connection((radio, 5000), 5)
    f = c.makefile("rb")
    seq = [0]
    ntp = lambda t: struct.pack(">II", int(t) + 2208988800, int((t % 1) * 2 ** 32))

    def timing():
        while True:
            d, a = tim.recvfrom(100)
            n = ntp(time.time())
            tim.sendto(b"\x80\xd3\0\7" + b"\0" * 4 + d[24:32] + n + n, a)
    threading.Thread(target=timing, daemon=True).start()

    def rtsp(m, body=b"", ctype="", **h):
        seq[0] += 1
        r = "%s rtsp://%s/1 RTSP/1.0\r\nCSeq: %d\r\nDACP-ID: AB12\r\nActive-Remote: 99\r\nUser-Agent: iTunes/12\r\n" % (m, IP, seq[0])
        for k, v in h.items():
            r += "%s: %s\r\n" % (k.replace("_", "-"), v)
        if body:
            r += "Content-Type: %s\r\nContent-Length: %d\r\n" % (ctype, len(body))
        c.sendall(r.encode() + b"\r\n" + body)
        st, hd = f.readline().decode().strip(), {}
        while True:
            l = f.readline().decode().strip()
            if not l:
                break
            k, v = l.split(":", 1)
            hd[k.lower()] = v.strip()
        f.read(int(hd.get("content-length", 0)))
        log("phone", m, st)
        return hd
    rtsp("OPTIONS")
    rtsp("ANNOUNCE", ("v=0\r\no=iTunes 1 0 IN IP4 %s\r\ns=iTunes\r\nc=IN IP4 %s\r\nt=0 0\r\nm=audio 0 RTP/AVP 96\r\na=rtpmap:96 L16/44100/2\r\n" % (IP, radio)).encode(), "application/sdp")
    h = rtsp("SETUP", Transport="RTP/AVP/UDP;unicast;interleaved=0-1;mode=record;control_port=%d;timing_port=%d" % (ctl.getsockname()[1], tim.getsockname()[1]))
    port = {k: int(v) for k, v in (x.split("=") for x in h["transport"].split(";") if "_port=" in x)}
    base, s0 = 100000, 1000
    rtsp("RECORD", Session="1", Range="npt=0-", RTP_Info="seq=%d;rtptime=%d" % (s0, base))
    rtsp("SET_PARAMETER", b"volume: -15.0\r\n", "text/parameters")
    item = lambda k, v: k + struct.pack(">I", len(v)) + v
    rtsp("SET_PARAMETER", item(b"mlit", item(b"minm", "Vom Telefon".encode()) + item(b"asar", b"Testband") + item(b"asal", b"Testalbum")), "application/x-dmap-tagged", RTP_Info="rtptime=%d" % base)
    tone, pos = bytearray(), 0
    import math
    for i in range(44100):
        v = int(9000 * math.sin(2 * math.pi * 500 * i / 44100))
        tone += struct.pack(">hh", v, v)
    t0, n = time.time(), 0
    while time.time() - t0 < 6:
        if n % 125 == 0:
            rt = base + n * 352
            ctl.sendto((b"\x90" if n == 0 else b"\x80") + b"\xd4\0\7" + struct.pack(">I", rt) + ntp(t0 + n * 352 / 44100) + struct.pack(">I", rt + 77175), (radio, port["control_port"]))
        b = bytes((tone + tone[:1408])[pos:pos + 1408])
        pos = (pos + 1408) % len(tone)
        aud.sendto(b"\x80" + (b"\xe0" if n == 0 else b"\x60") + struct.pack(">HII", (s0 + n) & 65535, base + n * 352, 7) + b, (radio, port["server_port"]))
        n += 1
        w = t0 + n * 352 / 44100 - time.time()
        if w > 0:
            time.sleep(w)
    rtsp("TEARDOWN", Session="1")
    log("phone done")


def dacp():
    """Answers the search for the phone's remote control and writes down the orders."""
    m = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    m.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    m.bind(("", 5353))
    m.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton("224.0.0.251") + socket.inet_aton(IP))
    want = b"\x11iTunes_Ctrl_AB12\x05_dacp\x04_tcp\x05local\0".replace(b"\x11", b"\x10")
    while True:
        d, a = m.recvfrom(2000)
        if want in d and not d[2] & 0x80:
            m.sendto(b"\0\0\x84\0\0\0\0\1\0\0\0\0" + want + struct.pack(">HHIHHHH", 33, 1, 120, 8, 0, 0, 3689) + b"\0\0", a)


class Remote(Quiet):
    def do_GET(self):
        log("remote", self.path, self.headers.get("Active-Remote"))
        self.out(b"", "text/plain", 204)


def lsdp():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.bind(("", 11430))
    st = lambda b: bytes([len(b)]) + b
    txt = {b"name": "Küche".encode(), b"port": b"11000", b"model": b"N130", b"version": b"4.8.0"}
    rec = struct.pack(">HB", 1, len(txt)) + b"".join(st(k) + st(v) for k, v in txt.items())
    m = b"A" + st(bytes.fromhex("90563f000001")) + st(socket.inet_aton(IP)) + b"\1" + rec
    pkt = bytes([6]) + b"LSDP\1" + bytes([len(m) + 1]) + m
    while True:
        d, a = s.recvfrom(1500)
        if a[0] == IP:
            continue
        if d[1:5] == b"LSDP":
            kind = chr(d[d[0] + 1])
            log("lsdp", kind, d.hex())
            if kind == "Q":
                s.sendto(pkt, (BCAST, 11430))


class Http(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):  # the standard one asks for a host name, which takes seconds without DNS
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address


if __name__ == "__main__":
    for h, p in ((Radio, 8000), (Lms, 9000), (Blu, 11000)):
        threading.Thread(target=Http((BIND, p), h).serve_forever, daemon=True).start()
    if os.environ.get("WORLD_PHONE"):
        threading.Thread(target=Http((IP, 3689), Remote).serve_forever, daemon=True).start()
        threading.Thread(target=dacp, daemon=True).start()
        threading.Thread(target=phone, args=(os.environ["WORLD_PHONE"],), daemon=True).start()
    for f in (slim_tcp, slim_udp):
        threading.Thread(target=f, daemon=True).start()
    log("ready")
    lsdp()
