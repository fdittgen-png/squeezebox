package main

import (
	"archive/tar"
	"bytes"
	"context"
	"crypto/md5"
	"errors"
	"fmt"
	"io"
	"net"
	"regexp"
	"strconv"
	"strings"
	"time"

	"golang.org/x/crypto/ssh"
)

// Radio is a connection to a device. It stands for both kinds.
type Radio struct {
	c       *ssh.Client
	Addr    string
	Dev     *Device
	Version string // first line of the installed software's version
	Ours    string // our version when it is installed, otherwise empty
	Trial   bool   // a trial is running
}

var errPassword = errors.New("password")

func connect(addr, password string) (*Radio, error) {
	if _, _, err := net.SplitHostPort(addr); err != nil {
		addr = net.JoinHostPort(addr, "22")
	}
	cfg := &ssh.ClientConfig{
		User: "root",
		Auth: []ssh.AuthMethod{ssh.Password(password)},
		// The device makes its key on its first start and has no way to vouch for it.
		HostKeyCallback: ssh.InsecureIgnoreHostKey(),
		Timeout:         8 * time.Second,
		// The original software of 2010 only knows what is last in these lists.
		HostKeyAlgorithms: []string{"ssh-ed25519", "ecdsa-sha2-nistp256", "rsa-sha2-256", "ssh-rsa", "ssh-dss"},
	}
	cfg.KeyExchanges = []string{"curve25519-sha256", "ecdh-sha2-nistp256", "diffie-hellman-group14-sha256", "diffie-hellman-group14-sha1", "diffie-hellman-group1-sha1"}
	cfg.Ciphers = []string{"aes128-ctr", "aes256-ctr", "aes128-cbc", "3des-cbc"}
	cfg.MACs = []string{"hmac-sha2-256", "hmac-sha1", "hmac-sha1-96"}
	c, err := ssh.Dial("tcp", addr, cfg)
	if err != nil {
		if strings.Contains(err.Error(), "unable to authenticate") {
			return nil, errPassword
		}
		return nil, err
	}
	r := &Radio{c: c, Addr: addr}
	info, err := r.run("cat /proc/cpuinfo; echo; echo ==; cat /etc/squeezeos.version; echo ==; [ -f /var/run/squeezeplay.pid ] && [ -d /tmp/sb ] && ps ax | grep '[/]tmp/sb/' | head -3; echo; echo ==; " +
		"grep -q '/usr/sbin/sb[a-z]*-run' /etc/init.d/squeezeplay && { cat /usr/share/sb*/version 2>/dev/null || echo 'sbradio, earlier version'; }; true")
	if err != nil {
		c.Close()
		return nil, err
	}
	p := strings.Split(info, "\n==\n")
	if r.Dev = deviceFor(p[0]); r.Dev == nil || len(p) < 2 {
		c.Close()
		return nil, errors.New("This is not a Squeezebox that this program knows")
	}
	if !r.Dev.Files {
		c.Close()
		return nil, errors.New("This version of the app is only for the Squeezebox Radio, because the software was never tried on a real " + r.Dev.Name)
	}
	lines := strings.Split(strings.TrimSpace(p[1]), "\n")
	r.Version = lines[0]
	for _, l := range lines[1:] {
		if strings.HasPrefix(l, r.Dev.Program+" ") {
			r.Ours = l
		}
	}
	if len(p) > 3 && r.Ours == "" && strings.HasPrefix(p[3], r.Dev.Program) {
		r.Ours = strings.TrimSpace(p[3]) // added by place.sh
	}
	r.Trial = len(p) > 2 && strings.Contains(p[2], "/tmp/sb/")
	return r, nil
}

func (r *Radio) Close() { r.c.Close() }

func (r *Radio) run(cmd string) (string, error) { return r.pipe(cmd, nil) }

// pipe runs a command with input. A command that hangs ends with the connection.
func (r *Radio) pipe(cmd string, in io.Reader) (string, error) {
	s, err := r.c.NewSession()
	if err != nil {
		return "", fmt.Errorf("the connection to the Squeezebox was lost (%w)", err)
	}
	defer s.Close()
	var out, bad bytes.Buffer
	s.Stdin, s.Stdout, s.Stderr = in, &out, &bad
	done := make(chan error, 1)
	go func() { done <- s.Run(cmd) }()
	select {
	case err = <-done:
	case <-time.After(6 * time.Minute):
		r.c.Close()
		err = errors.New("no answer")
	}
	if err != nil {
		why := strings.TrimSpace(bad.String())
		if why == "" {
			why = strings.TrimSpace(out.String())
		}
		return out.String(), fmt.Errorf("%s: %w: %s", short(cmd), err, short(why))
	}
	return out.String(), nil
}

