package main

import (
	"bytes"
	"compress/zlib"
	"encoding/binary"
	"errors"
	"fmt"
	"hash/crc32"
	"io"
	"path"
	"runtime"
	"sort"
	"strings"
	"sync"
)

// A small reader and writer for cramfs, the compressed read-only file system of these devices.

type Node struct {
	Mode     uint16
	UID      uint16
	GID      uint8
	Rdev     uint32 // device nodes keep their number where others have a size
	Data     []byte // file content or link target
	Children map[string]*Node
}

const (
	cramMagic = 0x28cd3d45
	cramSig   = "Compressed ROMFS"
	blockSize = 4096
	modeType  = 0xf000
	modeDir   = 0x4000
	modeReg   = 0x8000
	modeLink  = 0xa000
)

func (n *Node) kind() uint16 { return n.Mode & modeType }

func (n *Node) find(p string) *Node {
	for _, s := range strings.Split(path.Clean(p), "/") {
		if n == nil || s == "" || s == "." {
			continue
		}
		n = n.Children[s]
	}
	return n
}

// put creates or replaces a file, with directories as needed. Everything belongs to root.
func (n *Node) put(p string, f *Node) error {
	dir, name := path.Split(p)
	for _, s := range strings.Split(strings.Trim(dir, "/"), "/") {
		if s == "" {
			continue
		}
		c := n.Children[s]
		if c == nil {
			c = &Node{Mode: modeDir | 0755, Children: map[string]*Node{}}
			n.Children[s] = c
		}
		if c.kind() != modeDir {
			return fmt.Errorf("%s is not a directory", s)
		}
		n = c
	}
	n.Children[name] = f
	return nil
}

func readCramfs(b []byte) (root *Node, err error) {
	defer func() {
		if r := recover(); r != nil {
			root, err = nil, fmt.Errorf("damaged file system: %v", r)
		}
	}()
	le := binary.LittleEndian
	if len(b) < 76 || le.Uint32(b) != cramMagic || string(b[16:32]) != cramSig {
		return nil, errors.New("not a cramfs file system")
	}
	size := le.Uint32(b[4:])
	if int(size) > len(b) || le.Uint32(b[8:])&1 == 0 {
		return nil, errors.New("unknown kind of cramfs")
	}
	c := append([]byte(nil), b[:size]...)
	want := le.Uint32(c[32:])
	le.PutUint32(c[32:], 0)
	if crc32.ChecksumIEEE(c) != want {
		return nil, errors.New("the file system's checksum is wrong")
	}
	count := 0
	var read func(at, depth int) (*Node, int, string)
	read = func(at, depth int) (*Node, int, string) {
		if count++; count > 100000 || depth > 40 {
			panic("too many files")
		}
		w0, w1, w2 := le.Uint32(b[at:]), le.Uint32(b[at+4:]), le.Uint32(b[at+8:])
		n := &Node{Mode: uint16(w0), UID: uint16(w0 >> 16), GID: uint8(w1 >> 24)}
		sz, nl, off := int(w1&0xffffff), int(w2&63)*4, int(w2>>6)*4
		name := strings.TrimRight(string(b[at+12:at+12+nl]), "\x00")
		switch n.kind() {
		case modeDir:
			n.Children = map[string]*Node{}
			for p := off; p < off+sz && sz > 0; {
				c, l, s := read(p, depth+1)
				n.Children[s] = c
				p += l
			}
		case modeReg, modeLink:
			n.Data = unpack(b, off, sz)
		default:
			n.Rdev = uint32(sz)
		}
		return n, 12 + nl, name
	}
	root, _, _ = read(64, 0)
	return root, nil
}

func unpack(b []byte, off, size int) []byte {
	out := make([]byte, 0, size)
	blocks := (size + blockSize - 1) / blockSize
	at := off + 4*blocks
	for i := 0; i < blocks; i++ {
		end := int(binary.LittleEndian.Uint32(b[off+4*i:]))
		want := min(blockSize, size-len(out))
		if end == at { // a hole
			out = append(out, make([]byte, want)...)
			continue
		}
		z, err := zlib.NewReader(bytes.NewReader(b[at:end]))
		if err != nil {
			panic(err)
		}
		d, err := io.ReadAll(io.LimitReader(z, blockSize+1))
		if err != nil || len(d) != want {
			panic("bad block")
		}
		out = append(out, d...)
		at = end
	}
	return out
}

type packed struct {
	node   *Node
	name   string
	blocks [][]byte
	kids   []*packed
	inode  int // where its entry is
}

