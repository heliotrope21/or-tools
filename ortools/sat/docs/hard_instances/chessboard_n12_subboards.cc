#include <algorithm>
#include <array>
#include <bit>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <utility>
#include <vector>

namespace {

using Mask = std::uint64_t;
constexpr int kSide = 12;

// A bishop forces every other cell on its diagonal to be empty.
int DiagonalCost(std::array<int, 2 * kSide - 1> counts, int needed) {
  std::sort(counts.begin(), counts.end());
  int cost = 0;
  for (const int count : counts) {
    if (count == 0) continue;
    cost += count - 1;
    if (--needed == 0) return cost;
  }
  return kSide * kSide;
}

struct Attacks {
  Mask knight = 0;
  Mask bishop = 0;
};

bool Possible(Mask empty, int limit, const std::vector<Attacks>& attacks,
              int knights, int bishops) {
  const int spare = limit - std::popcount(empty);
  int possible_knights = 0;
  int possible_bishops = 0;
  int possible_either = 0;
  int num_branches = 4;
  std::array<Mask, 3> branches{};
  for (int i = 0; i < static_cast<int>(attacks.size()); ++i) {
    const Mask cell = Mask{1} << i;
    if (empty & cell) continue;
    const Mask knight = attacks[i].knight & ~empty;
    const Mask bishop = attacks[i].bishop & ~empty;
    possible_knights += knight == 0;
    possible_bishops += bishop == 0;
    possible_either += knight == 0 || bishop == 0;
    if (knight == 0 || bishop == 0 || spare == 0) continue;
    std::array<Mask, 3> options{cell, knight, bishop};
    int count = 1;
    if (std::popcount(knight) <= spare) options[count++] = knight;
    if (std::popcount(bishop) <= spare) options[count++] = bishop;
    if (count < num_branches) {
      num_branches = count;
      branches = options;
    }
  }
  if (possible_knights >= knights && possible_bishops >= bishops &&
      possible_either >= knights + bishops) return true;
  if (spare == 0) return false;
  // An incompatible cell either becomes empty or loses all targets of
  // one of its two possible piece types.
  if (num_branches < 4) {
    for (int i = 0; i < num_branches; ++i) {
      if (Possible(empty | branches[i], limit, attacks, knights, bishops)) return true;
    }
    return false;
  }
  // Every remaining cell allows some piece. A shortage of one type requires
  // making at least one currently incompatible cell allow that type.
  const bool need_knight = possible_knights < knights;
  for (int i = 0; i < static_cast<int>(attacks.size()); ++i) {
    if (empty & (Mask{1} << i)) continue;
    const Mask missing = (need_knight ? attacks[i].knight : attacks[i].bishop) & ~empty;
    if (missing != 0 && std::popcount(missing) <= spare &&
        Possible(empty | missing, limit, attacks, knights, bishops)) return true;
  }
  return false;
}

void EnumerateSubboards(int side, int knights, int bishops) {
  std::vector<std::vector<int>> coordinates;
  for (int mask = 0; mask < 1 << kSide; ++mask) {
    if (std::popcount(static_cast<unsigned>(mask)) != side) continue;
    std::vector<int> values;
    for (int i = 0; i < kSide; ++i) if (mask & (1 << i)) values.push_back(i);
    // On each axis, enumerate one representative under reflection.
    bool canonical = true;
    for (int i = 0; i < side; ++i) {
      const int opposite = kSide - 1 - values[side - 1 - i];
      if (values[i] == opposite) continue;
      canonical = values[i] < opposite;
      break;
    }
    if (canonical) coordinates.push_back(values);
  }
  // Deleting extra bishops preserves feasibility. The relaxed subboard must
  // therefore have room for these exact counts, before considering the rooks.
  const int empty_limit = side * side - knights - bishops;
  int projections = 0;
  int local = 0;
  int admissible = 0;
  for (int row_set = 0; row_set < static_cast<int>(coordinates.size()); ++row_set) {
    for (int col_set = 0; col_set <= row_set; ++col_set) {
      std::vector<std::pair<int, int>> cells;
      std::array<int, 2 * kSide - 1> down{};
      std::array<int, 2 * kSide - 1> up{};
      for (const int row : coordinates[row_set]) {
        for (const int col : coordinates[col_set]) {
          ++down[row + col];
          ++up[row - col + kSide - 1];
          cells.emplace_back(row, col);
        }
      }
      if (DiagonalCost(down, bishops) > empty_limit || DiagonalCost(up, bishops) > empty_limit) continue;
      ++projections;
      std::vector<Attacks> attacks(cells.size());
      Mask required_empty = 0;
      int possible_knights = 0;
      int possible_bishops = 0;
      for (int i = 0; i < static_cast<int>(cells.size()); ++i) {
        for (int j = 0; j < static_cast<int>(cells.size()); ++j) {
          if (i == j) continue;
          const int x = std::abs(cells[i].first - cells[j].first);
          const int y = std::abs(cells[i].second - cells[j].second);
          if (x == y) attacks[i].bishop |= Mask{1} << j;
          if (x * y == 2) attacks[i].knight |= Mask{1} << j;
        }
        const bool knight_ok = std::popcount(attacks[i].knight) <= empty_limit;
        const bool bishop_ok = std::popcount(attacks[i].bishop) <= empty_limit;
        possible_knights += knight_ok;
        possible_bishops += bishop_ok;
        if (!knight_ok && !bishop_ok) required_empty |= Mask{1} << i;
      }
      const int remaining_empty = empty_limit - std::popcount(required_empty);
      if (remaining_empty < 0 || possible_knights < knights || possible_bishops < bishops) continue;
      ++local;
      if (Possible(required_empty, empty_limit, attacks, knights, bishops)) {
        ++admissible;
        const auto mask = [](const std::vector<int>& set) {
          int mask = 0;
          for (const int value : set) mask |= 1 << value;
          return mask;
        };
        std::cout << "candidate " << side << ' ' << bishops << ' '
                  << mask(coordinates[row_set]) << ' '
                  << mask(coordinates[col_set]) << '\n';
      }
    }
  }
  std::cout << side << " knight=" << knights << " bishop=" << bishops
            << " diagonal_filter=" << projections << " local=" << local
            << " admissible=" << admissible << std::endl;
}

}  // namespace

int main() {
  EnumerateSubboards(5, 15, 9);
  EnumerateSubboards(5, 15, 10);
  EnumerateSubboards(6, 15, 16);
}
