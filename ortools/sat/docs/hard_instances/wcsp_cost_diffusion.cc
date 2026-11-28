#include <algorithm>
#include <array>
#include <cctype>
#include <charconv>
#include <fstream>
#include <iostream>
#include <iterator>
#include <numeric>
#include <random>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
constexpr int kPositions = 12;
constexpr int kDomain = 198;
constexpr int kTop = 100000;
// Exact fixed-point arithmetic makes cost redistribution more precise.
constexpr int kScale = 64;
constexpr int kTopScaled = kTop * kScale;
using Assignment = std::array<int, kPositions>;
using Values = std::array<int, kDomain>;

std::size_t ValueStart(const std::string& model, const std::string& key) {
  const auto name = model.starts_with(key) ? 0 : model.find("\n" + key);
  if (name == std::string::npos) throw std::runtime_error("missing " + key);
  const auto equals = model.find('=', name + key.size());
  if (equals == std::string::npos) throw std::runtime_error("missing " + key);
  const auto start = model.find_first_not_of(" \r\n\t", equals + 1);
  if (start == std::string::npos) {
    throw std::runtime_error("missing value for " + key);
  }
  return start;
}

int ReadNumber(const char* start, const char* end, const char** next) {
  int number;
  const auto parsed = std::from_chars(start, end, number);
  if (parsed.ec != std::errc{} || number < 0) {
    throw std::runtime_error("expected a nonnegative integer");
  }
  *next = parsed.ptr;
  return number;
}

int ReadScalar(const std::string& model, const std::string& key) {
  const auto start = ValueStart(model, key);
  const char* next = nullptr;
  const int value = ReadNumber(model.data() + start, model.data() + model.size(), &next);
  if (next == model.data() + model.size() || *next != ';') {
    throw std::runtime_error("invalid scalar for " + key);
  }
  return value;
}

std::vector<int> ReadArray(const std::string& model, const std::string& key) {
  const auto first = ValueStart(model, key);
  const auto last = model.find(']', first);
  if (model[first] != '[' || last == std::string::npos) {
    throw std::runtime_error("invalid array for " + key);
  }
  const char* next = model.data() + first + 1;
  const char* end = model.data() + last;
  std::vector<int> result;
  while (next < end) {
    if (*next == ',' || std::isspace(static_cast<unsigned char>(*next))) {
      ++next;
      continue;
    }
    result.push_back(ReadNumber(next, end, &next));
  }
  return result;
}

struct PairCost {
  int first;
  int second;
  std::vector<int> table;
  PairCost(int x, int y) : first(x), second(y), table(kDomain * kDomain, -1) {}
  int& At(int x, int y) { return table[x * kDomain + y]; }
  int At(int x, int y) const { return table[x * kDomain + y]; }
};

