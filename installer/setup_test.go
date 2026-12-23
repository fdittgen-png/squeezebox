package main

import (
	"archive/tar"
	"archive/zip"
	"bytes"
	"io"
	"math/rand"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func tree() *Node {
	r := &Node{Mode: modeDir | 0755, Children: map[string]*Node{}}
	noise := make([]byte, 3*blockSize+17)
	rand.New(rand.NewSource(1)).Read(noise)
	r.put("bin/noise", &Node{Mode: modeReg | 0755, Data: noise})
	r.put("bin/again", &Node{Mode: modeReg | 0644, Data: noise})
	r.put("etc/text", &Node{Mode: modeReg | 0600, UID: 7, GID: 8, Data: bytes.Repeat([]byte("line\n"), 5000)})
	r.put("etc/empty", &Node{Mode: modeReg | 0644})
	r.put("etc/zero", &Node{Mode: modeReg | 0644, Data: make([]byte, 2*blockSize)})
	r.put("link", &Node{Mode: modeLink | 0777, Data: []byte("bin/noise")})
	r.put("dev/fb0", &Node{Mode: 0x2000 | 0660, Rdev: 29 << 8})
	r.put("void/x", &Node{Mode: modeDir | 0700, Children: map[string]*Node{}})
	return r
}

func TestCramfs(t *testing.T) {
	a := tree()
	b, err := writeCramfs(a, "test")
	if err != nil {
		t.Fatal(err)
	}
	c, err := readCramfs(b)
	if err != nil {
		t.Fatal(err)
	}
	if err := same(a, c, ""); err != nil {
		t.Fatal(err)
	}
	c.find("etc/text").Data[3]++
	if same(a, c, "") == nil {
		t.Fatal("a difference was not seen")
	}
	r := rand.New(rand.NewSource(2))
	for i := 0; i < 300; i++ {
		d := append([]byte(nil), b...)
		d[r.Intn(len(d))] ^= byte(1 + r.Intn(255))
		if _, err := readCramfs(d); err == nil {
			t.Fatal("damage was not seen")
		}
	}
}

func TestNeighbours(t *testing.T) {
	// Windows in German and English, Linux, macOS
	n := neighbours("Schnittstelle: 192.168.1.10 --- 0x5\r\n  Internetadresse       Physische Adresse     Typ\r\n  192.168.1.23          00-04-20-1a-2b-3c     dynamisch\r\n  192.168.1.255         ff-ff-ff-ff-ff-ff     statisch\r\n" +
		"10.0.0.7         0x1         0x2         00:04:20:aa:bb:cc     *        eth0\n10.0.0.8         0x1         0x0         00:00:00:00:00:00     *        eth0\n" +
		"? (192.168.0.9) at 0:4:20:1:2:3 on en0 ifscope [ethernet]\n")
	for ip, mac := range map[string]string{"192.168.1.23": "0004201a2b3c", "10.0.0.7": "000420aabbcc", "192.168.0.9": "000420010203"} {
		if n[ip] != mac {
			t.Errorf("%s: %q", ip, n[ip])
		}
	}
}

func TestDevices(t *testing.T) {
	if d := deviceFor("Processor\t: ARM926EJ-S\n\nHardware\t: Logitech MX25 Baby Board\nRevision\t: 0007\n"); d == nil || d.ID != "baby" {
		t.Error("the Radio is not recognised")
	}
	if d := deviceFor("Processor\t: ARMv6-compatible processor rev 1 (v6l)\n\nHardware\t: Logitech Fab4 Board\nRevision\t: 0005\n"); d == nil || d.ID != "fab4" {
		t.Error("the Touch is not recognised")
	}
	if deviceFor("Hardware\t: BCM2835\n") != nil || deviceFor("model name : baby\n") != nil {
		t.Error("something else is taken for a Squeezebox")
	}
	for _, d := range devices {
		if !strings.HasPrefix(ourVersion(d), d.Program+" ") {
			t.Errorf("%s: version %q", d.ID, ourVersion(d))
		}
		b, err := trialFiles(d)
		if err != nil {
			t.Fatal(err)
		}
		want := map[string]bool{"sb/go": true, "sb/" + d.Program: true, "sb/" + d.Supervisor: true}
		r := tar.NewReader(bytes.NewReader(b))
		for {
			h, err := r.Next()
			if err == io.EOF {
				break
			}
			if err != nil {
				t.Fatal(err)
			}
			if want[h.Name] && h.Mode != 0755 {
				t.Errorf("%s is not executable", h.Name)
			}
			delete(want, h.Name)
			io.Copy(io.Discard, r)
		}
		if len(want) > 0 || len(b)%512 != 0 || !bytes.Equal(b[len(b)-1024:], make([]byte, 1024)) {
			t.Errorf("%s: the trial's archive lacks something: %v", d.ID, want)
		}
		for _, f := range d.Add {
			if _, err := collect(d, f); err != nil {
				t.Error(err)
			}
		}
		if len(d.BaseSHA256) != 64 || d.MaxRoot == 0 {
			t.Errorf("%s: the table is not complete", d.ID)
		}
	}
}

func TestPack(t *testing.T) {
	im := &Image{Kernel: bytes.Repeat([]byte("kernel"), 999), Root: []byte("root"), Boards: "baby:0001\n", Version: []byte("1\n")}
	b, err := im.pack()
	if err != nil {
		t.Fatal(err)
	}
	z, err := zip.NewReader(bytes.NewReader(b), int64(len(b)))
	if err != nil {
		t.Fatal(err)
	}
	var names []string
	for _, f := range z.File {
		names = append(names, f.Name)
		if f.Flags&8 != 0 {
			t.Error("the sizes are behind the data, which the device cannot read")
		}
		if _, err := unzip(b, f.Name); err != nil {
			t.Error(err)
		}
	}
	if strings.Join(names, " ") != "jive.version board.version upgrade.md5 zImage root.cramfs" {
		t.Error(names)
	}
}

func TestPageIsPrivate(t *testing.T) {
	a := &App{seen: time.Now(), noAuto: map[string]bool{}}
	h := a.handler("127.0.0.1:1", "key")
	ask := func(method, host, path string) int {
		r := httptest.NewRequest(method, "http://"+host+path, strings.NewReader("{}"))
		w := httptest.NewRecorder()
		h.ServeHTTP(w, r)
		return w.Code
	}
	for _, c := range []struct {
		method, host, path string
		code               int
	}{{"GET", "127.0.0.1:1", "/key/", 200}, {"GET", "127.0.0.1:1", "/key/state", 200}, {"GET", "127.0.0.1:1", "/", 404}, {"GET", "127.0.0.1:1", "/wrong/state", 404},
		{"GET", "evil.example", "/key/state", 404}, {"GET", "127.0.0.1:1", "/key/install", 404}, {"POST", "127.0.0.1:1", "/key/clear", 200}} {
		if got := ask(c.method, c.host, c.path); got != c.code {
			t.Errorf("%s %s%s: %d", c.method, c.host, c.path, got)
		}
	}
}

func TestStarted(t *testing.T) {
	for out, want := range map[string]bool{"RUNNING\nlog line": true, "Stopping\r\nRUNNING\r\n": true, "NOT RUNNING\nsbradio: RUNNING into trouble": false, "": false} {
		if started(out) != want {
			t.Errorf("started(%q) is not %v", out, want)
		}
	}
}
