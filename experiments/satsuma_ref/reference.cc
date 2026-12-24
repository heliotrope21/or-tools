#include "reference.h"

#include <algorithm>
#include <bit>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <limits>
#include <iostream>
#include <map>
#include <numeric>
#include <set>
#include <utility>
#include <vector>

#include "absl/log/check.h"
#include "dejavu.h"
#include "ortools/sat/cp_model_utils.h"

namespace operations_research::sat::satsuma_ref {
namespace {
using Key = std::vector<int64_t>;
using Perm = std::vector<int>;
using Clock = std::chrono::steady_clock;
constexpr int kMaxNodes = 400000;
constexpr int kMaxGenerators = 32;

bool Boolean(const IntegerVariableProto& v) {
  return v.domain_size() == 2 && v.domain(0) == 0 && v.domain(1) == 1;
}

// One vertex per variable, supported row and incidence. A separate incidence
// vertex preserves repeated terms, literal signs and the enforcement role.
struct Graph {
  std::map<Key, int> ids;
  std::vector<int> colors;
  std::vector<std::vector<int>> adj;
  int edges = 0;

  int Node(Key key) {
    const int id = adj.size();
    colors.push_back(ids.emplace(std::move(key), ids.size()).first->second);
    adj.emplace_back();
    return id;
  }
  void Link(int x, int y) {
    adj[x].push_back(y);
    adj[y].push_back(x);
    ++edges;
  }
  void Term(int row, int ref, int64_t weight, bool guard = false) {
    const int term = Node({2, guard, ref < 0, weight});
    Link(PositiveRef(ref), term);
    Link(row, term);
  }

  // Check the complete original colored graph, including isolated vertices.
  // Edges with two fixed endpoints are invariant. A bijection preserving
  // every edge also preserves nonedges. No hash equality is used as proof.
  bool Valid(int size, const int* p) const {
    if (size != adj.size()) return false;
    std::vector<bool> seen(size);
    for (int i = 0; i < size; ++i) {
      int j = p[i];
      if (j < 0 || j >= size || seen[j] || colors[i] != colors[j]) return false;
      seen[j] = true;
    }
    for (int i = 0; i < size; ++i) {
      if (p[i] == i) continue;
      const auto& out = adj[p[i]];
      for (int j : adj[i]) {
        if (!std::binary_search(out.begin(), out.end(), p[j])) return false;
      }
    }
    return true;
  }

