package main

import (
	"archive/zip"
	"bytes"
	"crypto/md5"
	"crypto/sha256"
	"embed"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// payload/ID holds the programs for each device, payload/common what all of them need. build.sh fills them.
//
//go:embed all:payload
var payload embed.FS

// Image is what gets written to the flash memory.
type Image struct {
	Kernel, Root []byte
	Boards       string // board.version: "baby:0001" and so on, one per line
	Version      []byte
}

// collect lists the files behind one table entry, which may be a directory.
func collect(d *Device, f File) (map[string][]byte, error) {
	base := "payload/" + d.ID + "/"
	if _, err := fs.Stat(payload, base+strings.TrimSuffix(f.From, "/")); err != nil {
		base = "payload/common/"
	}
	if !strings.HasSuffix(f.From, "/") {
		b, err := payload.ReadFile(base + f.From)
		return map[string][]byte{f.To: b}, err
	}
	out := map[string][]byte{}
	dir := base + strings.TrimSuffix(f.From, "/")
	list, err := fs.ReadDir(payload, dir)
	if err == nil && len(list) == 0 {
		err = errors.New(dir + " is empty")
	}
	for _, e := range list {
		b, err := payload.ReadFile(dir + "/" + e.Name())
		if err != nil {
			return nil, err
		}
		out[f.To+e.Name()] = b
	}
	return out, err
}

func ourVersion(d *Device) string {
	b, _ := payload.ReadFile("payload/" + d.ID + "/version")
	return strings.TrimSpace(string(b))
}

func cacheDir() string {
	d, err := os.UserCacheDir()
	if err != nil {
		d = os.TempDir()
	}
	return filepath.Join(d, "SqueezeboxSetup")
}

// fetchBase gets the community's image, from the disk when an earlier run kept it.
func fetchBase(d *Device, progress func(done, total int64)) ([]byte, error) {
	file := filepath.Join(cacheDir(), filepath.Base(d.BaseURL))
	good := func(b []byte) bool {
		s := sha256.Sum256(b)
		return hex.EncodeToString(s[:]) == d.BaseSHA256
	}
	if b, err := os.ReadFile(file); err == nil && good(b) {
		return b, nil
	}
	var last error
	for try := 0; try < 3; try++ {
		b, err := download(d.BaseURL, progress)
		if err != nil {
			last = err
			time.Sleep(time.Second)
			continue
		}
		if !good(b) {
			last = errors.New("the downloaded file is not the expected one")
			continue
		}
		os.MkdirAll(cacheDir(), 0755)
		os.WriteFile(file, b, 0644) // only saves the next download
		return b, nil
	}
	return nil, fmt.Errorf("The original software could not be downloaded from SourceForge: %w", last)
}

func download(url string, progress func(done, total int64)) ([]byte, error) {
	req, err := http.NewRequest("GET", url, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("User-Agent", "squeezebox-setup") // browsers get a page instead of the file
	c := http.Client{Timeout: 10 * time.Minute}
	r, err := c.Do(req)
	if err != nil {
		return nil, err
	}
	defer r.Body.Close()
	if r.StatusCode != 200 {
		return nil, errors.New(r.Status)
	}
	var b bytes.Buffer
	_, err = io.Copy(&b, &meter{r: io.LimitReader(r.Body, 100<<20), total: r.ContentLength, f: progress})
	return b.Bytes(), err
}

type meter struct {
	r           io.Reader
	done, total int64
	f           func(done, total int64)
}

func (m *meter) Read(p []byte) (int, error) {
	n, err := m.r.Read(p)
	m.done += int64(n)
	if m.f != nil {
		m.f(m.done, m.total)
	}
	return n, err
}

func unzip(b []byte, name string) ([]byte, error) {
	z, err := zip.NewReader(bytes.NewReader(b), int64(len(b)))
	if err != nil {
		return nil, err
	}
	f, err := z.Open(name)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	return io.ReadAll(io.LimitReader(f, 200<<20))
}

// originalImage opens the community's image and checks it against its own checksums.
func originalImage(d *Device, base []byte) (*Image, error) {
	bin, err := unzip(base, d.BaseFile)
	if err != nil {
		return nil, err
	}
	var im Image
	var sums, boards []byte
	for name, to := range map[string]*[]byte{"zImage": &im.Kernel, "root.cramfs": &im.Root, "upgrade.md5": &sums, "board.version": &boards, "jive.version": &im.Version} {
		if *to, err = unzip(bin, name); err != nil {
			return nil, fmt.Errorf("%s: %w", name, err)
		}
	}
	im.Boards = string(boards)
	for name, b := range map[string][]byte{"zImage": im.Kernel, "root.cramfs": im.Root} {
		if !strings.Contains(string(sums), fmt.Sprintf("%x", md5.Sum(b))) {
			return nil, errors.New(name + " has a wrong checksum")
		}
	}
	return &im, nil
}

// ourImage puts our programs into the original image. The kernel stays as it is.
func ourImage(d *Device, base []byte) (*Image, error) {
	im, err := originalImage(d, base)
	if err != nil {
		return nil, err
	}
	root, err := readCramfs(im.Root)
	if err != nil {
		return nil, err
	}
	for _, e := range d.Expect {
		if n := root.find(e[0]); n == nil || !bytes.Contains(n.Data, []byte(e[1])) {
			return nil, fmt.Errorf("%s in the original software is not as expected", e[0])
		}
	}
	for _, m := range d.Move {
		n := root.find(m[0])
		if n == nil {
			return nil, errors.New(m[0] + " is missing")
		}
		if err := root.put(m[1], n); err != nil {
			return nil, err
		}
	}
	for _, f := range d.Add {
		files, err := collect(d, f)
		if err != nil {
			return nil, err
		}
		mode := uint16(modeReg | 0644)
		if f.Exec {
			mode = modeReg | 0755
		}
		for to, b := range files {
			if err := root.put(to, &Node{Mode: mode, Data: b}); err != nil {
				return nil, err
			}
		}
	}
	// The first line stays, because servers and the original software compare it. Any difference in the rest makes
	// the device treat the first start as an upgrade, which clears old copies of system files.
	st := root.find(d.Stamp)
	if st == nil {
		return nil, errors.New(d.Stamp + " is missing")
	}
	st.Data = append(append([]byte(nil), st.Data...), ourVersion(d)+"\n"...)
	im.Version = st.Data
	if im.Root, err = writeCramfs(root, "Compressed"); err != nil {
		return nil, err
	}
	if int64(len(im.Root)) > d.MaxRoot {
		return nil, errors.New("the new software is too large for the flash memory")
	}
	// Read back what was written: the device must get exactly this tree.
	back, err := readCramfs(im.Root)
	if err != nil {
		return nil, err
	}
	if err := same(root, back, ""); err != nil {
		return nil, err
	}
	return im, nil
}

func same(a, b *Node, p string) error {
	if a.Mode != b.Mode || a.UID != b.UID || a.GID != b.GID || a.Rdev != b.Rdev || !bytes.Equal(a.Data, b.Data) || len(a.Children) != len(b.Children) {
		return errors.New("the new file system is wrong at /" + p)
	}
	for k, c := range a.Children {
		d := b.Children[k]
		if d == nil {
			return errors.New("the new file system lacks " + p + "/" + k)
		}
		if err := same(c, d, p+"/"+k); err != nil {
			return err
		}
	}
	return nil
}

// pack makes the file that a music server offers to its players. They unpack while they download, so the order matters.
func (im *Image) pack() ([]byte, error) {
	var out bytes.Buffer
	z := zip.NewWriter(&out)
	sums := fmt.Sprintf("%x  zImage\n%x  root.cramfs\n", md5.Sum(im.Kernel), md5.Sum(im.Root))
	for _, f := range []struct {
		name string
		data []byte
	}{{"jive.version", im.Version}, {"board.version", []byte(im.Boards)}, {"upgrade.md5", []byte(sums)}, {"zImage", im.Kernel}, {"root.cramfs", im.Root}} {
		var c bytes.Buffer
		w, err := newDeflate(&c)
		if err != nil {
			return nil, err
		}
		w.Write(f.data)
		w.Close()
		// Raw entries have their sizes in front instead of behind the data, which the device needs.
		h := &zip.FileHeader{Name: f.name, Method: zip.Deflate, CRC32: crcOf(f.data), CompressedSize64: uint64(c.Len()), UncompressedSize64: uint64(len(f.data)),
			ModifiedDate: 0x576e, ReaderVersion: 20, CreatorVersion: 20}
		e, err := z.CreateRaw(h)
		if err != nil {
			return nil, err
		}
		e.Write(c.Bytes())
	}
	err := z.Close()
	return out.Bytes(), err
}
