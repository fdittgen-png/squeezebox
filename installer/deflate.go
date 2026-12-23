package main

import (
	"compress/flate"
	"hash/crc32"
	"io"
)

func newDeflate(w io.Writer) (*flate.Writer, error) { return flate.NewWriter(w, flate.BestCompression) }
func crcOf(b []byte) uint32                         { return crc32.ChecksumIEEE(b) }