  std::vector<Perm> Detect(int n, Stats& stats) {
    dejavu::static_graph graph(adj.size(), edges);
    for (int i = 0; i < adj.size(); ++i) {
      std::sort(adj[i].begin(), adj[i].end());
      graph.add_vertex(colors[i], adj[i].size());
    }
    for (int i = 0; i < adj.size(); ++i) {
      for (int j : adj[i]) if (i < j) graph.add_edge(i, j);
    }
    dejavu::solver solver;
    solver.set_print(false);
    solver.set_seed(1);
    solver.set_limit_budget(32);
    solver.set_limit_schreier_support(500000);
    std::vector<Perm> perms;
    dejavu_hook hook = [&](int size, const int* p, int count, const int* moved) {
      if (perms.size() == kMaxGenerators) {
        stats.limited = true;
        return;
      }
      if (std::none_of(moved, moved + count, [n](int v) { return v < n; })) return;
      CHECK(Valid(size, p));
      Perm candidate(p, p + n);
      if (std::find(perms.begin(), perms.end(), candidate) == perms.end()) {
        perms.push_back(std::move(candidate));
      }
    };
    solver.automorphisms(&graph, &hook);
    stats.limited |= solver.get_reached_limit();
    return perms;
  }
};

const BoolArgumentProto* Literals(const ConstraintProto& ct) {
  switch (ct.constraint_case()) {
    case ConstraintProto::kBoolOr: return &ct.bool_or();
    case ConstraintProto::kBoolAnd: return &ct.bool_and();
    case ConstraintProto::kBoolXor: return &ct.bool_xor();
    case ConstraintProto::kAtMostOne: return &ct.at_most_one();
    case ConstraintProto::kExactlyOne: return &ct.exactly_one();
    default: return nullptr;
  }
}

// Certificate for an unconditional positive Boolean AMO / covering row.
// A superset domain with gaps is also safe if its extrema imply the rule.
struct Evidence {
  std::vector<int> vars;
  bool amo = false, cover = false;
};

std::vector<Perm> Detect(const CpModelProto& m, Stats& stats,
                         std::vector<Evidence>& proof) {
  const int n = m.variables_size();
  if (n < 2 || n + int64_t{m.constraints_size()} > kMaxNodes) {
    stats.reason = "size";
    return {};
  }
  std::vector<int64_t> cost(n);
  std::vector<bool> seen(n), pin(n);
  auto set_cost = [&](int v, int64_t c) {
    if (v < 0 || v >= n || seen[v]) return false;
    seen[v] = true;
    cost[v] = c;
    return true;
  };
  stats.reason = "objective_guard";
  const auto& obj = m.objective();
  for (int i = 0; i < obj.vars_size(); ++i) {
    if (!set_cost(obj.vars(i), obj.coeffs(i))) return {};
  }
  const auto& fp = m.floating_point_objective();
  for (int i = 0; i < fp.vars_size(); ++i) {
    const double c = fp.coeffs(i);
    if (!std::isfinite(c) || !set_cost(fp.vars(i), std::bit_cast<int64_t>(c))) return {};
  }

  // Pin all references of unsupported constraints, including all interval
  // definitions. No interval id or unmodeled constraint is ever permuted.
  int64_t size = n;
  for (const auto& ct : m.constraints()) {
    const auto* lits = Literals(ct);
    if (!ct.has_linear() && !lits) {
      for (int v : UsedVariables(ct)) pin[v] = true;
      ++stats.skipped_rows;
      continue;
    }
    size += 1 + ct.enforcement_literal_size();
    size += lits ? lits->literals_size() : ct.linear().vars_size();
    if (size > kMaxNodes) {
      stats.reason = "size";
      return {};
    }
  }
  Graph g;
  for (int i = 0; i < n; ++i) {
    const auto& d = m.variables(i).domain();
    Key key{0, pin[i] ? i + 1 : 0, cost[i]};
    key.insert(key.end(), d.begin(), d.end());
    g.Node(std::move(key));
  }
  for (const auto& ct : m.constraints()) {
    const auto* lits = Literals(ct);
    if (!ct.has_linear() && !lits) continue;
    Key key{1, ct.constraint_case()};
    const auto& lin = ct.linear();
    key.insert(key.end(), lin.domain().begin(), lin.domain().end());
    const int row = g.Node(std::move(key));
    for (int lit : ct.enforcement_literal()) g.Term(row, lit, 1, true);
    Evidence e;
    bool eligible = ct.enforcement_literal().empty();
    if (lits) {
      e.amo = ct.has_at_most_one() || ct.has_exactly_one();
      e.cover = ct.has_bool_or() || ct.has_exactly_one();
      for (int lit : lits->literals()) {
        g.Term(row, lit, 1);
        eligible &= lit >= 0;
        e.vars.push_back(lit);
      }
    } else {
      if (!lin.domain().empty()) {
        e.amo = lin.domain(lin.domain_size() - 1) <= 1;
        e.cover = lin.domain(0) >= 1;
      }
      for (int i = 0; i < lin.vars_size(); ++i) {
        g.Term(row, lin.vars(i), lin.coeffs(i));
        eligible &= lin.vars(i) >= 0 && lin.coeffs(i) == 1;
        e.vars.push_back(lin.vars(i));
      }
    }
    if (eligible && (e.amo || e.cover) && e.vars.size() > 1 &&
        std::all_of(e.vars.begin(), e.vars.end(),
                    [&](int v) { return Boolean(m.variables(v)); })) {
      std::sort(e.vars.begin(), e.vars.end());
      if (std::adjacent_find(e.vars.begin(), e.vars.end()) == e.vars.end()) {
        proof.push_back(std::move(e));
      }
    }
  }
  for (int i = 0; i < n; ++i) {
    if (g.adj[i].empty()) {
      pin[i] = true;
      g.colors[i] = g.ids.size() + i;
    }
    stats.pinned += pin[i];
  }
  stats.nodes = g.adj.size();
  stats.reason = "no_generator";
  if (!g.edges || stats.pinned == n) return {};
  return g.Detect(n, stats);
}

// Use only one pivot. In a lex-maximal representative with pivot first,
// the pivot dominates every variable in its orbit. No independent choices
// across orbits are valid without updating the stabilizer.
int Fix(const std::vector<Perm>& perms, const std::vector<Evidence>& proof,
        CpModelProto& m, Stats& stats) {
  Perm parent(m.variables_size());
  std::iota(parent.begin(), parent.end(), 0);
  auto root = [&](int v) {
    while (parent[v] != v) {
      parent[v] = parent[parent[v]];
      v = parent[v];
    }
    return v;
  };
  for (const auto& p : perms) {
    for (int v = 0; v < p.size(); ++v) parent[root(v)] = root(p[v]);
  }
  int pivot = -1, score = 0;
  bool force_one = false;
  std::vector<int> zeros;
  for (const auto& e : proof) {
    std::map<int, std::vector<int>> by_orbit;
    for (int v : e.vars) by_orbit[root(v)].push_back(v);
    for (const auto& [_, vars] : by_orbit) {
      if (vars.size() < 2) continue;
      const bool one = e.cover && by_orbit.size() == 1;
      const int gain = one + (e.amo ? int(vars.size()) - 1 : 0);
      if (gain <= score) continue;
      score = gain;
      pivot = vars.front();
      force_one = one;
      zeros.clear();
      if (e.amo) zeros.assign(vars.begin() + 1, vars.end());
    }
  }
  if (force_one) m.add_constraints()->mutable_bool_or()->add_literals(pivot);
  for (int v : zeros) {
    m.add_constraints()->mutable_bool_or()->add_literals(NegatedRef(v));
  }
  stats.fixes = score;
  return pivot;
}

// Under the active prefix require x >= y. If a suffix remains, enforce
// (active && !next) => x > y. Thus equality forces continuation; after a
// strict win all later guards can be false. Only existential extension matters.
void Lex(const Perm& p, int pivot, CpModelProto& m, Stats& stats,
         const Options& options) {
  std::vector<int> prefix;
  if (pivot >= 0 && p[pivot] != pivot) prefix.push_back(pivot);
  for (int j = 0; j < p.size() && prefix.size() < options.depth; ++j) {
    const int i = options.reverse ? static_cast<int>(p.size()) - 1 - j : j;
    if (i != pivot && p[i] != i) prefix.push_back(i);
  }
  if (options.trace) {
    std::cerr << "Lex prefix";
    for (int x : prefix) {
      std::cerr << " " << x << ">" << p[x] << (Boolean(m.variables(x)) ? "B" : "I");
    }
    std::cerr << "\n";
  }
  int active = -1;
  for (int i = 0; i < prefix.size(); ++i) {
    const int x = prefix[i], y = p[x];
    const auto& domain = m.variables(x).domain();
    if (domain.Get(0) < -(int64_t{1} << 50) ||
        domain.Get(domain.size() - 1) > (int64_t{1} << 50)) break;
    if (i == 0) ++stats.lex;
    auto add = [&](int lb, int next) {
      auto* ct = m.add_constraints();
      if (active >= 0) ct->add_enforcement_literal(active);
      if (next >= 0) ct->add_enforcement_literal(NegatedRef(next));
      auto* lin = ct->mutable_linear();
      lin->add_vars(x);
      lin->add_vars(y);
      lin->add_coeffs(1);
      lin->add_coeffs(-1);
      lin->add_domain(lb);
      lin->add_domain(std::numeric_limits<int64_t>::max());
    };
    add(0, -1);
    if (i + 1 == prefix.size()) break;
    const int next = m.variables_size();
    auto* v = m.add_variables();
    v->add_domain(0);
    v->add_domain(1);
    ++stats.aux;
    add(1, next);
    active = next;
  }
}
// An edge is the first nontrivial comparison of a mixed involution.
// Orienting it by variable index makes the comparison graph acyclic.
struct Edge {
  int from, to, index;
};

int FirstMoved(const Perm& p) {
  int i = 0;
  while (i < p.size() && p[i] == i) ++i;
  return i;
}

// Conjugating one certified involution by another stays in the group.
// Rebuild only a tree with uniform support, and verify the intended leading
// comparisons before substituting anything. No inference from names or sizes.
bool Reorder(const std::vector<Edge>& edges, bool star, std::vector<Perm>& perms) {
  if (edges.empty()) return false;
  std::set<int> leaders;
  for (const auto& e : edges) {
    leaders.insert(e.from);
    leaders.insert(e.to);
  }
  if (leaders.size() != edges.size() + 1) return false;
  auto conjugate = [](const Perm& a, const Perm& b) {
    Perm c(a.size());
    for (int i = 0; i < a.size(); ++i) c[i] = a[b[a[i]]];
    return c;
  };
  const int root = *leaders.begin();
  std::map<int, Perm> spokes;
  while (spokes.size() < edges.size()) {
    const int prev = spokes.size();
    for (auto [u, v, k] : edges) {
      if (spokes.contains(v)) std::swap(u, v);
      if (v == root || spokes.contains(v)) continue;
      if (u == root) {
        spokes[v] = perms[k];
      } else if (spokes.contains(u)) {
        spokes[v] = conjugate(spokes.at(u), perms[k]);
      }
    }
    if (spokes.size() == prev) return false;
  }
  std::vector<Perm> ordered;
  int last = root;
  for (const auto& [v, spoke] : spokes) {
    const int u = star ? root : last;
    Perm p = u == root ? spoke : conjugate(spokes.at(u), spoke);
    if (FirstMoved(p) != u || p[u] != v) return false;
    ordered.push_back(std::move(p));
    last = v;
  }
  for (int i = 0; i < edges.size(); ++i) {
    perms[edges[i].index] = std::move(ordered[i]);
  }
  return true;
}

Stats Process(const CpModelProto& m, const SatParameters& params, bool fixing,
              bool lex, const Options& options, bool adaptive, CpModelProto& out) {
  Stats stats;
  if (!fixing && !lex) return stats;
  if (adaptive && (m.has_objective() || m.has_floating_point_objective())) {
    stats.reason = "optimization";
    return stats;
  }
  if (!m.assumptions().empty() || m.has_symmetry() || m.has_solution_hint() ||
      params.enumerate_all_solutions() || params.keep_all_feasible_solutions_in_presolve() ||
      params.keep_symmetry_in_presolve() || params.fill_tightened_domains_in_response() ||
      params.check_lrat_proof() || params.output_lrat_proof()) {
    stats.reason = "guard";
    return stats;
  }
  const int n = m.variables_size();
  if (adaptive) {
    if (n + int64_t{m.constraints_size()} > kMaxNodes) {
      stats.reason = "size";
      return stats;
    }
    int ints = 0, bools = 0;
    for (const auto& v : m.variables()) {
      if (Boolean(v)) ++bools;
      else if (v.domain(0) != v.domain(v.domain_size() - 1)) ++ints;
    }
    if (ints < 4 || bools < 4) {
      stats.reason = "not_mixed";
      return stats;
    }
  }
  const auto start = Clock::now();
  std::vector<Evidence> proof;
  auto perms = Detect(m, stats, proof);
  stats.detect_s = std::chrono::duration<double>(Clock::now() - start).count();
  stats.gens = perms.size();
  if (perms.empty()) return stats;
  stats.min_support = n;
  std::vector<bool> moved(n), block_moved(n), involution;
  std::vector<Edge> edges;
  bool uniform = true;
  int block_size = 0, block_ints = 0;
  for (int k = 0; k < perms.size(); ++k) {
    const auto& p = perms[k];
    bool swap = true;
    int support = 0, integers = 0, fixed = 0;
    const int first = FirstMoved(p);
    for (int i = first; i < n; ++i) {
      if (p[i] == i) continue;
      swap &= p[p[i]] == i;
      ++support;
      const auto& v = m.variables(i);
      const bool integer = !Boolean(v);
      integers += integer;
      fixed += v.domain(0) == v.domain(v.domain_size() - 1);
      if (!moved[i]) {
        ++stats.moved;
        stats.moved_integer += integer;
        moved[i] = true;
      }
    }
    stats.min_support = std::min(stats.min_support, support);
    stats.max_support = std::max(stats.max_support, support);
    stats.swaps += swap;
    involution.push_back(swap);
    if (swap && !fixed && integers >= 4 && support >= 2 * integers &&
        !Boolean(m.variables(first))) {
      if (!edges.empty()) uniform &= support == block_size && integers == block_ints;
      block_size = support;
      block_ints = integers;
      edges.push_back({first, p[first], k});
      for (int i = first; i < n; ++i) {
        if (p[i] == i || block_moved[i]) continue;
        block_moved[i] = true;
        ++stats.block_moved;
      }
    }
    if (options.trace) {
      std::cerr << "Generator support=" << support << " nonbool=" << integers
                << " involution=" << swap << "\n";
    }
  }
  stats.block_swaps = edges.size();
  std::stable_sort(edges.begin(), edges.end(),
            [](Edge a, Edge b) { return a.from < b.from; });
  std::map<int, int> length;
  for (auto [u, v, k] : edges) {
    length[v] = std::max(length[v], length[u] + 1);
    stats.chain = std::max(stats.chain, length[v]);
  }
  if (adaptive) {
    if (!uniform || edges.size() < 3 || 2 * stats.block_moved < n ||
        stats.limited || stats.swaps != stats.block_swaps ||
        2 * stats.block_moved != block_size * (stats.block_swaps + 1)) {
      stats.reason = "weak_blocks";
      return stats;
    }
    if (!Reorder(edges, false, perms)) {
      stats.reason = "no_chain";
      return stats;
    }
    // Use just adjacent exchanges and short prefixes of integer keys.
    // Skip if the reconstruction moved extra variables or introduces a
    // Boolean comparison. The checks govern expected benefit, not validity.
    for (const auto& edge : edges) {
      const auto& p = perms[edge.index];
      int count = 0;
      for (int i = 0; i < n; ++i) {
        if (p[i] == i) continue;
        const auto& v = m.variables(i);
        const int64_t limit = int64_t{1} << 50;
        if (!block_moved[i] || (count < options.depth &&
            (Boolean(v) || v.domain(0) < -limit ||
             v.domain(v.domain_size() - 1) > limit))) {
          stats.reason = "unsafe_key";
          return stats;
        }
        ++count;
      }
      if (count != block_size) {
        stats.reason = "not_block_swap";
        return stats;
      }
    }
    stats.reordered = true;
  } else if (options.order != "original") {
    CHECK(uniform && Reorder(edges, options.order == "star", perms));
    stats.reordered = true;
  }
  if (&out != &m) out = m;
  const int pivot = fixing ? Fix(perms, proof, out, stats) : -1;
  if (lex) {
    for (int i = 0; i < perms.size(); ++i) {
      if (!options.swaps_only || involution[i]) Lex(perms[i], pivot, out, stats, options);
    }
  }
  stats.reason = stats.lex || stats.fixes ? "applied" : "no_rule";
  return stats;
}
}  // namespace

Stats Apply(CpModelProto& m, const SatParameters& params, bool fixing, bool lex,
            Options options) {
  return Process(m, params, fixing, lex, options, false, m);
}

Stats Adaptive(const CpModelProto& input, const SatParameters& params,
               CpModelProto& output, bool trace) {
  Options options;
  options.trace = trace;
  options.depth = 3;
  options.swaps_only = true;
  return Process(input, params, false, true, options, true, output);
}
}  // namespace operations_research::sat::satsuma_ref
