#include "net.h"

#include <arpa/inet.h>
#include <algorithm>
#include <cerrno>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <fcntl.h>
#include <net/if.h>
#include <netdb.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <unistd.h>

#include "mbedtls/ctr_drbg.h"
#include "mbedtls/entropy.h"
#include "mbedtls/error.h"
#include "mbedtls/net_sockets.h"
#include "mbedtls/ssl.h"
#include "mbedtls/x509_crt.h"
#include "psa/crypto.h"

std::string g_ca_file;

bool Url::parse(const std::string& s, Url& u) {
  size_t p = s.find("://");
  if (p == std::string::npos) return false;
  u = Url();
  u.scheme = lower(s.substr(0, p));
  size_t a = p + 3, e = s.find_first_of("/?#", a);
  std::string auth = s.substr(a, e == std::string::npos ? e : e - a);
  u.path = e == std::string::npos ? "/" : s.substr(e);
  size_t h = u.path.find('#');
  if (h != std::string::npos) u.path.resize(h);
  if (u.path.empty() || u.path[0] != '/') u.path = "/" + u.path;
  size_t at = auth.rfind('@');
  if (at != std::string::npos) { u.userinfo = auth.substr(0, at); auth = auth.substr(at + 1); }
  size_t c = auth.rfind(':');
  u.port = u.scheme == "https" ? 443 : 80;
  if (c != std::string::npos) { u.port = atoi(auth.c_str() + c + 1); auth.resize(c); }
  u.host = auth;
  // A space or control character here would let a playlist inject request headers.
  for (auto& ch : u.path) if ((unsigned char)ch <= 32) ch = '+';
  for (unsigned char ch : u.host) if (ch <= 32) return false;
  return !u.host.empty() && u.port > 0 && u.port < 65536;
}
std::string Url::str() const {
  bool def = port == (scheme == "https" ? 443 : 80);
  return scheme + "://" + (userinfo.empty() ? "" : userinfo + "@") + host + (def ? "" : ":" + std::to_string(port)) + path;
}
std::string Url::resolve(const std::string& base, const std::string& rel) {
  if (rel.find("://") != std::string::npos) return rel;
  Url b;
  if (!parse(base, b)) return rel;
  if (starts_with(rel, "//")) return b.scheme + ":" + rel;
  size_t q = b.path.find('?');
  if (q != std::string::npos) b.path.resize(q);
  std::string p = !rel.empty() && rel[0] == '/' ? rel : b.path.substr(0, b.path.rfind('/') + 1) + rel;
  size_t qs = p.find('?');
  std::string query = qs == std::string::npos ? "" : p.substr(qs);
  std::vector<std::string> out;
  std::string plain = p.substr(0, qs);
  for (auto& seg : split(plain, '/')) {
    if (seg == "..") { if (out.size() > 1) out.pop_back(); }
    else if (seg != ".") out.push_back(seg);
  }
  b.path.clear();
  for (size_t i = 0; i < out.size(); i++) b.path += (i ? "/" : "") + out[i];
  b.path += query;
  return b.str();
}