func short(s string) string {
	if len(s) > 200 {
		s = s[:200] + "..."
	}
	return s
}

// ---- trial ----

func trialFiles(d *Device) ([]byte, error) { return archive(d, "sb/", d.Trial, nil) }

// archive packs files of the payload, and others given by name, below one directory.
func archive(d *Device, top string, list []File, extra map[string][]byte) ([]byte, error) {
	var b bytes.Buffer
	t := tar.NewWriter(&b)
	made := map[string]bool{}
	dir := func(p string) {
		if !made[p] {
			made[p] = true
			t.WriteHeader(&tar.Header{Typeflag: tar.TypeDir, Name: p, Mode: 0755, Format: tar.FormatUSTAR})
		}
	}
	dir(top)
	for name, data := range extra {
		if err := t.WriteHeader(&tar.Header{Name: top + name, Mode: 0644, Size: int64(len(data)), Format: tar.FormatUSTAR}); err != nil {
			return nil, err
		}
		t.Write(data)
	}
	for _, f := range list {
		files, err := collect(d, f)
		if err != nil {
			return nil, err
		}
		for to, data := range files {
			for i, c := range to {
				if c == '/' {
					dir(top + to[:i+1])
				}
			}
			mode := int64(0644)
			if f.Exec {
				mode = 0755
			}
			if err := t.WriteHeader(&tar.Header{Name: top + to, Mode: mode, Size: int64(len(data)), Format: tar.FormatUSTAR}); err != nil {
				return nil, err
			}
			t.Write(data)
		}
	}
	err := t.Close() // writes the end of the archive
	return b.Bytes(), err
}

// tryOut starts our software from the memory disk. Nothing is written to the flash memory.
func (r *Radio) tryOut(options string, progress func(done, total int64)) error {
	b, err := trialFiles(r.Dev)
	if err != nil {
		return err
	}
	// A second trial first ends the one before, whose programs would otherwise stay in memory
	stop := "[ -d /tmp/sb ] && { kill $(cat /var/run/squeezeplay.pid) 2>/dev/null; /bin/sleep 1h & echo $! > /var/run/squeezeplay.pid; sleep 4; killall -9 " + r.Dev.Program + " shairport-sync 2>/dev/null; }; "
	if !r.Trial {
		stop = ""
	}
	if _, err := r.pipe(stop+"cd /tmp && rm -rf sb && tar xf -", &meter{r: bytes.NewReader(b), total: int64(len(b)), f: progress}); err != nil {
		return err
	}
	set := "true"
	if options != "" {
		set = "mkdir -p /tmp/sb/data && echo '" + options + "' > /tmp/sb/data/options"
	}
	out, err := r.run(set + " && /tmp/sb/go " + r.Dev.Program + " " + r.Dev.Hardware)
	if err != nil {
		return err
	}
	if !started(out) {
		return errors.New("The new software did not start. Unplug the Squeezebox and plug it in again, then it is back to normal. " + short(strings.TrimSpace(out)))
	}
	r.Trial = true
	return nil
}

// started reads the answer of the script that starts the trial, which says RUNNING or NOT RUNNING on a line of its own.
func started(out string) bool {
	for _, l := range strings.Split(out, "\n") {
		if strings.TrimSpace(l) == "RUNNING" {
			return true
		}
	}
	return false
}

func (r *Radio) restart() error {
	_, err := r.run("touch /tmp/restarting; (sleep 1; /sbin/reboot) > /dev/null 2>&1 < /dev/null &")
	return err
}

// ---- added files ----

func placeFiles(d *Device) ([]byte, error) {
	list := []File{{"place.sh", "place.sh", true}}
	var sums strings.Builder
	for _, f := range append([]File{{"version", "usr/share/" + d.Program + "/version", false}}, d.Add...) {
		files, err := collect(d, f)
		if err != nil {
			return nil, err
		}
		for to, data := range files {
			fmt.Fprintf(&sums, "%x  %s\n", md5.Sum(data), to)
		}
		f.To = "files/" + f.To
		list = append(list, f)
	}
	return archive(d, "place/", list, map[string][]byte{"sums": []byte(sums.String())})
}

func (r *Radio) place(what string, step func(name string, done, total int64)) error {
	b, err := placeFiles(r.Dev)
	if err != nil {
		return err
	}
	if _, err := r.pipe("cd /tmp && rm -rf place && tar xf -", &meter{r: bytes.NewReader(b), total: int64(len(b)), f: func(d, t int64) { step("Copying", d, t) }}); err != nil {
		return err
	}
	step("Writing and comparing", 0, 0)
	_, err = r.run("/tmp/place/place.sh " + what + " " + r.Dev.Program + "; e=$?; rm -rf /tmp/place; exit $e")
	if err != nil {
		s := err.Error() // the script's own words are at the end
		return errors.New(strings.TrimSpace(s[strings.LastIndex(s, ": ")+1:]))
	}
	return nil
}