func writeCramfs(root *Node, label string) ([]byte, error) {
	var all, files []*packed
	var walk func(n *Node, name string) (*packed, error)
	walk = func(n *Node, name string) (*packed, error) {
		if len(name) > 252 || len(n.Data) >= 1<<24 {
			return nil, fmt.Errorf("%s does not fit into cramfs", name)
		}
		p := &packed{node: n, name: name}
		all = append(all, p)
		if n.kind() == modeReg || n.kind() == modeLink {
			files = append(files, p)
		}
		names := make([]string, 0, len(n.Children))
		for s := range n.Children {
			names = append(names, s)
		}
		sort.Strings(names) // byte order, which the kernel relies on
		for _, s := range names {
			k, err := walk(n.Children[s], s)
			if err != nil {
				return nil, err
			}
			p.kids = append(p.kids, k)
		}
		return p, nil
	}
	top, err := walk(root, "")
	if err != nil {
		return nil, err
	}

	// Compress on all processors
	var wg sync.WaitGroup
	next := make(chan *packed)
	for i := 0; i < runtime.NumCPU(); i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			var buf bytes.Buffer
			z, _ := zlib.NewWriterLevel(&buf, zlib.BestCompression)
			for p := range next {
				for d := p.node.Data; len(d) > 0; {
					k := min(len(d), blockSize)
					buf.Reset()
					z.Reset(&buf)
					z.Write(d[:k])
					z.Close()
					p.blocks = append(p.blocks, append([]byte(nil), buf.Bytes()...))
					d = d[k:]
				}
			}
		}()
	}
	for _, p := range files {
		next <- p
	}
	close(next)
	wg.Wait()

	le := binary.LittleEndian
	out := make([]byte, 64)
	entry := func(p *packed) {
		p.inode = len(out)
		nm := []byte(p.name)
		for len(nm)%4 != 0 {
			nm = append(nm, 0)
		}
		e := make([]byte, 12)
		le.PutUint32(e, uint32(p.node.Mode)|uint32(p.node.UID)<<16)
		size := uint32(len(p.node.Data))
		if k := p.node.kind(); k != modeReg && k != modeLink && k != modeDir {
			size = p.node.Rdev & 0xffffff
		}
		le.PutUint32(e[4:], size|uint32(p.node.GID)<<24)
		le.PutUint32(e[8:], uint32(len(nm)/4))
		out = append(append(out, e...), nm...)
	}
	setOffset := func(p *packed, off int) error {
		if off >= 1<<28 {
			return errors.New("the file system is too large")
		}
		le.PutUint32(out[p.inode+8:], le.Uint32(out[p.inode+8:])&63|uint32(off/4)<<6)
		return nil
	}
	entry(top)
	for q := []*packed{top}; len(q) > 0; q = q[1:] {
		p := q[0]
		if p.node.kind() != modeDir || len(p.kids) == 0 {
			continue
		}
		start := len(out)
		for _, k := range p.kids {
			entry(k)
		}
		if err := setOffset(p, start); err != nil {
			return nil, err
		}
		le.PutUint32(out[p.inode+4:], le.Uint32(out[p.inode+4:])&0xff000000|uint32(len(out)-start))
		q = append(q, p.kids...)
	}
	// The same content is stored once
	seen := map[string]int{}
	blocks := 0
	for _, p := range files {
		blocks += len(p.blocks)
		if len(p.blocks) == 0 {
			continue
		}
		if at, ok := seen[string(p.node.Data)]; ok {
			if err := setOffset(p, at); err != nil {
				return nil, err
			}
			continue
		}
		start := len(out)
		seen[string(p.node.Data)] = start
		if err := setOffset(p, start); err != nil {
			return nil, err
		}
		out = append(out, make([]byte, 4*len(p.blocks))...)
		for i, b := range p.blocks {
			out = append(out, b...)
			le.PutUint32(out[start+4*i:], uint32(len(out)))
		}
		for len(out)%4 != 0 {
			out = append(out, 0)
		}
	}
	for len(out)%blockSize != 0 {
		out = append(out, 0)
	}
	le.PutUint32(out, cramMagic)
	le.PutUint32(out[4:], uint32(len(out)))
	le.PutUint32(out[8:], 3) // version 2, sorted
	copy(out[16:], cramSig)
	le.PutUint32(out[40:], uint32(blocks))
	le.PutUint32(out[44:], uint32(len(all)))
	copy(out[48:64], label)
	le.PutUint32(out[32:], crc32.ChecksumIEEE(out))
	return out, nil
}
