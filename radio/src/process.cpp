#include "process.h"

#include <cerrno>
#include <csignal>
#include <fcntl.h>
#include <poll.h>
#include <spawn.h>
#include <sys/wait.h>
#include <unistd.h>

#include "util.h"

extern char** environ;

static int spawn(const std::vector<std::string>& argv, int* out) {
  int p[2];
  if (pipe(p)) return -1;
  fcntl(p[0], F_SETFD, FD_CLOEXEC);
  fcntl(p[1], F_SETFD, FD_CLOEXEC);
  std::vector<char*> a;
  for (auto& s : argv) a.push_back(const_cast<char*>(s.c_str()));
  a.push_back(nullptr);
  posix_spawn_file_actions_t fa;
  posix_spawn_file_actions_init(&fa);
  posix_spawn_file_actions_addopen(&fa, 0, "/dev/null", O_RDONLY, 0);
  posix_spawn_file_actions_adddup2(&fa, p[1], 1);
  // The caller may run with real-time priority or blocked signals; the program must not inherit either.
  posix_spawnattr_t at;
  posix_spawnattr_init(&at);
  sigset_t none;
  sigemptyset(&none);
  posix_spawnattr_setsigmask(&at, &none);
  posix_spawnattr_setflags(&at, POSIX_SPAWN_SETSIGMASK);
  pid_t pid = -1;
  int e = posix_spawnp(&pid, a[0], &fa, &at, a.data(), environ);
  posix_spawn_file_actions_destroy(&fa);
  posix_spawnattr_destroy(&at);
  close(p[1]);
  if (e) { close(p[0]); return -1; }
  *out = p[0];
  return pid;
}
int run_program(const std::vector<std::string>& argv, int timeout_ms, std::string* output) {
  int fd = -1, pid = spawn(argv, &fd), st = 0;
  if (pid < 0) { logf("cannot run %s", argv[0].c_str()); return -1; }
  int64_t end = mono_ms() + timeout_ms;
  fcntl(fd, F_SETFL, O_NONBLOCK);
  bool open = true;
  for (;;) {
    pid_t r = waitpid(pid, &st, WNOHANG);
    if (open) {
      pollfd p{fd, POLLIN, 0};
      poll(&p, 1, 50);
      char b[1024];
      ssize_t n;
      while ((n = ::read(fd, b, sizeof b)) > 0) if (output && output->size() < 65536) output->append(b, n);
      if (n == 0) open = false;
    } else if (r == 0) sleep_ms(20);
    if (r == pid || (r < 0 && errno != EINTR)) break;
    if (mono_ms() > end) { kill(pid, SIGKILL); waitpid(pid, &st, 0); st = -1; break; }
  }
  close(fd);
  return st != -1 && WIFEXITED(st) ? WEXITSTATUS(st) : -1;
}
bool Child::start(const std::vector<std::string>& argv) {
  stop();
  pid_ = spawn(argv, &fd_);
  return pid_ > 0;
}
bool Child::running() {
  if (pid_ <= 0) return false;
  int st;
  if (waitpid(pid_, &st, WNOHANG) == pid_) { pid_ = -1; return false; }
  return true;
}
void Child::stop() {
  if (pid_ > 0) {
    kill(pid_, SIGTERM);
    int st, k = 0;
    while (waitpid(pid_, &st, WNOHANG) == 0) {
      if (++k == 60) kill(pid_, SIGKILL);
      sleep_ms(20);
    }
  }
  pid_ = -1;
  if (fd_ >= 0) close(fd_);
  fd_ = -1;
}
