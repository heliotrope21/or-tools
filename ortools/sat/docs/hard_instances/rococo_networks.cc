// Enumerate all affordable high-link sets satisfying necessary routing cuts.
#include <algorithm>
#include <string>
#include <bit>
#include <cstdint>
#include <iostream>


using Mask = uint64_t;
struct Edge {
  int id, u, v, price[5], heavy;
};
struct Cut {
  Mask cross = 0;
  int total, heavy;
};
Edge edges[45];
Cut cuts[511];
int prefix[46], low[46], k, limit, shard, shards;
int prefix_number = 0;
int adjacent[10], heavy_load[10][1024];
long long visited, connected, emitted;
constexpr int capacity[] = {0, 512, 768, 1024, 1920};

// Return true when some choice of equipment passes every necessary cut.
// On a violated cut some crossing link must increase. Partition choices by
// the first such link, holding earlier links at their current capacities.
int level[45];

bool Complete(Mask high, Mask small, Mask locked, int money, int left, int start) {
  for (int i = start; i < 511; ++i) {
    const Cut& cut = cuts[i];
    int sum = 0;
    for (Mask bits = cut.cross & high; bits; bits &= bits - 1)
      sum += capacity[level[std::countr_zero(bits)]];
    if (sum >= cut.heavy && sum + 128 * std::popcount(cut.cross & small) >= cut.total)
      continue;
    Mask options = cut.cross & ~(locked | small);
    while (options) {
      int e = std::countr_zero(options);
      Mask bit = Mask{1} << e;
      if (high & bit) {
        if (level[e] < 4) {
          int delta = edges[e].price[level[e]+1] - edges[e].price[level[e]];
          if (delta <= money) {
            ++level[e];
            bool found = Complete(high, small, locked, money - delta, left, i);
            --level[e];
            if (found) return true;
          }
        }
      } else if (left && edges[e].price[0] <= money) {
        if (Complete(high, small | bit, locked, money - edges[e].price[0], left - 1, i))
          return true;
      }
      locked |= bit;
      options &= options - 1;
    }
    return false;
  }
  return true;
}

bool Refine(Mask high, Mask locked, int money, int left, int start) {
  for (int i = start; i < 511; ++i) {
    auto cut = cuts[i];
    int sum = 0;
    for (Mask bits = cut.cross & high; bits; bits &= bits - 1)
      sum += capacity[level[std::countr_zero(bits)]];
    int need = std::max(cut.heavy, cut.total - 128 * left);
    if (sum >= need) continue;
    Mask options = cut.cross & high & ~locked;
    while (options) {
      int e = std::countr_zero(options);
      if (level[e] < 4) {
        int delta = edges[e].price[level[e]+1] - edges[e].price[level[e]];
        if (delta <= money) {
          ++level[e];
          bool found = Refine(high, locked, money - delta, left, i);
          --level[e];
          if (found) return true;
        }
      }
      locked |= Mask{1} << e;
      options &= options - 1;
    }
    return false;
  }
  return Complete(high, 0, locked, money + low[left], left, 0);
}