// ---- TLS ----
namespace {
struct TlsGlobal {
  mbedtls_entropy_context ent;
  mbedtls_ctr_drbg_context rng;
  mbedtls_x509_crt ca;
  mbedtls_ssl_config strict, lenient;
  bool ok = false;
  std::mutex rng_m;
};
int locked_random(void* p, unsigned char* b, size_t n) {
  auto* g = (TlsGlobal*)p;
  std::lock_guard<std::mutex> l(g->rng_m);
  return mbedtls_ctr_drbg_random(&g->rng, b, n);
}
// Without a set clock every certificate looks as if it were from the future. Accept exactly that,
// so that the radio can still reach the network on its first start.
int verify_cb(void*, mbedtls_x509_crt*, int, uint32_t* flags) {
  if (time(nullptr) < 1735689600) *flags &= ~(uint32_t)MBEDTLS_X509_BADCERT_FUTURE;
  return 0;
}
// The Radio's CPU has no AES instructions: ChaCha20 costs about a third of AES-GCM on it.
const int kSuites[] = {MBEDTLS_TLS1_3_CHACHA20_POLY1305_SHA256,
                       MBEDTLS_TLS_ECDHE_ECDSA_WITH_CHACHA20_POLY1305_SHA256,
                       MBEDTLS_TLS_ECDHE_RSA_WITH_CHACHA20_POLY1305_SHA256,
                       MBEDTLS_TLS1_3_AES_128_GCM_SHA256,
                       MBEDTLS_TLS1_3_AES_256_GCM_SHA384,
                       MBEDTLS_TLS_ECDHE_ECDSA_WITH_AES_128_GCM_SHA256,
                       MBEDTLS_TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256,
                       MBEDTLS_TLS_ECDHE_ECDSA_WITH_AES_256_GCM_SHA384,
                       MBEDTLS_TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384,
                       MBEDTLS_TLS_ECDHE_RSA_WITH_AES_128_CBC_SHA256,
                       MBEDTLS_TLS_ECDHE_RSA_WITH_AES_128_CBC_SHA,
                       MBEDTLS_TLS_ECDHE_RSA_WITH_AES_256_CBC_SHA,
                       MBEDTLS_TLS_RSA_WITH_AES_128_GCM_SHA256,
                       MBEDTLS_TLS_RSA_WITH_AES_128_CBC_SHA,
                       0};
TlsGlobal* tls_global() {
  static TlsGlobal g;
  static std::once_flag once;
  std::call_once(once, [] {
    psa_crypto_init();
    mbedtls_entropy_init(&g.ent);
    mbedtls_ctr_drbg_init(&g.rng);
    mbedtls_x509_crt_init(&g.ca);
    if (mbedtls_ctr_drbg_seed(&g.rng, mbedtls_entropy_func, &g.ent, nullptr, 0)) { logf("tls: no entropy"); return; }
    if (mbedtls_x509_crt_parse_file(&g.ca, g_ca_file.c_str()) < 0) logf("tls: cannot read %s", g_ca_file.c_str());
    for (auto* c : {&g.strict, &g.lenient}) {
      mbedtls_ssl_config_init(c);
      mbedtls_ssl_config_defaults(c, MBEDTLS_SSL_IS_CLIENT, MBEDTLS_SSL_TRANSPORT_STREAM, MBEDTLS_SSL_PRESET_DEFAULT);
      mbedtls_ssl_conf_rng(c, locked_random, &g);
      mbedtls_ssl_conf_ca_chain(c, &g.ca, nullptr);
      mbedtls_ssl_conf_verify(c, verify_cb, nullptr);
      mbedtls_ssl_conf_ciphersuites(c, kSuites);
      mbedtls_ssl_conf_authmode(c, c == &g.strict ? MBEDTLS_SSL_VERIFY_REQUIRED : MBEDTLS_SSL_VERIFY_OPTIONAL);
    }
    g.ok = true;
  });
  return &g;
}
int bio_send(void* p, const unsigned char* b, size_t n) {
  ssize_t r = send(*(int*)p, b, n, MSG_NOSIGNAL);
  if (r >= 0) return (int)r;
  return errno == EAGAIN || errno == EINTR ? MBEDTLS_ERR_SSL_WANT_WRITE : MBEDTLS_ERR_NET_SEND_FAILED;
}
int bio_recv(void* p, unsigned char* b, size_t n) {
  ssize_t r = recv(*(int*)p, b, n, 0);
  if (r >= 0) return (int)r;
  return errno == EAGAIN || errno == EINTR ? MBEDTLS_ERR_SSL_WANT_READ : MBEDTLS_ERR_NET_RECV_FAILED;
}
}  // namespace

struct Conn::Tls { mbedtls_ssl_context ssl; };

