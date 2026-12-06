// Read map10 path supports and remove those incompatible with a score cutoff.
// Input is written by map10_filtered.py. Each mask consists of three words.
#include <algorithm>
#include <array>
#include <bit>
#include <cstdint>
#include <iostream>
#include <numeric>
#include <vector>

namespace {
using Mask = std::array<uint64_t, 3>;

template <typename F>
void ForEachBit(const Mask& mask, F f) {
  for (int j = 0; j < 3; ++j) {
    for (uint64_t word = mask[j]; word; word &= word - 1) {
      f(64 * j + std::countr_zero(word));
    }
  }
}

struct Terminal {
  int weight;
  std::vector<int> options;
};

// Distribute each terminal's reward among parcels compulsory for that terminal.
// For any nonnegative price, the budget and positive excess charges give an
// upper bound on the total reward available from the remaining purchases.
bool CanReach(const std::vector<Terminal>& terminals, const std::vector<int>& extra,
              const std::vector<Mask>& masks, const Mask& bought,
              const std::vector<int>& costs, int money, int target) {
  constexpr int64_t scale = 1000000;
  constexpr std::array<int, 5> prices = {3, 5, 7, 9, 12};
  std::array<std::array<int64_t, 192>, prices.size()> charges{};
  int free = 0;
  for (const auto& terminal : terminals) {
    Mask must = {~bought[0], ~bought[1], ~bought[2]};
    bool possible = false;
    for (int id : terminal.options) {
      if (extra[id] > money) continue;
      possible = true;
      for (int j = 0; j < 3; ++j) must[j] &= masks[id][j];
      if (!(must[0] | must[1] | must[2])) break;
    }
    if (!possible) continue;
    if (!(must[0] | must[1] | must[2])) {
      free += terminal.weight;
      continue;
    }
    for (int k = 0; k < prices.size(); ++k) {
      int64_t remaining = scale * terminal.weight;
      int last = 0;
      ForEachBit(must, [&](int p) {
        last = p;
        int64_t capacity = static_cast<int64_t>(prices[k]) * costs[p];
        int64_t take = std::min(remaining, std::max<int64_t>(0, capacity - charges[k][p]));
        charges[k][p] += take;
        remaining -= take;
      });
      charges[k][last] += remaining;
    }
  }
  for (int k = 0; k < prices.size(); ++k) {
    int64_t upper = free * scale + static_cast<int64_t>(prices[k]) * money;
    for (int p = 0; p < costs.size(); ++p) {
      upper += std::max<int64_t>(0, charges[k][p] - static_cast<int64_t>(prices[k]) * costs[p]);
    }
    if (upper < target * scale) return false;
  }
  return true;
}
}  // namespace

int main() {
  int n, budget, cutoff, count, groups;
  if (!(std::cin >> n >> budget >> cutoff >> count >> groups) || n < 1 || n > 192) return 1;
  std::vector<int> costs(n), price(count);
  for (auto& c : costs) std::cin >> c;
  std::vector<Mask> masks(count);
  std::vector<std::vector<int>> using_parcel(n);
  for (int i = 0; i < count; ++i) {
    for (auto& word : masks[i]) std::cin >> word;
    ForEachBit(masks[i], [&](int p) {
      price[i] += costs.at(p);
      using_parcel[p].push_back(i);
    });
  }
  std::vector<Terminal> terminals(groups);
  for (auto& terminal : terminals) {
    int size;
    std::cin >> terminal.weight >> size;
    terminal.options.resize(size);
    for (int& id : terminal.options) std::cin >> id;
  }
  if (!std::cin) return 1;

  std::vector<bool> keep(count, true);
  std::vector<int> extra;
  for (;;) {
    int removed = 0;
    for (int i = 0; i < count; ++i) {
      if (!keep[i]) continue;
      extra = price;
      ForEachBit(masks[i], [&](int p) {
        for (int id : using_parcel[p]) extra[id] -= costs[p];
      });
      if (!CanReach(terminals, extra, masks, masks[i], costs, budget - price[i], cutoff)) {
        keep[i] = false;
        ++removed;
      }
    }
    std::cerr << "Removed " << removed << " supports this pass\n";
    if (!removed) break;
    for (auto& terminal : terminals) {
      std::erase_if(terminal.options, [&](int id) { return !keep[id]; });
    }
  }
  for (int i = 0; i < count; ++i) if (keep[i]) std::cout << i << '\n';
}
