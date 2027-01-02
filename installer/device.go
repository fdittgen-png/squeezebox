package main

import "strings"

// Everything that differs between the devices is in this table.
type Device struct {
	ID       string // as in the names of firmware images
	Name     string // for people
	Hardware string // part of "Hardware" in /proc/cpuinfo, lower case

	// Install by adding files to the system (place.sh) instead of writing a new system. That is the way that has been
	// used on a real device. This version of the setup app only serves devices that have it.
	Files bool

	Program    string // our program, and the prefix of its helpers
	Supervisor string // the script that keeps it running

	// The community's image, which has the kernel, the drivers and the original software. It is downloaded by
	// the person who installs, because it may not be passed on with this program.
	BaseURL, BaseSHA256, BaseFile string

	Add    []File      // from payload/ID or payload/common into the root file system
	Move   [][2]string // original files that stay available under another name
	Expect [][2]string // file, text: a base image that differs from these must not be changed
	Stamp  string      // file that gets a line about our version

	MaxRoot int64 // size of the flash volume

	// Prints a number when the device tells how it is powered; (n & 3) == 3 is battery.
	Power string
	// The trial: files that go to the memory disk. From: payload, To: below /tmp/sb
	Trial []File
}

type File struct {
	From, To string
	Exec     bool
}

// The files of the installed program, and those of the trial. Both devices are built alike.
func install(program string) []File {
	return []File{
		{"init-squeezeplay", "etc/init.d/squeezeplay", true},
		{"run", "usr/sbin/" + program + "-run", true},
		{program, "usr/bin/" + program, true},
		{"shairport-sync", "usr/bin/shairport-sync", true},
		{"fonts/", "usr/share/" + program + "/fonts/", false},
		{"ca-bundle.crt", "usr/share/" + program + "/ca-bundle.crt", false},
	}
}

func trial(program string) []File {
	return []File{
		{program, program, true},
		{"run", program + "-run", true},
		{"shairport-sync", "shairport-sync", true},
		{"trial-start.sh", "go", true},
		{"fonts/", "share/fonts/", false},
		{"ca-bundle.crt", "share/ca-bundle.crt", false},
	}
}

// What the original start scripts must contain, so that a different base image is not changed blindly
var expect = [][2]string{
	{"etc/init.d/squeezeplay", "/usr/bin/jive) &"},
	{"etc/init.d/rcS", "/etc/init.d/squeezeplay start"},
	{"etc/watchdog.conf", "squeezeplay.pid"},
}

var devices = []*Device{
	{
		ID: "baby", Name: "Squeezebox Radio", Hardware: "baby", Files: true,
		Program: "sbradio", Supervisor: "sbradio-run",
		BaseURL:    "https://downloads.sourceforge.net/project/lmsclients/squeezeos/baby_9.0.2_r17164.zip",
		BaseSHA256: "465c81c258d8fb9058d8f6581887c7ab3eb666a506a1957bbe49bcc6837555dd",
		BaseFile:   "baby_9.0.2_r17164.bin",
		Add:        install("sbradio"),
		Move:       [][2]string{{"etc/init.d/squeezeplay", "usr/sbin/squeezeplay-original"}},
		Expect:     expect,
		Trial:      trial("sbradio"),
		Stamp:      "etc/squeezeos.version",
		MaxRoot:    30 << 20,
		Power:      "cat /sys/devices/platform/i2c-adapter:i2c-1/1-0010/charger_state 2>/dev/null || cat /sys/bus/i2c/devices/1-0010/charger_state",
	},
	{
		ID: "fab4", Name: "Squeezebox Touch", Hardware: "fab4",
		Program: "sbtouch", Supervisor: "sbtouch-run",
		BaseURL:    "https://downloads.sourceforge.net/project/lmsclients/squeezeos/fab4_9.0.2_r17164.zip",
		BaseSHA256: "8c6ee809f4b2eb17c0e3dc73f99356f0e8d19b972adb6770bdeff14987de403d",
		BaseFile:   "fab4_9.0.2_r17164.bin",
		Add:        install("sbtouch"),
		Move:       [][2]string{{"etc/init.d/squeezeplay", "usr/sbin/squeezeplay-original"}},
		Expect:     expect,
		Trial:      trial("sbtouch"),
		Stamp:      "etc/squeezeos.version",
		MaxRoot:    38 << 20, // no battery: it always runs from its power supply
	},
}

func deviceFor(cpuinfo string) *Device {
	for _, l := range strings.Split(cpuinfo, "\n") {
		if k, v, ok := strings.Cut(l, ":"); ok && strings.TrimSpace(k) == "Hardware" {
			for _, d := range devices {
				if strings.Contains(strings.ToLower(v), d.Hardware) {
					return d
				}
			}
		}
	}
	return nil
}
