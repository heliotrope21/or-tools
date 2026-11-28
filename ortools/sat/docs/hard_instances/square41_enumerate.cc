#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <iostream>
#include <unordered_map>
#include <vector>

namespace {
constexpr int kSide = 41;
constexpr int kMaxTile = 37;
constexpr std::size_t kCacheLimit = 2'000'000;

struct Skyline {
  std::array<std::uint8_t, kSide> height{};
};
struct Key {
  std::array<std::uint64_t, 5> compressed{};
  bool operator==(const Key&) const = default;
};
struct Hash {
  std::size_t operator()(const Key& key) const {
    std::size_t result = 0;
    for (std::uint64_t word : key.compressed) {
      result ^= word + 0x9e3779b97f4a7c15ULL + (result << 6) + (result >> 2);
    }
    return result;
  }
};
struct Tile {
  int row;
  int col;
  int width;
};

class Search {
 public:
  explicit Search(int incumbent) : incumbent_(incumbent) {}
  void Run() {
    Skyline board;
    // Rotate or reflect a minimum corner tile to the first position.
    // Two corners on the same side sum to at most the board length.
    for (initial_ = kSide / 2; initial_ >= 1; --initial_) {
      std::fill_n(board.height.begin(), initial_, initial_);
      tiles_.push_back({0, 0, initial_});
      SearchAt(board, kSide * kSide - initial_ * initial_);
      tiles_.clear();
      cache_.clear();
      std::fill_n(board.height.begin(), initial_, 0);
      std::cout << "first corner " << initial_ << " complete, nodes " << nodes_ << std::endl;
    }
    std::cout << "certified lower bound " << incumbent_ << std::endl;
  }

 private:
  int MinimumTilesForFrontier(const Skyline& state, int cutoff) const {
    // A tile covering an exposed cell starts at that cell's height.
    // Two runs at the same height can share a tile only when everything
    // between is no higher than that height.
    std::array<int, kSide> required_height{};
    for (int h : state.height) {
      if (h < kSide) required_height[h] = 1;
    }
    int bound = 0;
    for (int h = 0; h < kSide; ++h) {
      if (!required_height[h]) continue;
      int exposed = 0;
      for (const int other : state.height) {
        if (other == h) ++exposed;
        if (other > h) {
          bound += (exposed + kSide - h - 1) / (kSide - h);
          exposed = 0;
        }
      }
      bound += (exposed + kSide - h - 1) / (kSide - h);
      if (bound > cutoff) return bound;
    }
    return bound;
  }

  Key Pack(const Skyline& state) const {
    const bool reverse = std::lexicographical_compare(
        state.height.rbegin(), state.height.rend(), state.height.begin(), state.height.end());
    Key key;
    for (int i = 0; i < kSide; ++i) {
      const auto height = state.height[reverse ? kSide - i - 1 : i];
      key.compressed[i / 9] |= std::uint64_t{height} << (7 * (i % 9));
    }
    return key;
  }

  void SearchAt(Skyline& state, int remaining) {
    ++nodes_;
    if (remaining == 0) {
      const int count = static_cast<int>(tiles_.size());
      if (count >= incumbent_) return;
      incumbent_ = count;
      std::cout << "solution " << incumbent_ << " after " << nodes_ << " nodes";
      for (const Tile tile : tiles_) {
        std::cout << " (" << tile.row << ',' << tile.col << ',' << tile.width << ')';
      }
      std::cout << std::endl;
      return;
    }
    const int left = incumbent_ - 1 - static_cast<int>(tiles_.size());
    if (left <= 0) return;
    const auto minimum = std::min_element(state.height.begin(), state.height.end());
    // The first unfilled cell in row-major order must be the upper-left
    // corner of its tile.
    const int col = static_cast<int>(minimum - state.height.begin());
    const int row = *minimum;
    const int max_side = std::min(kMaxTile, kSide - row);
    if (remaining > left * max_side * max_side) return;
    if (MinimumTilesForFrontier(state, left) > left) return;

    const auto key = Pack(state);
    const auto old = cache_.find(key);
    if (old != cache_.end()) {
      if (old->second >= left) return;
      old->second = left;
    } else if (cache_.size() < kCacheLimit) {
      cache_.emplace(key, left);
    }
    int extent = 0;
    while (extent < max_side && col + extent < kSide && state.height[col + extent] == row) ++extent;
    for (int width = extent; width >= 1; --width) {
      if ((row == 0 || row + width == kSide) &&
          (col == 0 || col + width == kSide)) {
        if (width < initial_) continue;
      }
      std::fill_n(state.height.begin() + col, width, row + width);
      tiles_.push_back({row, col, width});
      SearchAt(state, remaining - width * width);
      tiles_.pop_back();
      std::fill_n(state.height.begin() + col, width, row);
    }
  }

  int incumbent_;
  int initial_ = 0;
  std::uint64_t nodes_ = 0;
  std::vector<Tile> tiles_;
  std::unordered_map<Key, int, Hash> cache_;
};
}  // namespace

int main() {
  Search search(16);
  search.Run();
}