// ---- flash memory ----
// These are the steps of the original software's own updater (UpgradeUBI.lua). The new software is written next to
// the one that runs, read back and compared. Only then, in one step that the flash layer does completely or not at
// all, it becomes the one that starts. The one before stays as a backup.

func (r *Radio) volumes() (map[string]bool, error) {
	out, err := r.run("/usr/sbin/ubinfo /dev/ubi0 -a")
	if err != nil {
		return nil, err
	}
	v := map[string]bool{}
	for _, m := range regexp.MustCompile(`(?m)^Name:\s+(\S+)`).FindAllStringSubmatch(out, -1) {
		v[m[1]] = true
	}
	if !v["kernel"] && !v["kernel_bak"] || !v["cramfs"] && !v["cramfs_bak"] {
		return nil, errors.New("The flash memory is not laid out as expected")
	}
	return v, nil
}

func (r *Radio) mtd(name string) (string, error) {
	out, err := r.run("cat /proc/mtd")
	if err != nil {
		return "", err
	}
	m := regexp.MustCompile(`(?m)^mtd(\d+):.*"`+regexp.QuoteMeta(name)+`"`).FindAllStringSubmatch(out, -1)
	if m == nil {
		return "", errors.New(name + " is missing in the flash memory")
	}
	// Names in this list only follow a change over after a restart. The newest is last.
	return m[len(m)-1][1], nil
}

const settle = "/sbin/udevtrigger --subsystem-match=ubi; /sbin/udevsettle; sleep 1; "

// ready checks everything that can be checked before the first change.
func (r *Radio) ready(im *Image) error {
	out, err := r.run("cat /proc/cpuinfo")
	if err != nil {
		return err
	}
	rev := regexp.MustCompile(`(?m)^Revision\s*:\s*([0-9a-fA-F]+)`).FindStringSubmatch(out)
	fits := false
	if rev != nil {
		for _, l := range strings.Fields(im.Boards) {
			id, n, _ := strings.Cut(l, ":")
			// The original updater compares both as decimal numbers
			a, e1 := strconv.Atoi(n)
			b, e2 := strconv.Atoi(rev[1])
			fits = fits || strings.EqualFold(id, r.Dev.ID) && e1 == nil && e2 == nil && a == b
		}
	}
	if !fits {
		return errors.New("This version of the hardware is not one that the software was made for")
	}
	if r.Dev.Power != "" {
		s, err := r.run(r.Dev.Power)
		if n, e := strconv.Atoi(strings.TrimSpace(s)); err == nil && e == nil && n != 1 && n&3 == 3 {
			return errors.New("The Squeezebox runs on its battery. Please connect the power supply first")
		}
	}
	_, err = r.run("[ -x /usr/sbin/ubimkvol ] && [ -x /usr/sbin/ubiupdatevol ] && [ -x /usr/sbin/ubirename ] && [ -x /usr/sbin/ubirmvol ]")
	return err
}

func (r *Radio) fromBackup() (bool, error) {
	out, err := r.run("cat /proc/cmdline")
	return strings.Contains(strings.ToLower(out), "cramfs_bak"), err
}