void Check(Mask selected, int money) {
  ++visited;
  int leaf_cost = 0;
  Mask forced = 0;
  for (int j = 0; j < 10; ++j) {
    if (cuts[j].heavy <= 512) continue;
    Mask cross = selected & cuts[j].cross;
    if (std::has_single_bit(cross) && !(forced & cross)) {
      const auto& e = edges[std::countr_zero(cross)];
      int tier = cuts[j].heavy > 1024 ? 4 : cuts[j].heavy > 768 ? 3 : 2;
      leaf_cost += e.price[tier] - e.price[1];
      if (leaf_cost > money) return;
      forced |= cross;
    }
  }
  int reached = 1, frontier = 1;
  while (frontier) {
    int v = std::countr_zero(unsigned(frontier));
    frontier &= frontier - 1;
    frontier |= adjacent[v] & ~reached;
    reached |= adjacent[v];
  }
  if (reached != 1023) return;
  ++connected;
  // Every heavy commodity uses a high-capacity path. Add the volume
  // crossing each BFS layer, counting each commodity at one end only.
  int volume = 0;
  for (int u = 0; u < 9; ++u) {
    int seen = 1 << u, next = adjacent[u];
    while (heavy_load[u][1023 ^ seen]) {
      volume += heavy_load[u][1023 ^ seen];
      seen |= next;
      int more = 0;
      while (next) {
        more |= adjacent[std::countr_zero(unsigned(next))];
        next &= next - 1;
      }
      next = more & ~seen;
    }
  }
  // The first upgrade price buys at most 2*(1920-512) extra volume.
  // Even the light commodities must travel at least one hop (2030 units).
  int upgrades[11], count = 0;
  for (Mask bits = selected; bits; bits &= bits - 1) {
    const auto& e = edges[std::countr_zero(bits)];
    upgrades[count++] = e.price[2] - e.price[1];
  }
  std::sort(upgrades, upgrades + count);
  for (int small = 0; small <= 45 - k && low[small] + leaf_cost <= money; ++small) {
    int remaining = money - low[small];
    int max_capacity = k * 1024 + 256 * small;
    for (int j = 0; j < k && remaining >= upgrades[j]; ++j) {
      remaining -= upgrades[j];
      max_capacity += 2816;
    }
    if (max_capacity < volume + 2030) continue;
    if (!Refine(selected, 0, money - low[small], small, 0)) continue;
    ++emitted;
    for (Mask bits = selected; bits; bits &= bits - 1)
      std::cout << edges[std::countr_zero(bits)].id << ' ';
    std::cout << '\n';
    return;
  }
}

void Visit(int from, int left, int money, Mask chosen, int unseen) {
  if (std::popcount(unsigned(unseen)) > 2 * left) return;
  if (left == k - 4 && prefix_number++ % shards != shard) return;
  if (!left) {
    Check(chosen, money);
    return;
  }
  for (int i = from; i + left <= 45; ++i) {
    if (prefix[i + left] - prefix[i] > money) break;
    const auto& e = edges[i];
    int missing = unseen & ~((1 << e.u) | (1 << e.v));
    if (std::popcount(unsigned(missing)) > 2 * (left - 1)) continue;
    adjacent[e.u] |= 1 << e.v;
    adjacent[e.v] |= 1 << e.u;
    Visit(i + 1, left - 1, money - e.price[1], chosen | (Mask{1} << i), missing);
    adjacent[e.u] ^= 1 << e.v;
    adjacent[e.v] ^= 1 << e.u;
  }
}

int main(int argc, char** argv) {
  if (argc != 5) return 1;
  shard = std::stoi(argv[3]);
  shards = std::stoi(argv[4]);
  if (shards <= 0 || shard < 0 || shard >= shards) return 1;
  k = std::stoi(argv[1]);
  limit = std::stoi(argv[2]);
  if ((k != 10 && k != 11) || limit < 0 || limit > 19448) return 1;
  for (int i = 0; i < 45; ++i) {
    auto& e = edges[i];
    if (!(std::cin >> e.id >> e.u >> e.v) || e.u < 0 || e.u >= e.v || e.v >= 10)
      return 1;
    for (int& price : e.price) std::cin >> price;
    if (!(std::cin >> e.heavy) || e.price[0] < 1 ||
        !std::is_sorted(e.price, e.price + 5) ||
        (i && e.price[1] < edges[i - 1].price[1])) return 1;
    prefix[i+1] = prefix[i] + e.price[1];
    low[i+1] = e.price[0];
    for (int mask = 1; mask < 1024; ++mask)
      if ((mask >> e.v) & 1) heavy_load[e.u][mask] += e.heavy;
    for (int m = 1; m < 512; ++m)
      if (((m >> e.u) ^ (m >> e.v)) & 1) cuts[m-1].cross |= Mask{1} << i;
  }
  for (auto& cut : cuts) std::cin >> cut.total >> cut.heavy;
  if (!std::cin) return 1;
  std::sort(low + 1, low + 46);
  for (int i = 1; i <= 45; ++i) low[i] += low[i-1];
  std::sort(cuts, cuts + 511, [](const Cut& a, const Cut& b) {
    return std::popcount(a.cross) < std::popcount(b.cross);
  });
  std::fill(level, level + 45, 1);
  Visit(0, k, limit, 0, 1023);
  std::cerr << visited << " covered, " << connected << " connected, " << emitted << " candidates\n";
}