class Model {
 public:
  explicit Model(const std::string& data) {
    for (auto& d : domains_) {
      d.resize(kDomain);
      std::iota(d.begin(), d.end(), 0);
    }
    for (auto& costs : unary_) costs.fill(-1);
    for (auto& row : edge_) row.fill(-1);
    const auto ux = ReadArray(data, "func1x");
    const auto uc = ReadArray(data, "costs1");
    const auto bx = ReadArray(data, "func2x");
    const auto by = ReadArray(data, "func2y");
    const auto bc = ReadArray(data, "costs2");
    const auto domains = ReadArray(data, "domains");
    const auto unary_counts = ReadArray(data, "num_tuples1");
    const auto pair_counts = ReadArray(data, "num_tuples2");
    const auto unary_offsets = ReadArray(data, "cum_tuples1");
    const auto pair_offsets = ReadArray(data, "cum_tuples2");
    if (ReadScalar(data, "top") != kTop ||
        ReadScalar(data, "num_variables") != kPositions ||
        domains != std::vector<int>(kPositions, kDomain) ||
        unary_counts != std::vector<int>(kPositions, kDomain) ||
        pair_counts != std::vector<int>(66, kDomain * kDomain) ||
        unary_offsets.size() != kPositions || pair_offsets.size() != 66 ||
        ux.size() != kPositions || uc.size() != kPositions * kDomain * 2 ||
        bx.size() != 66 || by.size() != bx.size() ||
        bc.size() != bx.size() * kDomain * kDomain * 3) {
      throw std::runtime_error("unexpected dimensions");
    }
    for (int i = 0; i < kPositions; ++i) {
      if (ux[i] < 1 || ux[i] > kPositions || unary_offsets[i] != i * kDomain) {
        throw std::runtime_error("invalid unary table");
      }
      auto& unary = unary_[ux[i] - 1];
      for (int j = 0; j < kDomain; ++j) {
        const int t = 2 * (i * kDomain + j);
        const int value = uc[t + 1];
        if (value >= kDomain || unary[value] >= 0 || uc[t] > kTop) {
          throw std::runtime_error("invalid unary tuple");
        }
        unary[value] = kScale * uc[t];
      }
    }
    for (int k = 0; k < static_cast<int>(bx.size()); ++k) {
      const int x = bx[k] - 1;
      const int y = by[k] - 1;
      if (x < 0 || x >= kPositions || y < 0 || y >= kPositions || x == y ||
          edge_[x][y] >= 0 || pair_offsets[k] != k * kDomain * kDomain) {
        throw std::runtime_error("invalid binary table");
      }
      pairs_.emplace_back(x, y);
      auto& pair = pairs_.back();
      for (int tuple = 0; tuple < kDomain * kDomain; ++tuple) {
        const int t = 3 * (k * kDomain * kDomain + tuple);
        const int first = bc[t + 1];
        const int second = bc[t + 2];
        if (first >= kDomain || second >= kDomain || bc[t] > kTop ||
            pair.At(first, second) >= 0) {
          throw std::runtime_error("invalid binary tuple");
        }
        pair.At(first, second) = kScale * bc[t];
      }
      edge_[pair.first][pair.second] = k;
      edge_[pair.second][pair.first] = k;
    }
    for (const auto& pair : pairs_) {
      if (std::find(pair.table.begin(), pair.table.end(), -1) != pair.table.end()) {
        throw std::runtime_error("incomplete table");
      }
    }
  }

  void Run(std::ostream& output, std::ostream& mapping) {
    output << "include \"table.mzn\";\n";
    Normalize();
    Diffuse(40);
    Improve(600);
    for (int round = 0; round < 15; ++round) {
      if (!Reduce()) break;
      Diffuse(16);
      Improve(60);
    }
    std::cerr << "lower bound: " << (offset_ + kScale - 1) / kScale << ", incumbent: " << incumbent_ / kScale << ", domains:";
    for (const auto& domain : domains_) std::cerr << ' ' << domain.size();
    std::cerr << '\n';
    if (!has_incumbent_) throw std::runtime_error("no incumbent under the original top");
    std::cerr << "Incumbent assignment:";
    for (int value : best_) std::cerr << ' ' << value;
    std::cerr << '\n';
    for (int i = 0; i < kPositions; ++i) {
      for (int value : domains_[i]) mapping << value << ' ';
      mapping << '\n';
      output << "var 1.." << domains_[i].size() << ": p" << i << ";\n";
      output << "array[1.." << domains_[i].size() << "] of int: unary" << i << " = [";
      for (int j = 0; j < static_cast<int>(domains_[i].size()); ++j) {
        output << (j ? "," : "") << unary_[i][domains_[i][j]];
      }
      output << "];\n";
    }
    int emitted = 0;
    int kept_total = 0;
    for (const auto& pair : pairs_) {
      const auto& x = domains_[pair.first];
      const auto& y = domains_[pair.second];
      std::vector<int> triples;
      for (int i = 0; i < static_cast<int>(x.size()); ++i) {
        for (int j = 0; j < static_cast<int>(y.size()); ++j) {
          const int a = x[i];
          const int b = y[j];
          // The sum covers the fixed variables, their pair, and each
          // remaining variable plus its interactions with those two.
          int lower = offset_ + unary_[pair.first][a] + unary_[pair.second][b] +
                      pair.At(a, b);
          for (int k = 0; k < kPositions && lower <= incumbent_; ++k) {
            if (k == pair.first || k == pair.second) continue;
            int min_cost = kTopScaled * kPositions;
            for (int c : domains_[k]) {
              min_cost = std::min(min_cost, unary_[k][c] + Cost(pair.first, a, k, c) +
                                            Cost(pair.second, b, k, c));
            }
            lower += min_cost;
          }
          if (lower <= incumbent_) {
            triples.insert(triples.end(), {i+1,j+1,pair.At(a, b)});
          }
        }
      }
      if (triples.empty()) throw std::runtime_error("empty pair table");
      kept_total += triples.size()/3;
      output << "array[1.." << triples.size()/3 << ",1..3] of int: pair" << emitted
             << " = array2d(1.." << triples.size()/3 << ",1..3,[";
      for (int i = 0; i < static_cast<int>(triples.size()); ++i) {
        output << (i ? "," : "") << triples[i];
      }
      output << "]);\n";
      output << "var 0.." << incumbent_-offset_ << ": c" << emitted << ";\n";
      output << "constraint table([p" << pair.first << ",p" << pair.second
             << ",c" << emitted << "],pair" << emitted << ");\n";
      ++emitted;
    }
    std::cerr << "Pair tuples retained: " << kept_total << '\n';
    output << "var " << (offset_ + kScale - 1) / kScale << ".." << incumbent_ / kScale
           << ": objective;\nconstraint " << kScale << "*objective = " << offset_;
    for (int i = 0; i < kPositions; ++i) output << "+unary" << i << "[p" << i << "]";
    for (int i = 0; i < emitted; ++i) output << "+c" << i;
    output << ";\nsolve :: warm_start([";
    for (int i = 0; i < kPositions; ++i) output << (i ? "," : "") << 'p' << i;
    output << "], [";
    for (int i = 0; i < kPositions; ++i) {
      const auto& domain = domains_[i];
      output << (i ? "," : "") << 1 + (std::find(domain.begin(), domain.end(), best_[i]) - domain.begin());
    }
    output << "]) minimize objective;\n";
  }

