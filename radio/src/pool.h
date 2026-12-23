// A few threads that take jobs from a queue, in order. The work of one kind gets a pool of its own when it must not
// hold up the others.
#pragma once
#include <condition_variable>
#include <deque>
#include <functional>
#include <mutex>
#include <thread>
#include <vector>

class Pool {
 public:
  explicit Pool(int threads) {
    for (int i = 0; i < threads; i++) th_.emplace_back([this] { run(); });
  }
  ~Pool() { close(); }
  void add(std::function<void()> job) {
    std::lock_guard<std::mutex> l(m_);
    if (closed_) return;
    q_.push_back(std::move(job));
    cv_.notify_one();
  }
  // Drops what has not begun and waits for what has.
  void close() {
    std::deque<std::function<void()>> drop;
    {
      std::lock_guard<std::mutex> l(m_);
      closed_ = true;
      drop.swap(q_);
    }
    cv_.notify_all();
    for (auto& t : th_) t.join();
    th_.clear();
  }

 private:
  void run() {
    for (;;) {
      std::function<void()> f;
      {
        std::unique_lock<std::mutex> l(m_);
        cv_.wait(l, [&] { return closed_ || !q_.empty(); });
        if (closed_) return;
        f = std::move(q_.front());
        q_.pop_front();
      }
      f();
    }
  }
  std::mutex m_;
  std::condition_variable cv_;
  std::deque<std::function<void()>> q_;
  bool closed_ = false;
  std::vector<std::thread> th_;
};