// 1 ready, 0 timeout, -1 cancelled or failed
int Conn::wait(bool wr, int timeout_ms) {
  int64_t end = mono_ms() + timeout_ms;
  for (;;) {
    if (cancel_ && *cancel_) return -1;
    int left = (int)(end - mono_ms());
    if (left <= 0) return 0;
    pollfd p{fd_, (short)(wr ? POLLOUT : POLLIN), 0};
    int r = poll(&p, 1, left < 200 ? left : 200);
    if (r > 0) return 1;
    if (r < 0 && errno != EINTR) return -1;
  }
}

bool Conn::connect(const std::string& host, int port, bool tls, int timeout_ms, bool verify) {
  close();
  addrinfo hints{}, *res = nullptr;
  hints.ai_family = AF_INET;
  hints.ai_socktype = SOCK_STREAM;
  if (getaddrinfo(host.c_str(), std::to_string(port).c_str(), &hints, &res) || !res) {
    auto ifs = interfaces();
    error = std::any_of(ifs.begin(), ifs.end(), [](const Iface& i) { return i.addr >> 16 != 0xA9FE; }) ? "Server not found" : "No network";
    return false;
  }
  for (addrinfo* a = res; a && fd_ < 0; a = a->ai_next) {
    fd_ = socket(AF_INET, SOCK_STREAM, 0);
    if (fd_ < 0) break;
    fcntl(fd_, F_SETFD, FD_CLOEXEC);
    fcntl(fd_, F_SETFL, O_NONBLOCK);
    int one = 1, rcv = 128 * 1024;
    setsockopt(fd_, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
    setsockopt(fd_, SOL_SOCKET, SO_KEEPALIVE, &one, sizeof one);
    setsockopt(fd_, SOL_SOCKET, SO_RCVBUF, &rcv, sizeof rcv);
    int e = 0;
    socklen_t el = sizeof e;
    if ((::connect(fd_, a->ai_addr, a->ai_addrlen) == 0 || errno == EINPROGRESS) && wait(true, timeout_ms) == 1 &&
        getsockopt(fd_, SOL_SOCKET, SO_ERROR, &e, &el) == 0 && e == 0)
      break;
    ::close(fd_);
    fd_ = -1;
    if (cancel_ && *cancel_) break;
  }
  freeaddrinfo(res);
  if (fd_ < 0) { error = "Server does not answer"; return false; }
  if (!tls) return true;

  TlsGlobal* g = tls_global();
  if (!g->ok) { error = "Secure connection unavailable"; close(); return false; }
  tls_ = new Tls;
  mbedtls_ssl_init(&tls_->ssl);
  int r = mbedtls_ssl_setup(&tls_->ssl, verify ? &g->strict : &g->lenient);
  if (!r) r = mbedtls_ssl_set_hostname(&tls_->ssl, host.c_str());
  mbedtls_ssl_set_bio(&tls_->ssl, &fd_, bio_send, bio_recv, nullptr);
  int64_t end = mono_ms() + timeout_ms;
  while (!r && (r = mbedtls_ssl_handshake(&tls_->ssl)) != 0) {
    if (r != MBEDTLS_ERR_SSL_WANT_READ && r != MBEDTLS_ERR_SSL_WANT_WRITE) break;
    int left = (int)(end - mono_ms());
    if (left <= 0 || wait(r == MBEDTLS_ERR_SSL_WANT_WRITE, left) != 1) break;
    r = 0;
  }
  if (r) {
    char msg[120];
    mbedtls_strerror(r, msg, sizeof msg);
    logf("tls: %s: %s (verify %x)", host.c_str(), msg, (unsigned)mbedtls_ssl_get_verify_result(&tls_->ssl));
    error = "Secure connection failed";
    close();
    return false;
  }
  return true;
}

int Conn::read(void* b, int n, int timeout_ms) {
  if (fd_ < 0) return -1;
  int64_t end = mono_ms() + timeout_ms;
  for (;;) {
    int r;
    bool wr = false;
    if (tls_) {
      r = mbedtls_ssl_read(&tls_->ssl, (unsigned char*)b, n);
      if (r > 0) return r;
      if (r == 0 || r == MBEDTLS_ERR_SSL_PEER_CLOSE_NOTIFY || r == MBEDTLS_ERR_SSL_CONN_EOF) return 0;
      if (r == MBEDTLS_ERR_SSL_RECEIVED_NEW_SESSION_TICKET) continue;
      if (r != MBEDTLS_ERR_SSL_WANT_READ && r != MBEDTLS_ERR_SSL_WANT_WRITE) return -1;
      wr = r == MBEDTLS_ERR_SSL_WANT_WRITE;
    } else {
      r = (int)recv(fd_, b, n, 0);
      if (r >= 0) return r;
      if (errno != EAGAIN && errno != EINTR) return -1;
    }
    int left = (int)(end - mono_ms());
    r = left > 0 ? wait(wr, left) : 0;
    if (r <= 0) return r < 0 ? -1 : -2;
  }
}
bool Conn::read_full(void* b, int n, int timeout_ms) {
  for (char* p = (char*)b; n > 0;) {
    int r = read(p, n, timeout_ms);
    if (r <= 0) return false;
    p += r;
    n -= r;
  }
  return true;
}
bool Conn::write(const void* b, int n, int timeout_ms) {
  if (fd_ < 0) return false;
  for (const char* p = (const char*)b; n > 0;) {
    int r;
    bool wr = true;
    if (tls_) {
      r = mbedtls_ssl_write(&tls_->ssl, (const unsigned char*)p, n);
      if (r < 0 && r != MBEDTLS_ERR_SSL_WANT_READ && r != MBEDTLS_ERR_SSL_WANT_WRITE) return false;
      wr = r != MBEDTLS_ERR_SSL_WANT_READ;
    } else {
      r = (int)send(fd_, p, n, MSG_NOSIGNAL);
      if (r < 0 && errno != EAGAIN && errno != EINTR) return false;
    }
    if (r > 0) { p += r; n -= r; }
    else if (wait(wr, timeout_ms) != 1) return false;
  }
  return true;
}
void Conn::close() {
  if (tls_) {
    if (fd_ >= 0) mbedtls_ssl_close_notify(&tls_->ssl);
    mbedtls_ssl_free(&tls_->ssl);
    delete tls_;
    tls_ = nullptr;
  }
  if (fd_ >= 0) ::close(fd_);
  fd_ = -1;
}

// ---- HTTP ----
static std::string base64(const std::string& s) {
  static const char* t = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  std::string r;
  for (size_t i = 0; i < s.size(); i += 3) {
    uint32_t v = (uint8_t)s[i] << 16 | (i + 1 < s.size() ? (uint8_t)s[i + 1] << 8 : 0) | (i + 2 < s.size() ? (uint8_t)s[i + 2] : 0);
    r += t[v >> 18];
    r += t[v >> 12 & 63];
    r += i + 1 < s.size() ? t[v >> 6 & 63] : '=';
    r += i + 2 < s.size() ? t[v & 63] : '=';
  }
  return r;
}

int Http::raw(void* b, int n) {
  if (pos_ < buf_.size()) {
    int k = (int)std::min<size_t>(n, buf_.size() - pos_);
    memcpy(b, buf_.data() + pos_, k);
    pos_ += k;
    return k;
  }
  return c_.read(b, n, timeout_);
}
bool Http::line(std::string& s) {
  s.clear();
  for (;;) {
    size_t nl = buf_.find('\n', pos_);
    if (nl != std::string::npos) {
      s = buf_.substr(pos_, nl - pos_);
      pos_ = nl + 1;
      if (!s.empty() && s.back() == '\r') s.pop_back();
      return true;
    }
    if (buf_.size() - pos_ > 32768) return false;
    char t[1024];
    int r = c_.read(t, sizeof t, timeout_);
    if (r <= 0) return false;
    buf_.erase(0, pos_);
    pos_ = 0;
    buf_.append(t, r);
  }
}
bool Http::request(const Url& u, const HttpOpts& o) {
  std::string to = u.scheme + u.host + ":" + std::to_string(u.port);
  bool again = reusable_ && left_ == 0 && !chunked_ && pos_ == buf_.size() && to == peer_ && c_.ok();
  reusable_ = false;
  peer_ = to;
  buf_.clear();
  pos_ = 0;
  h_.clear();
  chunked_ = false;
  left_ = length = -1;
  timeout_ = o.timeout_ms;
  if (u.scheme != "http" && u.scheme != "https") { error = "Unsupported address"; return false; }
  if (!again && !c_.connect(u.host, u.port, u.scheme == "https", o.timeout_ms, o.verify)) { error = c_.error; return false; }
  bool def = u.port == (u.scheme == "https" ? 443 : 80);
  std::string r = o.method + " " + u.path + " HTTP/1.1\r\nHost: " + u.host + (def ? "" : ":" + std::to_string(u.port)) +
                  "\r\nUser-Agent: SqueezeboxRadio/1.0\r\nAccept: */*\r\nConnection: " + (o.keep ? "keep-alive" : "close") + "\r\n";
  if (!u.userinfo.empty()) r += "Authorization: Basic " + base64(url_decode(u.userinfo)) + "\r\n";
  for (auto& h : o.headers) r += h + "\r\n";
  if (!o.body.empty() || o.method == "POST")
    r += "Content-Type: " + o.content_type + "\r\nContent-Length: " + std::to_string(o.body.size()) + "\r\n";
  std::string l;
  bool ok = c_.write(r + "\r\n" + o.body) && line(l);
  if (!ok && again) {  // the server had closed it in the meantime
    buf_.clear();
    pos_ = 0;
    if (!c_.connect(u.host, u.port, u.scheme == "https", o.timeout_ms, o.verify)) { error = c_.error; return false; }
    ok = c_.write(r + "\r\n" + o.body) && line(l);
  }
  if (!ok) { error = "Server closed the connection"; return false; }
  // "HTTP/1.1 200 OK", or "ICY 200 OK" from old Shoutcast servers.
  std::string proto = l;
  size_t sp = l.find(' ');
  status = sp == std::string::npos ? 0 : atoi(l.c_str() + sp + 1);
  if (!status) { error = "Unexpected answer"; return false; }
  while (line(l) && !l.empty()) {
    size_t c = l.find(':');
    if (c != std::string::npos) h_[lower(trim(l.substr(0, c)))] = trim(l.substr(c + 1));
  }
  chunked_ = icontains(header("transfer-encoding"), "chunked");
  if (!header("content-length").empty() && !chunked_) left_ = length = strtoll(header("content-length").c_str(), nullptr, 10);
  if (chunked_) left_ = 0;
  reusable_ = o.keep && starts_with(proto, "HTTP/1.1") && !icontains(header("connection"), "close");
  return true;
}
bool Http::open(const std::string& addr, const HttpOpts& o) {
  url = addr;
  for (int hop = 0; hop < 8; hop++) {
    Url u;
    if (!Url::parse(url, u)) { error = "Invalid address"; return false; }
    if (!request(u, o)) return false;
    if (status / 100 == 3 && !header("location").empty()) { url = Url::resolve(url, header("location")); continue; }
    if (status / 100 != 2) { error = status == 404 ? "Not found" : strf("Server error %d", status); return false; }
    return true;
  }
  error = "Too many redirects";
  return false;
}
std::string Http::header(const std::string& n) const { auto i = h_.find(n); return i == h_.end() ? "" : i->second; }
int Http::read(void* b, int n) {
  if (chunked_ && left_ == 0) {
    std::string l;
    if (!line(l) || (l.empty() && !line(l))) return -1;
    left_ = strtoll(l.c_str(), nullptr, 16);
    if (left_ <= 0) {
      left_ = 0;
      chunked_ = false;
      if (reusable_) while (line(l) && !l.empty()) {}
      return 0;
    }
  }
  if (left_ == 0) return 0;
  if (left_ > 0 && n > left_) n = (int)left_;
  int r = raw(b, n);
  if (r > 0 && left_ > 0) left_ -= r;
  if (r == 0 && left_ > 0) return -1;
  return r;
}

bool http_fetch(const std::string& url, std::string& out, const HttpOpts& o, size_t max, const Cancel* c, std::string* err) {
  Http h(c);
  return http_fetch(h, url, out, o, max, err);
}
bool http_fetch(Http& h, const std::string& url, std::string& out, const HttpOpts& o, size_t max, std::string* err) {
  out.clear();
  if (!h.open(url, o)) { if (err) *err = h.error; return false; }
  char b[8192];
  int r;
  while ((r = h.read(b, sizeof b)) > 0) {
    if (out.size() + r > max) { if (err) *err = "Answer too large"; return false; }
    out.append(b, r);
  }
  if (r < 0) { if (err) *err = "Connection lost"; return false; }
  return true;
}

// ---- Plain sockets ----
int udp_socket(int port, bool broadcast, bool reuse) {
  int fd = socket(AF_INET, SOCK_DGRAM, 0);
  if (fd < 0) return -1;
  fcntl(fd, F_SETFD, FD_CLOEXEC);
  fcntl(fd, F_SETFL, O_NONBLOCK);
  int one = 1;
  if (reuse) setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
  if (broadcast) setsockopt(fd, SOL_SOCKET, SO_BROADCAST, &one, sizeof one);
  sockaddr_in a{};
  a.sin_family = AF_INET;
  a.sin_port = htons(port);
  if (bind(fd, (sockaddr*)&a, sizeof a)) { ::close(fd); return -1; }
  return fd;
}
int tcp_listen(int port) {
  int fd = socket(AF_INET, SOCK_STREAM, 0);
  if (fd < 0) return -1;
  fcntl(fd, F_SETFD, FD_CLOEXEC);
  int one = 1;
  setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
  sockaddr_in a{};
  a.sin_family = AF_INET;
  a.sin_port = htons(port);
  if (bind(fd, (sockaddr*)&a, sizeof a) || listen(fd, 8)) { ::close(fd); return -1; }
  return fd;
}
int accept_cloexec(int lfd, std::string* peer) {
  sockaddr_in a{};
  socklen_t l = sizeof a;
  int fd = accept(lfd, (sockaddr*)&a, &l);
  if (fd < 0) return -1;
  fcntl(fd, F_SETFD, FD_CLOEXEC);
  fcntl(fd, F_SETFL, O_NONBLOCK);
  if (peer) *peer = inet_ntoa(a.sin_addr);
  return fd;
}
std::vector<Iface> interfaces() {
  std::vector<Iface> out;
  int s = socket(AF_INET, SOCK_DGRAM, 0);
  if (s < 0) return out;
  ifreq ifs[16];
  ifconf c;
  c.ifc_len = sizeof ifs;
  c.ifc_req = ifs;
  if (ioctl(s, SIOCGIFCONF, &c) == 0)
    for (int i = 0; i < c.ifc_len / (int)sizeof(ifreq); i++) {
      Iface f;
      ifreq r = ifs[i];
      f.name = r.ifr_name;
      auto addr = [](const ifreq& q) { return ((const sockaddr_in*)&q.ifr_addr)->sin_addr; };
      f.addr = ntohl(addr(r).s_addr);
      f.ip = inet_ntoa(addr(r));
      if (ioctl(s, SIOCGIFFLAGS, &r) == 0) f.up = (r.ifr_flags & IFF_RUNNING) && !(r.ifr_flags & IFF_LOOPBACK);
      if (ioctl(s, SIOCGIFNETMASK, &r) == 0) f.mask = ntohl(addr(r).s_addr);
      if (ioctl(s, SIOCGIFHWADDR, &r) == 0) {
        auto* m = (unsigned char*)r.ifr_hwaddr.sa_data;
        f.mac = strf("%02x:%02x:%02x:%02x:%02x:%02x", m[0], m[1], m[2], m[3], m[4], m[5]);
      }
      in_addr b;
      b.s_addr = htonl(f.addr | ~f.mask);
      f.bcast = inet_ntoa(b);
      if (f.up) out.push_back(f);
    }
  ::close(s);
  return out;
}
