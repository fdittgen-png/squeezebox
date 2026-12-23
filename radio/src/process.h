// Running programs without a shell in between.
#pragma once
#include <string>
#include <vector>

// Runs to completion; returns the exit code, or -1 on failure or after the timeout.
int run_program(const std::vector<std::string>& argv, int timeout_ms, std::string* output = nullptr);

class Child {
 public:
  ~Child() { stop(); }
  // Standard output is a pipe that read() returns data from.
  bool start(const std::vector<std::string>& argv);
  int fd() const { return fd_; }
  bool running();
  void stop();
 private:
  int pid_ = -1, fd_ = -1;
};
