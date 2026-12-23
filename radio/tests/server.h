#pragma once
#include <poll.h>
#include <sys/socket.h>
#include <thread>
#include <unistd.h>

#include "../src/net.h"

// A tiny web server for the tests: path -> whole response. `keep`: more than one on the same connection.
class TestServer {
 public:
  using Handler = std::function<std::string(const std::string& path, const std::string& request)>;
  explicit TestServer(Handler h, bool keep = false) : h_(std::move(h)) {
    for (port = 18000; (fd_ = tcp_listen(port)) < 0; port++) {}
    th_ = std::thread([this, keep] {
      while (!stop_) {
        pollfd p{fd_, POLLIN, 0};
        if (poll(&p, 1, 50) <= 0) continue;
        int c = accept(fd_, nullptr, nullptr);
        connections++;
        do {
          std::string r;
          char b[4096];
          ssize_t n;
          while (r.find("\r\n\r\n") == std::string::npos && (n = recv(c, b, sizeof b, 0)) > 0) r.append(b, n);
          if (r.empty()) break;
          std::string path = r.substr(4, r.find(' ', 4) - 4), out = h_(path, r);
          for (size_t o = 0; o < out.size();) { n = send(c, out.data() + o, out.size() - o, MSG_NOSIGNAL); if (n <= 0) break; o += n; }
        } while (keep && !stop_);
        close(c);
      }
      close(fd_);
    });
  }
  ~TestServer() { stop_ = true; th_.join(); }
  std::string url(const std::string& p) { return "http://127.0.0.1:" + std::to_string(port) + p; }
  int port;
  std::atomic<int> connections{0};
 private:
  Handler h_;
  int fd_;
  std::atomic<bool> stop_{false};
  std::thread th_;
};
inline std::string ok(const std::string& type, const std::string& body, const std::string& extra = "") {
  return "HTTP/1.1 200 OK\r\nContent-Type: " + type + "\r\nContent-Length: " + std::to_string(body.size()) + "\r\n" + extra + "\r\n" + body;
}
