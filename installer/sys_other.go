//go:build !windows

package main

import (
	"fmt"
	"os/exec"
	"runtime"
)

func hide(*exec.Cmd) {}

func show(url string) {
	fmt.Println(url)
	if runtime.GOOS == "darwin" {
		exec.Command("open", url).Start()
	} else {
		exec.Command("xdg-open", url).Start()
	}
}
