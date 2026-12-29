package main

import (
	"archive/tar"
	"archive/zip"
	"bytes"
	"crypto/md5"
	"fmt"
	"io"
	"math/rand"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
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

// Runs the script that the device runs, in a directory that stands for its system.
func TestPlace(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("needs a shell")
	}
	const start = "etc/init.d/squeezeplay"
	root, tmp := t.TempDir(), t.TempDir()
	write := func(p, s string) {
		os.MkdirAll(filepath.Dir(p), 0755)
		if err := os.WriteFile(p, []byte(s), 0755); err != nil {
			t.Fatal(err)
		}
	}
	read := func(p string) string { b, _ := os.ReadFile(filepath.Join(root, p)); return string(b) }
	d := devices[0]
	b, err := placeFiles(d)
	if err != nil {
		t.Fatal(err)
	}
	untar := exec.Command("tar", "xf", "-", "-C", tmp)
	untar.Stdin = bytes.NewReader(b)
	if out, err := untar.CombinedOutput(); err != nil {
		t.Fatal(string(out))
	}
	// The real program does not run here: one that does takes its place
	prog, sums := filepath.Join(tmp, "place/files/usr/bin/sbradio"), filepath.Join(tmp, "place/sums")
	old, _ := os.ReadFile(prog)
	write(prog, "#!/bin/sh\n")
	s, _ := os.ReadFile(sums)
	good := strings.Replace(string(s), fmt.Sprintf("%x", md5.Sum(old)), fmt.Sprintf("%x", md5.Sum([]byte("#!/bin/sh\n"))), 1)
	run := func(what string) error {
		c := exec.Command("sh", filepath.Join(tmp, "place/place.sh"), what, "sbradio")
		c.Env = append(os.Environ(), "ROOT="+root)
		out, err := c.CombinedOutput()
		t.Logf("%s: %v %s", what, err, out)
		return err
	}
	const original = "(cd /usr/bin; /usr/bin/jive) &\n"
	for _, p := range []string{"usr/bin", "usr/sbin"} {
		os.MkdirAll(filepath.Join(root, p), 0755)
	}
	write(filepath.Join(root, start), original)
	write(filepath.Join(root, "etc/squeezeos.version"), "9.0.1 r17084\n")
	write(filepath.Join(root, "tmp/sb/data/settings"), "vol\t20\n")

	if run("install") == nil || read(start) != original || read("usr/bin/sbradio") != "" {
		t.Error("a damaged copy was installed")
	}
	write(sums, good)
	for i := 0; i < 2; i++ { // new, then as an update
		if err := run("install"); err != nil {
			t.Fatal(err)
		}
	}
	if !strings.Contains(read(start), "sbradio-run") || read("usr/sbin/squeezeplay-original") != original || !strings.HasPrefix(read("usr/share/sbradio/version"), "sbradio ") ||
		read("etc/sbradio/settings") != "vol\t20\n" || read("etc/squeezeos.version") != "9.0.1 r17084\n" {
		t.Error("not installed as it should be")
	}
	if err := run("remove"); err != nil {
		t.Fatal(err)
	}
	if read(start) != original || read("usr/bin/sbradio") != "" || read("etc/sbradio/settings") == "" {
		t.Error("not removed as it should be")
	}
	os.Remove(filepath.Join(root, "usr/sbin/squeezeplay-original"))
	write(filepath.Join(root, start), "something else\n")
	if run("install") == nil || read(start) != "something else\n" {
		t.Error("an unknown system was changed")
	}
}

func TestSift(t *testing.T) {
	const db = "SSH-2.0-dropbear_2025.88\r\n"
	got := map[string]Found{}
	for _, f := range sift(map[string]string{"10.0.0.1": "aabbccddeeff", "10.0.0.2": "000420010203", "10.0.0.3": "000420010204"},
		map[string]string{"10.0.0.1": db, "10.0.0.2": db, "10.0.0.4": db, "10.0.0.5": "SSH-2.0-OpenSSH_10.0\r\n"}) {
		got[f.Addr] = f
	}
	if len(got) != 3 || !got["10.0.0.2"].Open || got["10.0.0.2"].Unsure || got["10.0.0.3"].Open || !got["10.0.0.4"].Unsure {
		t.Error(got)
	}
}
