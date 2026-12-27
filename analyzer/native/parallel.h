// Shared by the native libraries: a small thread pool substitute, so neither needs OpenMP
// (whose runtime is an extra file to ship on Windows and macOS).
#pragma once
#include <algorithm>
#include <atomic>
#include <thread>
#include <vector>

// Run work(index) for 0..count-1 on up to `threads` threads. `work` must not throw. If the
// system refuses a thread, the ones already running finish the work.
template <class Work> void parallel_for(int count, int threads, const Work &work)
{
  std::atomic<int> next(0);
  auto loop = [&] {
    for (int i; (i = next.fetch_add(1)) < count;)
      work(i);
  };
  std::vector<std::thread> pool;
  try
  {
    for (int i = 1; i < std::min(threads, count); i++)
      pool.emplace_back(loop);
  }
  catch (...)
  {
  }
  loop();
  for (auto &t : pool)
    t.join();
}
