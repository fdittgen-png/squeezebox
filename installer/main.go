// Squeezebox Setup: finds a Squeezebox in the home network, tries the new software on it without installing anything,
// installs it, and brings the original software back. The window is a page that this program serves to this computer only.
package main

import (
	"context"
	"crypto/rand"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

//go:embed web/index.html
var page string

type Job struct {
	Name    string `json:"name"`
	Step    string `json:"step"`
	Done    int64  `json:"done"`
	Total   int64  `json:"total"`
	Running bool   `json:"running"`
	Error   string `json:"error"`
	Result  string `json:"result"`
	Hint    string `json:"hint"` // text to show with the result, such as a path
}

type RadioView struct {
	ID      string `json:"id"`
	Addr    string `json:"addr"`
	Name    string `json:"name"`
	Version string `json:"version"`
	Ours    string `json:"ours"`
	Offer   string `json:"offer"`
	Trial   bool   `json:"trial"`
}

type App struct {
	mu       sync.Mutex
	found    []Found
	scans    int
	radio    *Radio
	view     *RadioView
	password string
	addr     string // chosen, but not connected: the password is missing or wrong
	ask      bool
	job      Job
	seen     time.Time
	noAuto   map[string]bool // left by the user, or failed
}

func (a *App) state() any {
	a.mu.Lock()
	defer a.mu.Unlock()
	a.seen = time.Now()
	return map[string]any{"found": a.found, "scans": a.scans, "radio": a.view, "addr": a.addr, "ask": a.ask, "job": a.job}
}

func (a *App) set(f func()) { a.mu.Lock(); f(); a.mu.Unlock() }

func (a *App) use(r *Radio) {
	a.set(func() {
		if a.radio != nil && a.radio != r {
			a.radio.Close()
		}
		a.radio, a.view = r, nil
		if r != nil {
			a.view = &RadioView{r.Dev.ID, r.Addr, r.Dev.Name, r.Version, r.Ours, ourVersion(r.Dev), r.Trial}
			a.addr, a.ask = "", false
		}
	})
}

func (a *App) connect(addr, password string) error {
	typed := password != ""
	if password == "" {
		password = "1234" // the original software sets this and shows it on its screen
	}
	r, err := connect(addr, password)
	if err == errPassword {
		a.set(func() { a.addr, a.ask = addr, true })
		if typed {
			return errors.New("The Squeezebox did not accept this password.")
		}
		return nil
	}
	if err != nil {
		return friendly(err)
	}
	a.set(func() { a.password = password })
	a.use(r)
	return nil
}

func friendly(err error) error {
	var n net.Error
	if errors.As(err, &n) || strings.Contains(err.Error(), "refused") {
		return errors.New("The Squeezebox does not answer. Is it switched on, and is Enable SSH ticked under Settings, Advanced, Remote Login?")
	}
	return err
}

// start runs one job at a time.
func (a *App) start(name string, f func(step func(string, int64, int64)) (result, hint string, err error)) error {
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.job.Running {
		return errors.New("Please wait until the current step is finished")
	}
	a.job = Job{Name: name, Running: true}
	go func() {
		result, hint, err := f(func(s string, d, t int64) { a.set(func() { a.job.Step, a.job.Done, a.job.Total = s, d, t }) })
		a.set(func() {
			a.job.Running, a.job.Result, a.job.Hint = false, result, hint
			if err != nil {
				a.job.Error = err.Error()
			}
		})
	}()
	return nil
}

// need gives a working connection, a new one if the device was restarted in the meantime.
func (a *App) need() (*Radio, error) {
	a.mu.Lock()
	r, pw := a.radio, a.password
	a.mu.Unlock()
	if r == nil {
		return nil, errors.New("No Squeezebox is connected")
	}
	n, err := connect(r.Addr, pw)
	if err != nil {
		return nil, friendly(err)
	}
	a.use(n)
	return n, nil
}

func (a *App) try(options string) error {
	return a.start("try", func(step func(string, int64, int64)) (string, string, error) {
		step("Connecting", 0, 0)
		r, err := a.need()
		if err != nil {
			return "", "", err
		}
		step("Copying to the memory", 0, 0)
		err = r.tryOut(options, func(d, t int64) {
			if d < t {
				step("Copying to the memory", d, t)
			} else {
				step("Starting", 0, 0)
			}
		})
		if err != nil {
			return "", "", err
		}
		a.use(r)
		return "trial", "", nil
	})
}

func (a *App) end() error {
	return a.start("end", func(step func(string, int64, int64)) (string, string, error) { return a.again("ended", step) })
}

// again restarts the device and waits for it.
func (a *App) again(result string, step func(string, int64, int64)) (string, string, error) {
	r, err := a.need()
	if err != nil {
		return "", "", err
	}
	if err = r.restart(); err != nil {
		return "", "", err
	}
	step("Restarting, this takes about a minute", 0, 0)
	a.mu.Lock()
	pw := a.password
	a.mu.Unlock()
	n, err := back(context.Background(), r.Addr, pw, 15*time.Second)
	if err != nil {
		return "", "", err
	}
	a.use(n)
	return result, "", nil
}

func (a *App) install() error {
	return a.start("install", func(step func(string, int64, int64)) (string, string, error) {
		r, err := a.need()
		if err != nil {
			return "", "", err
		}
		if r.Dev.Files {
			if err = r.place("install", step); err != nil {
				return "", "", err
			}
			return a.installed(step)
		}
		step("Downloading the original parts", 0, 0)
		base, err := fetchBase(r.Dev, func(d, t int64) { step("Downloading the original parts", d, t) })
		if err != nil {
			return "", "", err
		}
		step("Putting the software together", 0, 0)
		im, err := ourImage(r.Dev, base)
		if err != nil {
			return "", "", err
		}
		if err = r.flash(im, step); err != nil {
			return "", "", err
		}
		return a.installed(step)
	})
}

// installed restarts the device and makes sure that it now has our software.
func (a *App) installed(step func(string, int64, int64)) (string, string, error) {
	if _, _, err := a.again("", step); err != nil {
		return "", "", err
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	if a.view == nil || a.view.Ours == "" {
		return "", "", errors.New("The Squeezebox has started with its previous software instead of the new one")
	}
	return "installed", "", nil
}

func (a *App) original() error {
	return a.start("back", func(step func(string, int64, int64)) (string, string, error) {
		r, err := a.need()
		if err != nil {
			return "", "", err
		}
		if r.Dev.Files {
			if err = r.place("remove", step); err != nil {
				return "", "", err
			}
			return a.again("original", step)
		}
		step("Looking for the previous software", 0, 0)
		done, err := r.swapBack()
		if err != nil {
			return "", "", err
		}
		if !done {
			step("Downloading the original software", 0, 0)
			base, err := fetchBase(r.Dev, func(d, t int64) { step("Downloading the original software", d, t) })
			if err != nil {
				return "", "", err
			}
			im, err := originalImage(r.Dev, base)
			if err != nil {
				return "", "", err
			}
			if err = r.flash(im, step); err != nil {
				return "", "", err
			}
		}
		return a.again("original", step)
	})
}

func (a *App) report() error {
	return a.start("report", func(step func(string, int64, int64)) (string, string, error) {
		step("Reading the Squeezebox's messages", 0, 0)
		r, err := a.need()
		if err != nil {
			return "", "", err
		}
		home, _ := os.UserHomeDir()
		dir := filepath.Join(home, "Downloads")
		if _, err := os.Stat(dir); err != nil {
			dir = home
		}
		file := filepath.Join(dir, "squeezebox-report-"+time.Now().Format("2006-01-02-1504")+".txt")
		if err := os.WriteFile(file, []byte(r.report()), 0600); err != nil {
			return "", "", err
		}
		return "report", file, nil
	})
}

// look keeps searching while nothing is connected, and connects by itself when there is exactly one.
func (a *App) look() {
	for ; ; time.Sleep(4 * time.Second) {
		a.mu.Lock()
		idle := a.radio == nil && !a.ask && !a.job.Running
		a.mu.Unlock()
		if !idle {
			continue
		}
		near, far := home()
		f := find(context.Background(), near)
		if len(f) == 0 && len(far) > 0 {
			a.set(func() { a.scans++ })
			f = find(context.Background(), far)
		}
		a.mu.Lock()
		a.found, a.scans = f, a.scans+1
		auto := len(f) == 1 && f[0].Open && !f[0].Unsure && !a.noAuto[f[0].Addr] && a.radio == nil && !a.ask && !a.job.Running
		a.mu.Unlock()
		if auto {
			a.set(func() { a.noAuto[f[0].Addr] = true })
			a.connect(f[0].Addr, "")
		}
	}
}

func main() {
	image := flag.String("image", "", "write the firmware image for this `device` (such as baby) to the current directory and end, for use with a music server")
	quiet := flag.Bool("no-window", false, "only print the page's address")
	flag.Parse()
	if *image != "" {
		if err := writeImage(*image); err != nil {
			fmt.Fprintln(os.Stderr, err)
			os.Exit(1)
		}
		return
	}

	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	secret := make([]byte, 16)
	rand.Read(secret)
	key := hex.EncodeToString(secret)
	a := &App{seen: time.Now(), noAuto: map[string]bool{}}
	go a.look()
	go func() { // end when the window is closed, but never in the middle of something
		for range time.Tick(5 * time.Second) {
			a.mu.Lock()
			gone := !a.job.Running && time.Since(a.seen) > 90*time.Second
			a.mu.Unlock()
			if gone {
				os.Exit(0)
			}
		}
	}()
	url := "http://" + l.Addr().String() + "/" + key + "/"
	if *quiet {
		fmt.Println(url)
	} else {
		show(url)
	}
	http.Serve(l, a.handler(l.Addr().String(), key))
}

// handler answers only who knows the secret address, so that other pages in the browser cannot use this program.
func (a *App) handler(host, key string) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, q *http.Request) {
		p, ok := strings.CutPrefix(q.URL.Path, "/"+key+"/")
		if !ok || q.Host != host {
			http.NotFound(w, q)
			return
		}
		w.Header().Set("Cache-Control", "no-store")
		w.Header().Set("Referrer-Policy", "no-referrer")
		w.Header().Set("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
		if p == "" {
			w.Header().Set("Content-Type", "text/html; charset=utf-8")
			fmt.Fprint(w, page)
			return
		}
		if p == "state" {
			w.Header().Set("Content-Type", "application/json")
			json.NewEncoder(w).Encode(a.state())
			return
		}
		if q.Method != "POST" {
			http.NotFound(w, q)
			return
		}
		var in struct{ Addr, Password, Options string }
		json.NewDecoder(http.MaxBytesReader(w, q.Body, 4096)).Decode(&in)
		var err error
		switch p {
		case "connect":
			err = a.connect(strings.TrimSpace(in.Addr), in.Password)
		case "leave":
			a.use(nil)
			a.set(func() { a.addr, a.ask, a.job = "", false, Job{} })
		case "clear":
			a.set(func() {
				if !a.job.Running {
					a.job = Job{}
				}
			})
		case "try":
			err = a.try("")
		case "try16":
			err = a.try("--bits 16")
		case "end":
			err = a.end()
		case "install":
			err = a.install()
		case "original":
			err = a.original()
		case "report":
			err = a.report()
		default:
			http.NotFound(w, q)
			return
		}
		if err != nil {
			http.Error(w, err.Error(), http.StatusConflict)
		}
	})
}

func writeImage(id string) error {
	for _, d := range devices {
		if d.ID == id {
			base, err := fetchBase(d, nil)
			if err != nil {
				return err
			}
			im, err := ourImage(d, base)
			if err != nil {
				return err
			}
			b, err := im.pack()
			if err != nil {
				return err
			}
			if err = os.WriteFile("custom."+id+".bin", b, 0644); err != nil {
				return err
			}
			fmt.Printf("custom.%s.bin: %d KB, root file system %d KB\n", id, len(b)/1024, len(im.Root)/1024)
			return os.WriteFile("custom."+id+".version", im.Version, 0644)
		}
	}
	return errors.New("unknown device " + id)
}