func (r *Radio) flash(im *Image, step func(name string, done, total int64)) error {
	if err := r.ready(im); err != nil {
		return err
	}
	backup, err := r.fromBackup()
	if err != nil {
		return err
	}
	have, err := r.volumes()
	if err != nil {
		return err
	}
	remove := []string{"kernel_upg", "cramfs_upg"}
	if backup {
		remove = append(remove, "kernel", "cramfs")
	} else {
		remove = append(remove, "kernel_bak", "cramfs_bak")
	}
	step("Making room", 0, 0)
	for _, v := range remove {
		if have[v] {
			if _, err := r.run("/usr/sbin/ubirmvol /dev/ubi0 -N " + v); err != nil {
				return err
			}
		}
	}
	for _, v := range []struct {
		name string
		data []byte
	}{{"kernel_upg", im.Kernel}, {"cramfs_upg", im.Root}} {
		n := len(v.data)
		if _, err := r.run(fmt.Sprintf("%s/usr/sbin/ubimkvol /dev/ubi0 -N %s -s %d && { %s true; }", settle, v.name, n, settle)); err != nil {
			return err
		}
		if _, err := r.pipe(fmt.Sprintf("/usr/sbin/ubiupdatevol /dev/ubi/%s/vol -s %d -", v.name, n),
			&meter{r: bytes.NewReader(v.data), total: int64(n), f: func(d, t int64) {
				if v.name == "cramfs_upg" {
					step("Writing", d, t)
				} else {
					step("Writing", 0, t)
				}
			}}); err != nil {
			return err
		}
	}
	for i, v := range []struct {
		name string
		data []byte
	}{{"kernel_upg", im.Kernel}, {"cramfs_upg", im.Root}} {
		step("Checking what was written", int64(i), 2)
		m, err := r.mtd(v.name)
		if err != nil {
			return err
		}
		n := len(v.data)
		out, err := r.run(fmt.Sprintf("{ dd bs=4096 count=%d; dd bs=1 count=%d; } < /dev/mtd/%s 2>/dev/null | md5sum", n/4096, n%4096, m))
		if err != nil {
			return err
		}
		if !strings.HasPrefix(out, fmt.Sprintf("%x", md5.Sum(v.data))) {
			return errors.New("What was written to the flash memory reads back differently. Nothing was changed over, the software that was there still starts")
		}
	}
	step("Changing over", 0, 0)
	names := "kernel kernel_bak kernel_upg kernel cramfs cramfs_bak cramfs_upg cramfs"
	if backup {
		names = "kernel_upg kernel cramfs_upg cramfs"
	}
	if _, err := r.run("sync; /usr/sbin/ubirename /dev/ubi0 " + names + " && sync"); err != nil {
		return err
	}
	now, err := r.volumes()
	if err != nil {
		return err
	}
	if now["kernel_upg"] || now["cramfs_upg"] || !now["kernel"] || !now["cramfs"] {
		return errors.New("The change over was not completed. Please do not restart the Squeezebox and try again")
	}
	return nil
}

// swapBack changes to the backup if that is original software. It reports whether it did.
func (r *Radio) swapBack() (bool, error) {
	if b, err := r.fromBackup(); err != nil || b {
		return false, err
	}
	v, err := r.volumes()
	if err != nil {
		return false, err
	}
	if !v["kernel"] || !v["cramfs"] || !v["kernel_bak"] || !v["cramfs_bak"] {
		return false, nil
	}
	m, err := r.mtd("cramfs_bak")
	if err != nil {
		return false, nil
	}
	out, err := r.run("mkdir -p /tmp/bak; mount -t cramfs -o ro /dev/mtdblock/" + m + " /tmp/bak && cat /tmp/bak/etc/squeezeos.version && [ -x /tmp/bak/usr/bin/jive ] && echo ORIGINAL; umount /tmp/bak; rmdir /tmp/bak")
	if !strings.Contains(out, "ORIGINAL") || strings.Contains(out, "\n"+r.Dev.Program+" ") {
		return false, nil // damaged, or an earlier version of ours
	}
	if _, err := r.run("sync; /usr/sbin/ubirename /dev/ubi0 kernel kernel_bak kernel_bak kernel cramfs cramfs_bak cramfs_bak cramfs && sync"); err != nil {
		return false, err
	}
	return true, nil
}

// report collects what helps to find out why something does not work.
func (r *Radio) report() string {
	var b strings.Builder
	for _, c := range []string{"cat /etc/squeezeos.version", "cat /proc/cpuinfo", "cat /proc/cmdline", "cat /proc/mtd", "/usr/sbin/ubinfo /dev/ubi0 -a", "free", "uptime", "ps ax",
		"cat /proc/asound/cards /proc/asound/pcm; cat /proc/asound/card0/pcm0p/sub0/hw_params", "amixer", "cat /proc/bus/input/devices",
		"grep . /sys/devices/platform/i2c-adapter:i2c-1/1-0010/* 2>/dev/null", "cat /sys/class/graphics/fb0/virtual_size", "dmesg | tail -80", "grep '" + r.Dev.Program + "' /var/log/messages | tail -200"} {
		out, err := r.run("(" + c + ") 2>&1")
		fmt.Fprintf(&b, "=== %s\n%s\n", c, strings.TrimSpace(out))
		if err != nil && out == "" {
			fmt.Fprintf(&b, "(%v)\n", err)
		}
	}
	return b.String()
}

// back waits until the device answers after a restart.
func back(ctx context.Context, addr, password string, old time.Duration) (*Radio, error) {
	time.Sleep(old)
	for end := time.Now().Add(5 * time.Minute); time.Now().Before(end) && ctx.Err() == nil; time.Sleep(3 * time.Second) {
		r, err := connect(addr, password)
		if err != nil {
			continue
		}
		// The mark is in the memory disk: while it is there, the device has not gone down yet
		if _, err = r.run("[ ! -f /tmp/restarting ]"); err == nil {
			return r, nil
		}
		r.Close()
	}
	return nil, errors.New("The Squeezebox has not come back yet. Look at its screen; it may only have a new address")
}
