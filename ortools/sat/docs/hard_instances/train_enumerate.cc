#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <unordered_map>

namespace {
// Fixed data certified against the MPS in train_verify_schedule.mzn.
// Time is in timetable units and each passenger unit is ten people.
constexpr int kTrains = 5;
constexpr int kStations = 3;
constexpr int kCapacity = 50;
constexpr std::array<int, kStations> kPassengerStart{0,6,14};
constexpr std::array<int, kStations> kPassengerEnd{48,56,64};
constexpr std::array<int, kStations> kDepFirst{8,16,24};

struct State {
  std::array<int, kStations> leave{};
  std::array<int, kStations> cutoff{};
  int cost = 0;
};

class Search {
 public:
  explicit Search(int cutoff) : cutoff_(cutoff) {}
  void Solve() {
    State start;
    start.cutoff = kPassengerStart;
    NextTrain(0, start);
  }
  std::uint64_t nodes() const { return nodes_; }
  int best() const { return cutoff_; }

 private:
  // Relax boarding times and station-specific demand. Fill the remaining
  // trains up to capacity in order of lower bounds on their completion times.
  int LoadLowerBound(int i, const State& state) {
    int passengers = 0;
    for (int j = 0; j < kStations; ++j) {
      passengers += kPassengerEnd[j] - state.cutoff[j];
    }
    if (passengers > (kTrains - i) * kCapacity) return cutoff_ + 1;
    int bound = state.cost;
    std::array<int, kStations> prev = state.leave;
    for (int train = i; passengers > 0; ++train) {
      int departure = train * 10;
      for (int j = 0; j < kStations; ++j) {
        departure = std::max({departure + 5, train * 10 + kDepFirst[j],
                              prev[j] + 2, state.cutoff[j]});
        prev[j] = departure;
      }
      const int load = std::min(passengers, kCapacity);
      bound += load * (departure + 5);
      passengers -= load;
    }
    return bound;
  }

  // The next train depends on the previous departures and passenger cutoffs.
  // A lower prefix cost dominates a higher one for an identical state.
  std::uint64_t Key(const State& state) {
    std::uint64_t result = 0;
    for (const int time : state.leave) result = (result << 12) | time;
    for (const int time : state.cutoff) result = (result << 7) | time;
    return result;
  }

  void NextTrain(int i, const State& previous) {
    ++nodes_;
    if (i == kTrains) {
      if (previous.cutoff == kPassengerEnd && previous.cost < cutoff_) {
        cutoff_ = previous.cost;
      }
      return;
    }
    if (LoadLowerBound(i, previous) >= cutoff_) return;
    auto [it, new_state] = seen_[i].try_emplace(Key(previous), previous.cost);
    if (!new_state) {
      if (it->second <= previous.cost) return;
      it->second = previous.cost;
    }
    State current = previous;
    VisitStation(i, 0, 0, 10 * i, previous, current);
  }

  void VisitStation(int i, int station, int load, int depart,
                    const State& previous, State& current) {
    if (station == kStations) {
      current.cost = previous.cost + load * (depart + 5);
      NextTrain(i + 1, current);
      return;
    }
    const int previous_cutoff = previous.cutoff[station];
    const int earliest_arrival = std::max(depart + 5, i > 0 ? previous.leave[station] + 2 : 0);
    const int passenger_end = kPassengerEnd[station];
    const int cap = std::min(passenger_end, previous_cutoff + kCapacity - load);
    const int rate = load <= 40 ? 5 : 2;
    const int first = i == kTrains - 1 ? passenger_end : previous_cutoff;
    for (int cutoff = first; cutoff <= cap; ++cutoff) {
      const int picked = cutoff - previous_cutoff;
      const int total = load + picked;
      const int next_depart = std::max({earliest_arrival + (picked + rate - 1) / rate,
                                        i * 10 + kDepFirst[station], cutoff});
      if (picked > 0 && cutoff < passenger_end && total < kCapacity
          && next_depart != cutoff) continue;
      current.cutoff[station] = cutoff;
      current.leave[station] = next_depart;
      VisitStation(i, station + 1, total, next_depart, previous, current);
    }
  }

  int cutoff_;
  std::uint64_t nodes_ = 0;
  std::array<std::unordered_map<std::uint64_t, int>, kTrains> seen_;
};
}  // namespace

int main(int argc, char** argv) {
  if (argc != 2) return 2;
  char* end = nullptr;
  const long threshold = std::strtol(argv[1], &end, 10);
  if (*end != '\0' || threshold <= 0 || threshold > 2850000 ||
      threshold % 10 != 0) {
    return 2;
  }
  Search search(static_cast<int>(threshold / 10));
  search.Solve();
  std::cout << "certified_lower = " << search.best() * 10 << ";\n";
  std::cerr << "Checked " << search.nodes() << " train prefixes\n";
}
