#include <algorithm>
#include <array>
#include <bit>
#include <cstdint>
#include <cstdlib>
#include <iostream>

namespace {
// Fixed chessboard_n9_1 data: weights (19, 7, 19, 15) and
// limits (5, 16, 0, 6) for knight, bishop, rook, queen.
constexpr int kSide = 9;
constexpr int kCells = kSide * kSide;
constexpr int kDiagonals = 2 * kSide - 1;
using Board = __uint128_t;
constexpr Board kAllCells = (Board{1} << kCells) - 1;
constexpr Board Cell(int index) { return Board{1} << index; }

int CellCount(Board cells) {
  return std::popcount(static_cast<std::uint64_t>(cells)) +
         std::popcount(static_cast<std::uint64_t>(cells >> 64));
}

int PopCell(Board& cells) {
  const auto low = static_cast<std::uint64_t>(cells);
  const int index = low != 0 ? std::countr_zero(low)
                            : 64 + std::countr_zero(static_cast<std::uint64_t>(cells >> 64));
  cells &= cells - 1;
  return index;
}

int Down(int index) { return index / kSide + index % kSide; }
int Up(int index) { return index / kSide - index % kSide + kSide - 1; }

class Search {
 public:
  Search() {
    for (int i = 0; i < kCells; ++i) {
      const int r = i / kSide;
      const int c = i % kSide;
      down_[Down(i)] |= Cell(i);
      up_[Up(i)] |= Cell(i);
      for (int j = 0; j < kCells; ++j) {
        const int dx = std::abs(r - j / kSide);
        const int dy = std::abs(c - j % kSide);
        if (dx == dy || !dx || !dy) queen_[i] |= Cell(j);
        if (dx * dy == 2) knight_[i] |= Cell(j);
      }
      for (int transform = 0; transform < 8; ++transform) {
        int rr = transform & 1 ? kSide - 1 - r : r;
        int cc = transform & 2 ? kSide - 1 - c : c;
        if (transform & 4) std::swap(rr, cc);
        symmetry_[transform][i] = rr * kSide + cc;
      }
    }
    for (int i = 0; i < kCells; ++i) {
      forbid_bishop_[i] = knight_[i] | down_[Down(i)] | up_[Up(i)];
    }
  }

  void Run() {
    for (num_queens_ = 6; num_queens_ >= 0; --num_queens_) {
      ChooseQueens(0, 0, kAllCells, kAllCells, 0);
      std::cerr << "Q=" << num_queens_ << " complete, qn=" << queen_nodes_
                << " kn=" << knight_nodes_ << " best=" << incumbent_ << std::endl;
    }
    std::cout << "certified_upper = " << incumbent_ << ";\n";
  }

 private:
  int CountBound(int knights) const {
    int diag = 0;
    while (diag * diag < knights) ++diag;
    int bishops = std::min(16, kDiagonals - diag - num_queens_);
    bishops = std::min(bishops, (kSide - num_queens_) * (kSide - num_queens_) - knights);
    return 19 * knights + 7 * bishops + 15 * num_queens_;
  }

  // Keep one representative of each queen placement under square symmetry.
  bool Canonical(Board queens) {
    for (int transform = 1; transform < 8; ++transform) {
      Board mirrored = 0;
      for (Board choices = queens; choices != 0;) {
        mirrored |= Cell(symmetry_[transform][PopCell(choices)]);
      }
      if (mirrored < queens) return false;
    }
    return true;
  }

  void ChooseQueens(int count, Board chosen, Board candidates, Board free, Board blocked_knights) {
    ++queen_nodes_;
    const int missing = num_queens_ - count;
    if (missing == 0) {
      if (!Canonical(chosen)) return;
      chosen_queens_ = chosen;
      ChooseKnights(0, 0, free & ~blocked_knights, free);
      return;
    }
    while (CellCount(candidates) >= missing) {
      const int pos = PopCell(candidates);
      ChooseQueens(count + 1, chosen | Cell(pos), candidates & ~queen_[pos],
                   free & ~queen_[pos], blocked_knights | knight_[pos]);
    }
  }

