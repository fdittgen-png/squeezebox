package main

import (
	"context"
	"net"
	"os/exec"
	"regexp"
	"runtime"
	"sort"
	"strings"
	"sync"
	"time"
)

type Found struct {
	Addr string `json:"addr"`
	Open bool   `json:"open"` // remote login is on
}

// Network cards of Slim Devices and Logitech's Squeezeboxes. Only these are ever sent the well-known password.
const maker = "000420"

var pair = regexp.MustCompile(`(\d+\.\d+\.\d+\.\d+)\W.*?\b([0-9a-fA-F]{1,2}(?:[:-][0-9a-fA-F]{1,2}){5})\b`)

// neighbours reads the table of network addresses that the operating system keeps.
func neighbours(table string) map[string]string {
	m := map[string]string{}
	for _, l := range strings.Split(table, "\n") {
		if p := pair.FindStringSubmatch(l); p != nil {
			mac := ""
			for _, x := range regexp.MustCompile("[:-]").Split(p[2], -1) {
				mac += strings.Repeat("0", 2-len(x)) + strings.ToLower(x)
			}
			m[p[1]] = mac
		}
	}
	return m
}

func arpTable() string {
	c := exec.Command("arp", "-a")
	if runtime.GOOS == "linux" {
		c = exec.Command("cat", "/proc/net/arp")
	}
	hide(c)
	b, _ := c.Output()
	return string(b)
}

// home lists the addresses of the networks this computer is in: first the 254 around its own, where a home network
// has everything, then the rest of larger networks, at most 1024 for each.
func home() (near, far []string) {
	nets, _ := net.InterfaceAddrs()
	for _, a := range nets {
		n, ok := a.(*net.IPNet)
		ip := net.IP(nil)
		if ok {
			ip = n.IP.To4()
		}
		if ip == nil || !ip.IsPrivate() {
			continue
		}
		ones, _ := n.Mask.Size()
		ones = max(ones, 22)
		first := ip.Mask(net.CIDRMask(ones, 32))
		for i := 1; i < 1<<(32-ones)-1; i++ {
			x := net.IPv4(first[0], first[1], first[2]|byte(i>>8), first[3]|byte(i)).To4()
			if x.Equal(ip) {
				continue
			}
			if x[2] == ip[2] {
				near = append(near, x.String())
			} else {
				far = append(far, x.String())
			}
		}
	}
	return near, far
}

// find looks for Squeezeboxes: every address is asked for an SSH connection, which also makes the operating system
// learn the hardware address behind it. That shows Squeezeboxes even while their remote login is still off.
func find(ctx context.Context, list []string) []Found {
	open := map[string]bool{}
	var mu sync.Mutex
	var wg sync.WaitGroup
	slots := make(chan bool, 256)
	for _, ip := range list {
		if ctx.Err() != nil {
			break
		}
		wg.Add(1)
		slots <- true
		go func() {
			defer func() { <-slots; wg.Done() }()
			d := net.Dialer{Timeout: time.Second}
			if c, err := d.DialContext(ctx, "tcp", ip+":22"); err == nil {
				c.Close()
				mu.Lock()
				open[ip] = true
				mu.Unlock()
			}
		}()
	}
	wg.Wait()
	var out []Found
	for ip, mac := range neighbours(arpTable()) {
		if strings.HasPrefix(mac, maker) {
			out = append(out, Found{ip, open[ip]})
		}
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Addr < out[j].Addr })
	return out
}