 private:
  int Cost(int i, int a, int j, int b) const {
    const auto& pair = pairs_[edge_[i][j]];
    return i == pair.first ? pair.At(a, b) : pair.At(b, a);
  }

  void Normalize() {
    // Move each binary row and column minimum to the matching unary score.
    for (auto& pair : pairs_) {
      const auto& x = domains_[pair.first];
      const auto& y = domains_[pair.second];
      for (int a : x) {
        int minimum = kTopScaled;
        for (int b : y) minimum = std::min(minimum, pair.At(a, b));
        unary_[pair.first][a] += minimum;
        for (int b : y) pair.At(a, b) -= minimum;
      }
      for (int b : y) {
        int minimum = kTopScaled;
        for (int a : x) minimum = std::min(minimum, pair.At(a, b));
        unary_[pair.second][b] += minimum;
        for (int a : x) pair.At(a, b) -= minimum;
      }
    }
    for (int i = 0; i < kPositions; ++i) {
      const auto& d = domains_[i];
      int minimum = unary_[i][d[0]];
      for (int a : d) minimum = std::min(minimum, unary_[i][a]);
      offset_ += minimum;
      for (int a : d) unary_[i][a] -= minimum;
    }
  }

  // Spread each value's unary cost and its incident row minima so all
  // those factors favor the same values. Every adjustment preserves scores.
  void Diffuse(int sweeps) {
    for (int sweep = 0; sweep < sweeps; ++sweep) {
      const int previous_offset = offset_;
      for (int i = 0; i < kPositions; ++i) {
        std::array<Values, kPositions> minima{};
        for (int j = 0; j < kPositions; ++j) {
          if (i == j) continue;
          for (int a : domains_[i]) {
            int minimum = kTopScaled * kPositions;
            for (int b : domains_[j]) minimum = std::min(minimum, Cost(i, a, j, b));
            minima[j][a] = minimum;
          }
        }
        for (int a : domains_[i]) {
          int total = unary_[i][a];
          for (int j = 0; j < kPositions; ++j) total += minima[j][a];
          const int average = total / kPositions;
          unary_[i][a] = total - (kPositions - 1) * average;
          for (int j = 0; j < kPositions; ++j) {
            if (i == j) continue;
            const int delta = average - minima[j][a];
            auto& pair = pairs_[edge_[i][j]];
            if (i == pair.first) {
              for (int b : domains_[j]) pair.At(a, b) += delta;
            } else {
              for (int b : domains_[j]) pair.At(b, a) += delta;
            }
          }
        }
      }
      for (int i = 0; i < kPositions; ++i) {
        int minimum = unary_[i][domains_[i].front()];
        for (int a : domains_[i]) minimum = std::min(minimum, unary_[i][a]);
        offset_ += minimum;
        for (int a : domains_[i]) unary_[i][a] -= minimum;
      }
      for (auto& pair : pairs_) {
        int minimum = kTopScaled * kPositions;
        for (int a : domains_[pair.first]) {
          for (int b : domains_[pair.second]) minimum = std::min(minimum, pair.At(a, b));
        }
        offset_ += minimum;
        for (int a : domains_[pair.first]) {
          for (int b : domains_[pair.second]) pair.At(a, b) -= minimum;
        }
      }
      if (offset_ == previous_offset && sweep > 10) break;
    }
  }