  bool Augment(int down, const std::array<int, kDiagonals>& edges,
               int& seen, std::array<int, kDiagonals>& matching) {
    int remaining = edges[down] & ~seen;
    while (remaining) {
      const int up = std::countr_zero(static_cast<unsigned>(remaining));
      const int bit = 1 << up;
      remaining ^= bit;
      if (seen & bit) continue;
      seen |= bit;
      if (matching[up] == -1 || Augment(matching[up], edges, seen, matching)) {
        matching[up] = down;
        return true;
      }
    }
    return false;
  }

  void Report(int value, Board knights, const std::array<int, kDiagonals>& matching, int bishops) {
    incumbent_ = value;
    std::cerr << "solution " << value << " Q=" << num_queens_
              << " N=" << CellCount(knights) << " B=" << bishops << " ";
    Board placed_bishops = 0;
    int remaining = bishops;
    for (int up = 0; up < kDiagonals && remaining > 0; ++up) {
      if (matching[up] < 0) continue;
      placed_bishops |= down_[matching[up]] & up_[up];
      --remaining;
    }
    for (int i = 0; i < kCells; ++i) {
      const char which = (chosen_queens_ & Cell(i)) ? 'Q' : (knights & Cell(i)) ? 'N' :
                         (placed_bishops & Cell(i)) ? 'B' : '.';
      std::cerr << which;
    }
    std::cerr << std::endl;
  }

  void ChooseKnights(int count, Board chosen, Board candidates, Board bishop_cells) {
    ++knight_nodes_;
    const int max_knights = std::min(5, count + CellCount(candidates));
    int composition_upper = 0;
    for (int k = count; k <= max_knights; ++k) {
      composition_upper = std::max(composition_upper, CountBound(k));
    }
    if (composition_upper <= incumbent_) return;

    // Diagonal intersections give a bipartite graph. More knights can only
    // remove edges, so its matching bound also applies to descendants.
    std::array<int, kDiagonals> edges{};
    int left = 0;
    int right = 0;
    for (Board bs = bishop_cells; bs;) {
      const int pos = PopCell(bs);
      edges[Down(pos)] |= 1 << Up(pos);
      left |= 1 << Down(pos);
      right |= 1 << Up(pos);
    }
    const int diagonal_upper = std::min({16, std::popcount(static_cast<unsigned>(left)),
                                             std::popcount(static_cast<unsigned>(right))});
    if (7 * diagonal_upper + 19 * max_knights + 15 * num_queens_ <= incumbent_) return;
    std::array<int, kDiagonals> matching;
    matching.fill(-1);
    int bishops = 0;
    for (int d = 0; d < kDiagonals && bishops < 16; ++d) {
      int seen = 0;
      bishops += Augment(d, edges, seen, matching);
    }
    if (7 * bishops + 19 * count + 15 * num_queens_ > incumbent_) {
      Report(7 * bishops + 19 * count + 15 * num_queens_, chosen, matching, bishops);
    }
    if (count == 5 || 7 * bishops + 19 * max_knights + 15 * num_queens_ <= incumbent_) return;
    while (candidates) {
      const int pos = PopCell(candidates);
      ChooseKnights(count + 1, chosen | Cell(pos), candidates & ~knight_[pos],
                    bishop_cells & ~forbid_bishop_[pos]);
    }
  }

  int incumbent_ = 199;
  int num_queens_ = 0;
  Board chosen_queens_ = 0;
  std::uint64_t queen_nodes_ = 0;
  std::uint64_t knight_nodes_ = 0;
  std::array<Board, kCells> queen_{}, knight_{}, forbid_bishop_{};
  std::array<Board, kDiagonals> down_{}, up_{};
  std::array<std::array<int, kCells>, 8> symmetry_{};
};
}  // namespace

int main() {
  Search search;
  search.Run();
}
