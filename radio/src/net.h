// Sockets, TLS and a small HTTP client that understands what radio servers really send.
#pragma once
#include "util.h"

struct mbedtls_ssl_context;
struct mbedtls_ssl_config;

using Cancel = std::atomic<bool>;

struct Url {
  std::string scheme, host, path;  // path includes the query, starts with '/'
  int port = 0;
  std::string userinfo;
  static bool parse(const std::string& s, Url& u);
  static std::string resolve(const std::string& base, const std::string& rel);
  std::string str() const;
};

// Location of the CA bundle, set once at start.
extern std::string g_ca_file;

// A TCP connection with optional TLS. Every call gives up after `timeout_ms` or when cancel is set.
class Conn {
 public:
  explicit Conn(const Cancel* cancel = nullptr) : cancel_(cancel) {}
  ~Conn() { close(); }
  Conn(const Conn&) = delete;
  bool connect(const std::string& host, int port, bool tls, int timeout_ms, bool verify = true);
  void adopt(int fd) { close(); fd_ = fd; }
  int read(void* b, int n, int timeout_ms);  // >0 bytes, 0 end of stream, -1 error, -2 timeout
  bool read_full(void* b, int n, int timeout_ms);
  bool write(const void* b, int n, int timeout_ms = 10000);
  bool write(const std::string& s) { return write(s.data(), (int)s.size()); }
  void close();
  bool ok() const { return fd_ >= 0; }
  int fd() const { return fd_; }
  std::string error;

 private:
  struct Tls;
  int wait(bool wr, int timeout_ms);
  int fd_ = -1;
  Tls* tls_ = nullptr;
  const Cancel* cancel_;
};

struct HttpOpts {
  std::string method = "GET";
  std::string body, content_type;
  std::vector<std::string> headers;
  int timeout_ms = 10000;
  bool verify = true;
  bool keep = false;  // leaves the connection open for the next request: encrypting anew takes this processor a second or two
};

class Http {
 public:
  explicit Http(const Cancel* c = nullptr) : c_(c) {}
  bool open(const std::string& url, const HttpOpts& o = HttpOpts());  // follows redirects
  int read(void* b, int n);  // body bytes; 0 end, <0 error or timeout
  void close() { c_.close(); }
  std::string header(const std::string& lower_name) const;
  int status = 0;
  std::string url;  // final address after redirects
  std::string error;
  int64_t length = -1;

 private:
  bool request(const Url& u, const HttpOpts& o);
  int raw(void* b, int n);
  bool line(std::string& s);
  Conn c_;
  std::map<std::string, std::string> h_;
  std::string buf_;
  size_t pos_ = 0;
  bool chunked_ = false, reusable_ = false;
  std::string peer_;  // what c_ is connected to
  int64_t left_ = -1;
  int timeout_ = 10000;
};

// Fetch a whole body. Empty optional error on success.
bool http_fetch(const std::string& url, std::string& out, const HttpOpts& o = HttpOpts(), size_t max = 4 << 20,
                const Cancel* c = nullptr, std::string* err = nullptr);
// The same with a connection that stays open for the next one, if `o.keep` is set.
bool http_fetch(Http& h, const std::string& url, std::string& out, const HttpOpts& o, size_t max, std::string* err = nullptr);

int udp_socket(int port, bool broadcast, bool reuse = true);  // -1 on failure; non-blocking
int tcp_listen(int port);
int accept_cloexec(int lfd, std::string* peer = nullptr);
struct Iface { std::string name, ip, bcast, mac; uint32_t addr = 0, mask = 0; bool up = false; };
std::vector<Iface> interfaces();