  bool Reduce() {
    bool changed = false;
    for (int i = 0; i < kPositions; ++i) {
      auto& domain = domains_[i];
      const auto last = std::remove_if(domain.begin(), domain.end(), [&](int a) {
        int bound = offset_ + unary_[i][a];
        for (int j = 0; j < kPositions && bound <= incumbent_; ++j) {
          if (i == j) continue;
          int minimum = kTopScaled * kPositions;
          for (int b : domains_[j]) minimum = std::min(minimum, unary_[j][b] + Cost(i, a, j, b));
          bound += minimum;
        }
        return bound > incumbent_;
      });
      changed |= last != domain.end();
      domain.erase(last, domain.end());
      if (domain.empty()) throw std::runtime_error("empty domain");
    }
    return changed;
  }

  void Improve(int attempts) {
    std::array<int, kPositions> order;
    std::iota(order.begin(), order.end(), 0);
    for (int attempt = 0; attempt < attempts; ++attempt) {
      Assignment state;
      for (int i = 0; i < kPositions; ++i) {
        const auto& domain = domains_[i];
        state[i] = domain[rng_() % domain.size()];
      }
      for (int iter = 0; iter < 30; ++iter) {
        std::shuffle(order.begin(), order.end(), rng_);
        bool changed = false;
        for (int i : order) {
          auto cost = [&](const int a) {
            int sum = unary_[i][a];
            for (int j = 0; j < kPositions; ++j) {
              if (i != j) sum += Cost(i, a, j, state[j]);
            }
            return sum;
          };
          int value = cost(state[i]);
          for (int a : domains_[i]) {
            const int candidate = cost(a);
            if (candidate < value) {
              state[i] = a;
              value = candidate;
              changed = true;
            }
          }
        }
        if (!changed) break;
      }
      int score = offset_;
      for (int i = 0; i < kPositions; ++i) score += unary_[i][state[i]];
      for (const auto& p : pairs_) score += p.At(state[p.first],state[p.second]);
      if (score < incumbent_ || (!has_incumbent_ && score == incumbent_)) {
        has_incumbent_ = true;
        incumbent_ = score;
        best_ = state;
        std::cerr << "incumbent " << incumbent_ / kScale << std::endl;
      }
    }
  }

  std::array<Values, kPositions> unary_{};
  std::array<std::vector<int>, kPositions> domains_;
  std::array<std::array<int, kPositions>, kPositions> edge_{};
  std::vector<PairCost> pairs_;
  std::mt19937 rng_{7};
  Assignment best_{};
  int offset_ = 0;
  int incumbent_ = (kTop - 1) * kScale;
  bool has_incumbent_ = false;
};
}  // namespace

int main(int argc, char** argv) {
  if (argc != 4) return 2;
  std::ifstream file(argv[1]);
  std::string data((std::istreambuf_iterator<char>(file)), {});
  std::ofstream output(argv[2]);
  std::ofstream mapping(argv[3]);
  if (!output || !mapping) return 2;
  Model model(data);
  model.Run(output, mapping);
}
