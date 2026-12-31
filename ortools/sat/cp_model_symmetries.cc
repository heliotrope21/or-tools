// Copyright 2010-2025 Google LLC
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

#include "ortools/sat/cp_model_symmetries.h"

#include <stddef.h>

#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <functional>
#include <memory>
#include <string>
#include <utility>
#include <vector>

#include "absl/algorithm/container.h"
#include "absl/container/btree_map.h"
#include "absl/container/flat_hash_map.h"
#include "absl/container/flat_hash_set.h"
#include "absl/log/check.h"
#include "absl/log/log.h"
#include "absl/status/status.h"
#include "absl/strings/str_cat.h"
#include "absl/strings/str_join.h"
#include "absl/types/span.h"
#include "google/protobuf/message.h"
#include "ortools/algorithms/binary_search.h"
#include "ortools/algorithms/find_graph_symmetries.h"
#include "ortools/algorithms/sparse_permutation.h"
#include "ortools/base/hash.h"
#include "ortools/base/log_severity.h"
#include "ortools/base/types.h"
#include "ortools/graph/graph.h"
#include "ortools/sat/cp_model.pb.h"
#include "ortools/sat/cp_model_checker.h"
#include "ortools/sat/cp_model_mapping.h"
#include "ortools/sat/cp_model_utils.h"
#include "ortools/sat/model.h"
#include "ortools/sat/presolve_context.h"
#include "ortools/sat/sat_assignment.h"
#include "ortools/sat/sat_literal.h"
#include "ortools/sat/sat_parameters.pb.h"
#include "ortools/sat/sat_solver.h"
#include "ortools/sat/sat_status.h"
#include "ortools/sat/solution_crush.h"
#include "ortools/sat/symmetry_util.h"
#include "ortools/util/affine_relation.h"
#include "ortools/util/logging.h"
#include "ortools/util/saturated_arithmetic.h"
#include "ortools/util/sorted_interval_list.h"
#include "ortools/util/time_limit.h"

namespace operations_research {
namespace sat {

namespace {
struct VectorHash {
  std::size_t operator()(absl::Span<const int64_t> values) const {
    size_t hash = 0;
    for (const int64_t value : values) {
      hash = util_hash::Hash(value, hash);
    }
    return hash;
  }
};

struct NodeExprCompare {
  bool operator()(const LinearExpressionProto& a,
                  const LinearExpressionProto& b) const {
    if (a.offset() != b.offset()) return a.offset() < b.offset();
    if (a.vars_size() != b.vars_size()) return a.vars_size() < b.vars_size();
    for (int i = 0; i < a.vars_size(); ++i) {
      if (a.vars(i) != b.vars(i)) return a.vars(i) < b.vars(i);
      if (a.coeffs(i) != b.coeffs(i)) return a.coeffs(i) < b.coeffs(i);
    }
    return false;
  }
};

// A simple class to generate equivalence class numbers for
// GenerateGraphForSymmetryDetection().
class IdGenerator {
 public:
  IdGenerator() = default;

  // If the color was never seen before, then generate a new id, otherwise
  // return the previously generated id.
  int GetId(const std::vector<int64_t>& color) {
    // Do not use try_emplace. It breaks with gcc13 on or-tools.
    return id_map_.insert({color, id_map_.size()}).first->second;
  }

  int NextFreeId() const { return id_map_.size(); }

 private:
  absl::flat_hash_map<std::vector<int64_t>, int, VectorHash> id_map_;
};

// Appends values in `repeated_field` to `vector`.
//
// We use a template as proto int64_t != C++ int64_t in open source.
template <typename FieldInt64Type>
void Append(
    const google::protobuf::RepeatedField<FieldInt64Type>& repeated_field,
    std::vector<int64_t>* vector) {
  CHECK(vector != nullptr);
  for (const FieldInt64Type value : repeated_field) {
    vector->push_back(value);
  }
}

bool IsIntervalFixedSize(const IntervalConstraintProto& interval) {
  if (!interval.size().vars().empty()) {
    return false;
  }
  if (interval.start().vars().size() != interval.end().vars().size()) {
    return false;
  }
  for (int i = 0; i < interval.start().vars().size(); ++i) {
    if (interval.start().coeffs(i) != interval.end().coeffs(i)) {
      return false;
    }
    if (interval.start().vars(i) != interval.end().vars(i)) {
      return false;
    }
  }
  if (interval.end().offset() !=
      interval.start().offset() + interval.size().offset()) {
    return false;
  }
  return true;
}

// Returns a graph whose automorphisms can be mapped back to the symmetries of
// the model described in the given CpModelProto.
//
// Any permutation of the graph that respects the initial_equivalence_classes
// output can be mapped to a symmetry of the given problem simply by taking its
// restriction on the first num_variables nodes and interpreting its index as a
// variable index. In a sense, a node with a low enough index #i is in
// one-to-one correspondence with the variable #i (using the index
// representation of variables).
//
// The format of the initial_equivalence_classes is the same as the one
// described in GraphSymmetryFinder::FindSymmetries(). The classes must be dense
// in [0, num_classes) and any symmetry will only map nodes with the same class
// between each other.
//
// We abort and return nullptr as soon as the graph dimensions are bigger than
// both max_num_nodes and max_num_arcs.
template <typename Graph>
std::unique_ptr<Graph> GenerateGraphForSymmetryDetection(
    const CpModelProto& problem, std::vector<int>* initial_equivalence_classes,
    int64_t max_num_nodes, int64_t max_num_arcs, SolverLogger* logger) {
  CHECK(initial_equivalence_classes != nullptr);

  const int num_variables = problem.variables_size();
  typename Graph::Builder builder;
  std::vector<std::pair<int, int>> all_arcs;

  // Each node will be created with a given color. Two nodes of different colors
  // can never be sent into one another by a symmetry. The first element of
  // the color vector will always be the NodeType.
  //
  // TODO(user): Using a full int64_t for storing 3 values is not great. We
  // can optimize this at the price of a bit more code.
  enum NodeType {
    VARIABLE_NODE,
    VAR_COEFFICIENT_NODE,
    CONSTRAINT_NODE,
    VAR_LIN_EXPR_NODE,
    DOMAIN_NODE,
    MULTI_ARC_NODE,
  };
  IdGenerator color_id_generator;
  initial_equivalence_classes->clear();
  auto new_node_from_id = [&initial_equivalence_classes,
                           &builder](int color_id) {
    // Since we add nodes one by one, initial_equivalence_classes->size() gives
    // the number of nodes at any point, which we use as the next node index.
    const int node = initial_equivalence_classes->size();
    initial_equivalence_classes->push_back(color_id);

    // In some corner cases, we create a node but never use it. We still
    // want it to be there.
    builder.AddNode(node);
    return node;
  };
  auto new_node = [&new_node_from_id,
                   &color_id_generator](const std::vector<int64_t>& color) {
    return new_node_from_id(color_id_generator.GetId(color));
  };
  // For two variables to be in the same equivalence class, they need to have
  // the same objective coefficient, and the same possible bounds.
  //
  // TODO(user): We could ignore the objective coefficients, and just make sure
  // that when we break symmetry amongst variables, we choose the possibility
  // with the smallest cost?
  std::vector<int64_t> objective_by_var(num_variables, 0);
  for (int i = 0; i < problem.objective().vars_size(); ++i) {
    const int ref = problem.objective().vars(i);
    const int var = PositiveRef(ref);
    const int64_t coeff = problem.objective().coeffs(i);
    objective_by_var[var] = RefIsPositive(ref) ? coeff : -coeff;
  }

  // Create one node for each variable. Note that the code relies on the fact
  // that the index of a VARIABLE_NODE type is the same as the variable index.
  std::vector<int64_t> tmp_color;
  for (int v = 0; v < num_variables; ++v) {
    tmp_color = {VARIABLE_NODE, objective_by_var[v]};
    Append(problem.variables(v).domain(), &tmp_color);
    CHECK_EQ(v, new_node(tmp_color));
  }

  const int color_id_for_coeff_one =
      color_id_generator.GetId({VAR_COEFFICIENT_NODE, 1});
  const int color_id_for_coeff_minus_one =
      color_id_generator.GetId({VAR_COEFFICIENT_NODE, -1});

  // We will lazily create "coefficient nodes" that correspond to a variable
  // with a given coefficient.
  absl::flat_hash_map<std::pair<int64_t, int64_t>, int> coefficient_nodes;
  auto get_coefficient_node =
      [&new_node_from_id, &tmp_color, &coefficient_nodes, &color_id_generator,
       &all_arcs, color_id_for_coeff_minus_one](int var, int64_t coeff) {
        const int var_node = var;
        DCHECK(RefIsPositive(var));

        // For a coefficient of one, which is the most common, we can optimize
        // the size of the graph by omitting the coefficient node altogether and
        // using directly the var_node in this case.
        if (coeff == 1) return var_node;

        const auto insert =
            coefficient_nodes.insert({std::make_pair(var, coeff), 0});
        if (!insert.second) return insert.first->second;

        int color_id;
        // Because -1 is really common (also used for negated literal), we have
        // a fast path for it.
        if (coeff == -1) {
          color_id = color_id_for_coeff_minus_one;
        } else {
          tmp_color = {VAR_COEFFICIENT_NODE, coeff};
          color_id = color_id_generator.GetId(tmp_color);
        }
        const int secondary_node = new_node_from_id(color_id);
        all_arcs.emplace_back(var_node, secondary_node);
        insert.first->second = secondary_node;
        return secondary_node;
      };

  // For a literal we use the same as a coefficient 1 or -1. We can do that
  // because literal and (var, coefficient) never appear together in the same
  // constraint.
  auto get_literal_node = [&get_coefficient_node](int ref) {
    return get_coefficient_node(PositiveRef(ref), RefIsPositive(ref) ? 1 : -1);
  };

  // Because the implications can be numerous, we encode them without
  // constraints node by using an arc from the lhs to the rhs. Note that we also
  // always add the other direction. We use a set to remove duplicates both for
  // efficiency and to not artificially break symmetries by using multi-arcs.
  //
  // Tricky: We cannot use the base variable node here to avoid situation like
  // both a variable a and b having the same children (not(a), not(b)) in the
  // graph. Because if that happens, we can permute a and b without permuting
  // their associated not(a) and not(b) node! To be sure this cannot happen, a
  // variable node cannot have as children a VAR_COEFFICIENT_NODE from another
  // node. This makes sure that any permutation that touches a variable, must
  // permute its coefficient nodes accordingly.
  absl::flat_hash_set<std::pair<int, int>> implications;
  auto get_implication_node = [&new_node_from_id, &all_arcs, &coefficient_nodes,
                               color_id_for_coeff_one,
                               color_id_for_coeff_minus_one](int ref) {
    const int var = PositiveRef(ref);
    const int64_t coeff = RefIsPositive(ref) ? 1 : -1;
    const auto insert =
        coefficient_nodes.insert({std::make_pair(var, coeff), 0});
    if (!insert.second) return insert.first->second;
    const int secondary_node = new_node_from_id(
        coeff == 1 ? color_id_for_coeff_one : color_id_for_coeff_minus_one);
    all_arcs.emplace_back(var, secondary_node);
    insert.first->second = secondary_node;
    return secondary_node;
  };
  auto add_implication = [&get_implication_node, &all_arcs, &implications](
                             int ref_a, int ref_b) {
    const auto insert = implications.insert({ref_a, ref_b});
    if (!insert.second) return;
    all_arcs.emplace_back(get_implication_node(ref_a),
                          get_implication_node(ref_b));

    // Always add the other side.
    implications.insert({NegatedRef(ref_b), NegatedRef(ref_a)});
    all_arcs.emplace_back(get_implication_node(NegatedRef(ref_b)),
                          get_implication_node(NegatedRef(ref_a)));
  };

  auto make_linear_expr_node = [&new_node, &all_arcs, &get_coefficient_node](
                                   const LinearExpressionProto& expr,
                                   const std::vector<int64_t>& color) {
    std::vector<int64_t> local_color = color;
    local_color.push_back(expr.offset());
    const int local_node = new_node(local_color);

    for (int i = 0; i < expr.vars().size(); ++i) {
      const int ref = expr.vars(i);
      const int var_node = PositiveRef(ref);
      const int64_t coeff =
          RefIsPositive(ref) ? expr.coeffs(i) : -expr.coeffs(i);
      all_arcs.emplace_back(get_coefficient_node(var_node, coeff), local_node);
    }
    return local_node;
  };

  absl::btree_map<LinearExpressionProto, int, NodeExprCompare> expr_nodes;
  auto shared_linear_expr_node =
      [&make_linear_expr_node, &expr_nodes](const LinearExpressionProto& expr) {
        const auto [it, inserted] = expr_nodes.insert({expr, 0});
        if (inserted) {
          const std::vector<int64_t> local_color = {VAR_LIN_EXPR_NODE,
                                                    expr.offset()};
          it->second = make_linear_expr_node(expr, local_color);
        }
        return it->second;
      };

  // We need to keep track of this for scheduling constraints.
  absl::flat_hash_map<int, int> interval_constraint_index_to_node;

  // Add constraints to the graph.
  for (int constraint_index = 0; constraint_index < problem.constraints_size();
       ++constraint_index) {
    if (all_arcs.size() > max_num_arcs &&
        initial_equivalence_classes->size() > max_num_nodes) {
      SOLVER_LOG(logger, "[Symmetry] Graph too large, too many arcs (> ",
                 FormatCounter(max_num_arcs), ") and too many nodes (> ",
                 FormatCounter(max_num_nodes),
                 "). Skipping. You can use "
                 "symmetry_level:3 or more to force it.");
      return nullptr;
    }
    const ConstraintProto& constraint = problem.constraints(constraint_index);
    const int constraint_node = initial_equivalence_classes->size();
    std::vector<int64_t> color = {CONSTRAINT_NODE,
                                  constraint.constraint_case()};

    auto add_unordered_linear_argument_node =
        [&make_linear_expr_node, &all_arcs, &shared_linear_expr_node,
         constraint_node](const LinearArgumentProto& linear_argument,
                          const std::vector<int64_t>& color) {
          const int target_node =
              make_linear_expr_node(linear_argument.target(), color);
          CHECK_EQ(constraint_node, target_node);

          for (int i = 0; i < linear_argument.exprs_size(); ++i) {
            const LinearExpressionProto& expr = linear_argument.exprs(i);
            all_arcs.emplace_back(shared_linear_expr_node(expr), target_node);
          }
        };

    auto add_ordered_linear_argument2_node =
        [&make_linear_expr_node, &all_arcs, &shared_linear_expr_node,
         constraint_node](const LinearArgumentProto& linear_argument2,
                          const std::vector<int64_t>& color) {
          const int target_node =
              make_linear_expr_node(linear_argument2.target(), color);
          CHECK_EQ(constraint_node, target_node);
          CHECK_EQ(linear_argument2.exprs_size(), 2);
          {
            const LinearExpressionProto& expr = linear_argument2.exprs(0);
            all_arcs.emplace_back(shared_linear_expr_node(expr), target_node);
          }
          {
            const LinearExpressionProto& expr = linear_argument2.exprs(1);
            all_arcs.emplace_back(target_node, shared_linear_expr_node(expr));
          }
        };

    switch (constraint.constraint_case()) {
      case ConstraintProto::CONSTRAINT_NOT_SET:
        // TODO(user): We continue for the corner case of a constraint not set
        // with enforcement literal. We should probably clear this constraint
        // before reaching here.
        continue;
      case ConstraintProto::kLinear: {
        // Special case for positive only constraint (quite common).
        bool only_positive_coefficients = true;
        for (int i = 0; i < constraint.linear().vars_size(); ++i) {
          const int64_t coeff = constraint.linear().coeffs(i);
          if (coeff < 0) {
            only_positive_coefficients = false;
            break;
          }
        }

        // We want to consider both constraint and -constraint from a symmetry
        // perspective. Note that this cannot be reached by canonicalization
        // alone. For instance, if we have X - Y == 0 and A - B == 0, maybe
        // (X,B) (Y,A) is a symmetry.
        //
        // In order to detect such symmetries, our encoding uses one
        // constraint node, a positive coefficient node (of color that depends
        // on the constraint rhs) and a negative coefficient node (of color that
        // depends on -rhs). All terms are linked to one of these nodes
        // according to their sign, and only use the magnitude of the
        // coefficient since the sign is encoded by the connection.
        int positive_node, negative_node;
        if (only_positive_coefficients) {
          // We use no extra node in this case. Just a single constraint node.
          Append(constraint.linear().domain(), &color);
          CHECK_EQ(constraint_node, new_node(color));
          positive_node = constraint_node;
          negative_node = constraint_node;  // not used.
        } else {
          // We use two extra nodes here.
          CHECK_EQ(constraint_node, new_node(color));
          const Domain domain = ReadDomainFromProto(constraint.linear());

          color = {DOMAIN_NODE};
          for (const int64_t value : domain.FlattenedIntervals()) {
            color.push_back(value);
          }
          positive_node = new_node(color);
          all_arcs.emplace_back(positive_node, constraint_node);

          color = {DOMAIN_NODE};
          for (const int64_t value : domain.Negation().FlattenedIntervals()) {
            color.push_back(value);
          }
          negative_node = new_node(color);
          all_arcs.emplace_back(negative_node, constraint_node);
        }

        // TODO(user): We can use the same trick as for the implications to
        // encode relations of the form coeff * var_a <= coeff * var_b without
        // creating a constraint node by directly adding an arc between the two
        // var coefficient nodes. And encoding both the relation and its
        // negation.
        for (int i = 0; i < constraint.linear().vars_size(); ++i) {
          const int variable_node = constraint.linear().vars(i);
          const int64_t coeff = constraint.linear().coeffs(i);
          if (coeff > 0) {
            all_arcs.emplace_back(get_coefficient_node(variable_node, coeff),
                                  positive_node);
          } else {
            DCHECK_LT(coeff, 0);
            DCHECK(!only_positive_coefficients);
            all_arcs.emplace_back(get_coefficient_node(variable_node, -coeff),
                                  negative_node);
          }
        }
        break;
      }
      case ConstraintProto::kAllDiff: {
        CHECK_EQ(constraint_node, new_node(color));
        for (const LinearExpressionProto& expr :
             constraint.all_diff().exprs()) {
          all_arcs.emplace_back(shared_linear_expr_node(expr), constraint_node);
        }
        break;
      }
      case ConstraintProto::kBoolOr: {
        CHECK_EQ(constraint_node, new_node(color));
        for (const int ref : constraint.bool_or().literals()) {
          all_arcs.emplace_back(get_literal_node(ref), constraint_node);
        }
        break;
      }
      case ConstraintProto::kAtMostOne: {
        if (constraint.at_most_one().literals().size() == 2 &&
            constraint.enforcement_literal().empty()) {
          // Treat it as an implication to avoid creating a node.
          add_implication(constraint.at_most_one().literals(0),
                          NegatedRef(constraint.at_most_one().literals(1)));
          break;
        }

        CHECK_EQ(constraint_node, new_node(color));
        for (const int ref : constraint.at_most_one().literals()) {
          all_arcs.emplace_back(get_literal_node(ref), constraint_node);
        }
        break;
      }
      case ConstraintProto::kExactlyOne: {
        CHECK_EQ(constraint_node, new_node(color));
        for (const int ref : constraint.exactly_one().literals()) {
          all_arcs.emplace_back(get_literal_node(ref), constraint_node);
        }
        break;
      }
      case ConstraintProto::kBoolXor: {
        CHECK_EQ(constraint_node, new_node(color));
        for (const int ref : constraint.bool_xor().literals()) {
          all_arcs.emplace_back(get_literal_node(ref), constraint_node);
        }
        break;
      }
      case ConstraintProto::kBoolAnd: {
        if (constraint.enforcement_literal_size() > 1) {
          CHECK_EQ(constraint_node, new_node(color));
          for (const int ref : constraint.bool_and().literals()) {
            all_arcs.emplace_back(get_literal_node(ref), constraint_node);
          }
          break;
        }

        CHECK_EQ(constraint.enforcement_literal_size(), 1);
        const int ref_a = constraint.enforcement_literal(0);
        for (const int ref_b : constraint.bool_and().literals()) {
          add_implication(ref_a, ref_b);
        }
        break;
      }
      case ConstraintProto::kLinMax:
        add_unordered_linear_argument_node(constraint.lin_max(), color);
        break;
      case ConstraintProto::kIntProd:
        add_unordered_linear_argument_node(constraint.int_prod(), color);
        break;
      case ConstraintProto::kIntDiv:
        add_ordered_linear_argument2_node(constraint.int_div(), color);
        break;
      case ConstraintProto::kIntMod:
        add_ordered_linear_argument2_node(constraint.int_mod(), color);
        break;
      case ConstraintProto::kInterval: {
        static constexpr int kFixedIntervalColor = 0;
        static constexpr int kNonFixedIntervalColor = 1;
        if (IsIntervalFixedSize(constraint.interval())) {
          std::vector<int64_t> local_color = color;
          local_color.push_back(kFixedIntervalColor);
          local_color.push_back(constraint.interval().size().offset());
          const int full_node =
              make_linear_expr_node(constraint.interval().start(), local_color);
          CHECK_EQ(full_node, constraint_node);
        } else {
          // We create 3 constraint nodes (for start, size and end) including
          // the offset. We connect these to their terms like for a linear
          // constraint.
          std::vector<int64_t> local_color = color;
          local_color.push_back(kNonFixedIntervalColor);

          local_color.push_back(0);
          const int start_node =
              make_linear_expr_node(constraint.interval().start(), local_color);
          local_color.pop_back();
          CHECK_EQ(start_node, constraint_node);

          // We can use a shared node for one of the three. Let's use the size
          // since it has the most chance of being reused.
          const int size_node =
              shared_linear_expr_node(constraint.interval().size());

          local_color.push_back(1);
          const int end_node =
              make_linear_expr_node(constraint.interval().end(), local_color);
          local_color.pop_back();

          // Make sure that if one node is mapped to another one, its other two
          // components are the same.
          all_arcs.emplace_back(start_node, end_node);
          all_arcs.emplace_back(end_node, size_node);
        }
        interval_constraint_index_to_node[constraint_index] = constraint_node;
        break;
      }
      case ConstraintProto::kNoOverlap: {
        // NOTE(user): This requires that intervals appear before they are used.
        // We currently enforce this at validation, otherwise we need two passes
        // here and in a bunch of other places.
        CHECK_EQ(constraint_node, new_node(color));
        for (const int interval : constraint.no_overlap().intervals()) {
          all_arcs.emplace_back(interval_constraint_index_to_node.at(interval),
                                constraint_node);
        }
        break;
      }
      case ConstraintProto::kNoOverlap2D: {
        // NOTE(user): This requires that intervals appear before they are used.
        // We currently enforce this at validation, otherwise we need two passes
        // here and in a bunch of other places.
        CHECK_EQ(constraint_node, new_node(color));
        std::vector<int64_t> local_color = color;
        local_color.push_back(0);
        const int size = constraint.no_overlap_2d().x_intervals().size();
        const int node_x = new_node(local_color);
        const int node_y = new_node(local_color);
        local_color.pop_back();
        all_arcs.emplace_back(constraint_node, node_x);
        all_arcs.emplace_back(constraint_node, node_y);
        local_color.push_back(1);
        for (int i = 0; i < size; ++i) {
          const int box_node = new_node(local_color);
          all_arcs.emplace_back(box_node, constraint_node);
          const int x = constraint.no_overlap_2d().x_intervals(i);
          const int y = constraint.no_overlap_2d().y_intervals(i);
          all_arcs.emplace_back(interval_constraint_index_to_node.at(x),
                                node_x);
          all_arcs.emplace_back(interval_constraint_index_to_node.at(x),
                                box_node);
          all_arcs.emplace_back(interval_constraint_index_to_node.at(y),
                                node_y);
          all_arcs.emplace_back(interval_constraint_index_to_node.at(y),
                                box_node);
        }
        break;
      }
      case ConstraintProto::kCumulative: {
        // NOTE(user): This requires that intervals appear before they are used.
        // We currently enforce this at validation, otherwise we need two passes
        // here and in a bunch of other places.
        const CumulativeConstraintProto& ct = constraint.cumulative();
        std::vector<int64_t> capacity_color = color;
        capacity_color.push_back(0);
        CHECK_EQ(constraint_node, new_node(capacity_color));
        all_arcs.emplace_back(
            constraint_node,
            make_linear_expr_node(ct.capacity(), capacity_color));

        std::vector<int64_t> task_color = color;
        task_color.push_back(1);
        for (int i = 0; i < ct.intervals().size(); ++i) {
          const int task_node =
              make_linear_expr_node(ct.demands(i), task_color);
          all_arcs.emplace_back(task_node, constraint_node);
          all_arcs.emplace_back(
              task_node, interval_constraint_index_to_node.at(ct.intervals(i)));
        }
        break;
      }
      case ConstraintProto::kReservoir: {
        const ReservoirConstraintProto& ct = constraint.reservoir();

        std::vector<int64_t> local_color = color;
        local_color.push_back(ct.min_level());
        local_color.push_back(ct.max_level());
        CHECK_EQ(constraint_node, new_node(local_color));

        // Each event is a tuple, modeled as an event node with three subnodes:
        // - time (VAR_LIN_EXPR_NODE) -> event_node.
        // - level (VAR_LIN_EXPR_NODE) <- event_node.
        // - active (VAR_COEFFICIENT_NODE) -> event_node.
        std::vector<int64_t> event_color = color;
        event_color.push_back(0);

        const int num_events = ct.time_exprs_size();
        for (int i = 0; i < num_events; ++i) {
          const int event_node = new_node(event_color);
          all_arcs.emplace_back(event_node, constraint_node);
          all_arcs.emplace_back(shared_linear_expr_node(ct.time_exprs(i)),
                                event_node);
          all_arcs.emplace_back(event_node,
                                shared_linear_expr_node(ct.level_changes(i)));

          if (!ct.active_literals().empty()) {
            all_arcs.emplace_back(get_literal_node(ct.active_literals(i)),
                                  event_node);
          }
        }
        break;
      }
      case ConstraintProto::kCircuit: {
        // Note that this implementation will generate the same graph for a
        // circuit constraint with two disconnected components and two circuit
        // constraints with one component each, unless there is an enforcement
        // literal.
        const int num_arcs = constraint.circuit().literals().size();
        absl::flat_hash_map<int, int> circuit_node_to_symmetry_node;
        if (!constraint.enforcement_literal().empty()) {
          CHECK_EQ(constraint_node, new_node(color));
        }
        std::vector<int64_t> arc_color = color;
        arc_color.push_back(1);
        for (int i = 0; i < num_arcs; ++i) {
          const int literal = constraint.circuit().literals(i);
          const int tail = constraint.circuit().tails(i);
          const int head = constraint.circuit().heads(i);
          const int arc_node = new_node(arc_color);
          if (!circuit_node_to_symmetry_node.contains(head)) {
            circuit_node_to_symmetry_node[head] = new_node(color);
          }
          const int head_node = circuit_node_to_symmetry_node[head];
          if (!circuit_node_to_symmetry_node.contains(tail)) {
            circuit_node_to_symmetry_node[tail] = new_node(color);
          }
          const int tail_node = circuit_node_to_symmetry_node[tail];
          // To make the graph directed, we add two arcs on the head but not on
          // the tail.
          if (!constraint.enforcement_literal().empty()) {
            all_arcs.emplace_back(constraint_node, arc_node);
          }
          all_arcs.emplace_back(tail_node, arc_node);
          all_arcs.emplace_back(arc_node, get_literal_node(literal));
          all_arcs.emplace_back(arc_node, head_node);
        }
        break;
      }
      case ConstraintProto::kRoutes: {
        // Similar to kCircuit, except that node 0 (the depot) has a distinct
        // role and cannot be permuted with non-depot nodes.
        // Note that like kCircuit, we do not create a central constraint_node
        // unless the constraint has enforcement literals, in which case the
        // enforcement logic after the switch attaches the enforcement literals
        // to constraint_node and we must link constraint_node to every arc of
        // this constraint.
        const int num_arcs = constraint.routes().literals().size();
        absl::flat_hash_map<int, int> routes_node_to_symmetry_node;
        if (!constraint.enforcement_literal().empty()) {
          CHECK_EQ(constraint_node, new_node(color));
        }
        std::vector<int64_t> arc_color = color;
        arc_color.push_back(1);
        std::vector<int64_t> node_color = color;
        node_color.push_back(2);
        std::vector<int64_t> depot_color = color;
        depot_color.push_back(3);
        for (int i = 0; i < num_arcs; ++i) {
          const int literal = constraint.routes().literals(i);
          const int tail = constraint.routes().tails(i);
          const int head = constraint.routes().heads(i);
          const int arc_node = new_node(arc_color);
          auto [head_it, head_inserted] =
              routes_node_to_symmetry_node.insert({head, 0});
          if (head_inserted) {
            head_it->second = new_node(head == 0 ? depot_color : node_color);
          }
          const int head_node = head_it->second;
          auto [tail_it, tail_inserted] =
              routes_node_to_symmetry_node.insert({tail, 0});
          if (tail_inserted) {
            tail_it->second = new_node(tail == 0 ? depot_color : node_color);
          }
          const int tail_node = tail_it->second;
          // Connect constraint_node (which holds the enforcement literals) to
          // every arc of the route constraint so that the enforcement literals
          // apply to the entire route graph, including any disconnected
          // components or self-loops.
          if (!constraint.enforcement_literal().empty()) {
            all_arcs.emplace_back(constraint_node, arc_node);
          }
          all_arcs.emplace_back(tail_node, arc_node);
          all_arcs.emplace_back(get_literal_node(literal), arc_node);
          all_arcs.emplace_back(arc_node, head_node);
        }
        break;
      }
      case ConstraintProto::kElement:
      case ConstraintProto::kTable:
      case ConstraintProto::kAutomaton:
      case ConstraintProto::kInverse:
      case ConstraintProto::kDummyConstraint:
        // Those constraints should be expanded during presolve, so we will
        // probably be still able to detect the symmetries of the problem after
        // this is done.
        SOLVER_LOG(logger,
                   "[Symmetry] Aborting symmetry computation because of "
                   "unsupported constraint type: ",
                   ConstraintCaseName(constraint.constraint_case()));
        return nullptr;
    }

    // For enforcement, we use a similar trick as for the implications.
    // Because all our constraint arcs are in the direction var_node to
    // constraint_node, we just use the reverse direction for the enforcement
    // part. This way we can reuse the same get_literal_node() function.
    if (constraint.constraint_case() != ConstraintProto::kBoolAnd ||
        constraint.enforcement_literal().size() > 1) {
      if (!constraint.enforcement_literal().empty()) {
        CHECK_LT(constraint_node, initial_equivalence_classes->size());
      }
      for (const int ref : constraint.enforcement_literal()) {
        all_arcs.emplace_back(constraint_node, get_literal_node(ref));
      }
    }
  }

  // The symmetry detection code does not support multi-arcs. We can easily
  // work around this limitation by replacing a multi-arc with an intermediate
  // node colored by its multiplicity.
  absl::c_sort(all_arcs);
  builder.ReserveArcs(all_arcs.size());

  std::pair<int, int> current_arc = {-1, -1};
  int multiplicity = 0;
  std::vector<bool> has_incoming_arc(num_variables, false);

  auto flush_arc = [&](int tail, int head, int count) {
    if (head < num_variables) {
      has_incoming_arc[head] = true;
    }
    if (count == 1) {
      builder.AddArc(tail, head);
    } else {
      const int intermediate_node =
          new_node_from_id(color_id_generator.GetId({MULTI_ARC_NODE, count}));
      builder.AddArc(tail, intermediate_node);
      builder.AddArc(intermediate_node, head);
    }
  };

  for (const auto& arc : all_arcs) {
    if (arc == current_arc) {
      multiplicity++;
    } else {
      if (multiplicity > 0) {
        flush_arc(current_arc.first, current_arc.second, multiplicity);
      }
      current_arc = arc;
      multiplicity = 1;
    }
  }
  if (multiplicity > 0) {
    flush_arc(current_arc.first, current_arc.second, multiplicity);
  }

  auto graph = std::move(builder).Build(nullptr);
  DCHECK_EQ(graph->num_nodes(), initial_equivalence_classes->size());

  // Because this code is running during presolve, a lot of variables might have
  // no edges. We do not want to detect symmetries between these.
  //
  // Note that this code forces us to "densify" the ids afterwards because the
  // symmetry detection code relies on that.
  //
  // TODO(user): It will probably be more efficient to not even create these
  // nodes, but we will need a mapping to know the variable <-> node index.
  int next_id = color_id_generator.NextFreeId();
  for (int i = 0; i < num_variables; ++i) {
    if ((*graph)[i].empty() && !has_incoming_arc[i]) {
      (*initial_equivalence_classes)[i] = next_id++;
    }
  }

  // Densify ids.
  int id = 0;
  std::vector<int> mapping(next_id, -1);
  for (int& ref : *initial_equivalence_classes) {
    if (mapping[ref] == -1) {
      ref = mapping[ref] = id++;
    } else {
      ref = mapping[ref];
    }
  }

  return graph;
}
}  // namespace

void FindCpModelSymmetries(
    const SatParameters& params, const CpModelProto& problem,
    std::vector<std::unique_ptr<SparsePermutation>>* generators,
    SolverLogger* logger, TimeLimit* solver_time_limit) {
  CHECK(generators != nullptr);
  generators->clear();

  if (params.symmetry_level() < 3 && problem.variables().size() > 1e6 &&
      problem.constraints().size() > 1e6) {
    SOLVER_LOG(logger,
               "[Symmetry] Problem too large. Skipping. You can use "
               "symmetry_level:3 or more to force it.");
    return;
  }

  typedef GraphSymmetryFinder::Graph Graph;

  std::vector<int> equivalence_classes;
  const int64_t max_num_nodes =
      params.symmetry_level() < 3 ? int64_t{1'000'000} : kint64max;
  const int64_t max_num_arcs =
      params.symmetry_level() < 3 ? int64_t{1'000'000} : kint64max;
  std::unique_ptr<Graph> graph(GenerateGraphForSymmetryDetection<Graph>(
      problem, &equivalence_classes, max_num_nodes, max_num_arcs, logger));
  if (graph == nullptr) return;

  SOLVER_LOG(logger, "[Symmetry] Graph for symmetry has ",
             FormatCounter(graph->num_nodes()), " nodes and ",
             FormatCounter(graph->num_arcs()), " arcs.");
  if (graph->num_nodes() == 0) return;

  std::unique_ptr<TimeLimit> time_limit = TimeLimit::FromDeterministicTime(
      params.symmetry_detection_deterministic_time_limit());
  time_limit->MergeWithGlobalTimeLimit(solver_time_limit);
  GraphSymmetryFinder symmetry_finder(*graph, /*is_undirected=*/false);
  std::vector<int> factorized_automorphism_group_size;
  const absl::Status status = symmetry_finder.FindSymmetries(
      &equivalence_classes, generators, &factorized_automorphism_group_size,
      time_limit.get());

  // TODO(user): Change the API to not return an error when the time limit is
  // reached.
  if (absl::IsDeadlineExceeded(status)) {
    SOLVER_LOG(logger, "[Symmetry] Time limit reached: ", status.message());
  } else if (!status.ok()) {
    SOLVER_LOG(logger,
               "[Symmetry] GraphSymmetryFinder error: ", status.message());
  }

  // Remove from the permutations the part not concerning the variables.
  // Note that some permutations may become empty, which means that we had
  // duplicate constraints.
  double average_support_size = 0.0;
  int num_generators = 0;
  int num_duplicate_constraints = 0;
  for (int i = 0; i < generators->size(); ++i) {
    SparsePermutation* permutation = (*generators)[i].get();
    std::vector<int> to_delete;
    for (int j = 0; j < permutation->NumCycles(); ++j) {
      // Because variable nodes are in a separate equivalence class than any
      // other node, a cycle can either contain only variable nodes or none, so
      // we just need to check one element of the cycle.
      if (*(permutation->Cycle(j).begin()) >= problem.variables_size()) {
        to_delete.push_back(j);
        if (DEBUG_MODE) {
          // Verify that the cycle's entire support does not touch any variable.
          for (const int node : permutation->Cycle(j)) {
            DCHECK_GE(node, problem.variables_size());
          }
        }
      }
    }

    permutation->RemoveCycles(to_delete);
    if (!permutation->Support().empty()) {
      average_support_size += permutation->Support().size();
      swap((*generators)[num_generators], (*generators)[i]);
      ++num_generators;
    } else {
      ++num_duplicate_constraints;
    }
  }
  generators->resize(num_generators);
  SOLVER_LOG(logger, "[Symmetry] Symmetry computation done. time: ",
             time_limit->GetElapsedTime(),
             " dtime: ", time_limit->GetElapsedDeterministicTime());
  if (num_generators > 0) {
    average_support_size /= num_generators;
    SOLVER_LOG(logger, "[Symmetry] #generators: ", num_generators,
               ", average support size: ", average_support_size);
    if (num_duplicate_constraints > 0) {
      SOLVER_LOG(logger, "[Symmetry] The model contains ",
                 num_duplicate_constraints, " duplicate constraints !");
    }
  }
}

namespace {

void LogOrbitInformation(absl::Span<const int> var_to_orbit_index,
                         SolverLogger* logger) {
  if (logger == nullptr || !logger->LoggingIsEnabled()) return;

  int num_touched_vars = 0;
  std::vector<int> orbit_sizes;
  for (int var = 0; var < var_to_orbit_index.size(); ++var) {
    const int rep = var_to_orbit_index[var];
    if (rep == -1) continue;
    if (rep >= orbit_sizes.size()) orbit_sizes.resize(rep + 1, 0);
    ++num_touched_vars;
    orbit_sizes[rep]++;
  }
  std::sort(orbit_sizes.begin(), orbit_sizes.end(), std::greater<int>());
  const int num_orbits = orbit_sizes.size();
  if (num_orbits > 10) orbit_sizes.resize(10);
  SOLVER_LOG(logger, "[Symmetry] ", num_orbits, " orbits on ", num_touched_vars,
             " variables with sizes: ", absl::StrJoin(orbit_sizes, ","),
             (num_orbits > orbit_sizes.size() ? ",..." : ""));
}

}  // namespace

void DetectAndAddSymmetryToProto(const SatParameters& params,
                                 const CpModelProto& proto,
                                 SymmetryProto* mutable_symmetry,
                                 SolverLogger* logger, TimeLimit* time_limit) {
  mutable_symmetry->Clear();

  std::vector<std::unique_ptr<SparsePermutation>> generators;
  FindCpModelSymmetries(params, proto, &generators, logger, time_limit);
  if (generators.empty()) return;

  // Log orbit information.
  //
  // TODO(user): It might be nice to just add this to the proto rather than
  // re-reading the generators and recomputing this in a few places.
  const int num_vars = proto.variables().size();
  const std::vector<int> orbits = GetOrbits(num_vars, generators);
  LogOrbitInformation(orbits, logger);

  for (const std::unique_ptr<SparsePermutation>& perm : generators) {
    SparsePermutationProto* perm_proto = mutable_symmetry->add_permutations();
    const int num_cycle = perm->NumCycles();
    for (int i = 0; i < num_cycle; ++i) {
      const int old_size = perm_proto->support().size();
      for (const int var : perm->Cycle(i)) {
        perm_proto->add_support(var);
      }
      perm_proto->add_cycle_sizes(perm_proto->support().size() - old_size);
    }
  }

  std::vector<std::vector<int>> orbitope = BasicOrbitopeExtraction(generators);
  if (orbitope.empty()) return;
  SOLVER_LOG(logger, "[Symmetry] Found orbitope of size ", orbitope.size(),
             " x ", orbitope[0].size());
  DenseMatrixProto* matrix = mutable_symmetry->add_orbitopes();
  matrix->set_num_rows(orbitope.size());
  matrix->set_num_cols(orbitope[0].size());
  for (const std::vector<int>& row : orbitope) {
    for (const int entry : row) {
      matrix->add_entries(entry);
    }
  }
}

namespace {

// Given one Boolean orbit under symmetry, if there is a Boolean at one in this
// orbit, then we can always move it to a fixed position (i.e. the given
// variable var). Moreover, any variable implied to zero in this orbit by var
// being at one can be fixed to zero. This is because, after symmetry breaking,
// either var is one, or all the orbit is zero. We also add implications to
// enforce this fact, but this is not done in this function.
//
// TODO(user): If an exactly one / at least one is included in the orbit, then
// we can set a given variable to one directly. We can also detect this by
// trying to propagate the orbit to all false.
//
// TODO(user): The same reasoning can be done if fixing the variable to
// zero leads to many propagations at one. For general variables, we might be
// able to do something too.
FeasibilityStatus OrbitAndPropagation(absl::Span<const int> orbits, int var,
                                      std::vector<int>* can_be_fixed_to_false,
                                      PresolveContext* context) {
  // Note that if a variable is fixed in the orbit, then everything should be
  // fixed.
  if (context->IsFixed(var)) return kOk;
  if (!context->CanBeUsedAsLiteral(var)) return kOk;

  // Let's fix var to true and see what is propagated.
  //
  // TODO(user): Ideally we should have a propagator ready for this. Right now
  // we load the full model if we detected symmetries. We should really combine
  // this with probing even though this is "breaking" the symmetry so it cannot
  // be applied as generally as probing.
  //
  // TODO(user): Note that probing can also benefit from symmetry, since in
  // each orbit, only one variable needs to be probed, and any conclusion can
  // be duplicated to all the variables from an orbit! It is also why we just
  // need to propagate one variable here.
  Model model;
  if (LoadModelForProbing(context, &model).unsat()) return kUnsat;

  auto* sat_solver = model.GetOrCreate<SatSolver>();
  auto* mapping = model.GetOrCreate<CpModelMapping>();
  const Literal to_propagate = mapping->Literal(var);

  const VariablesAssignment& assignment = sat_solver->Assignment();
  if (assignment.LiteralIsAssigned(to_propagate)) return kOk;
  sat_solver->EnqueueDecisionAndBackjumpOnConflict(to_propagate);
  if (sat_solver->CurrentDecisionLevel() != 1) return kOk;

  // We can fix to false any variable that is in the orbit and set to false!
  can_be_fixed_to_false->clear();
  int orbit_size = 0;
  const int orbit_index = orbits[var];
  const int num_variables = orbits.size();
  for (int var = 0; var < num_variables; ++var) {
    if (orbits[var] != orbit_index) continue;
    ++orbit_size;

    // By symmetry since same orbit.
    DCHECK(!context->IsFixed(var));
    DCHECK(context->CanBeUsedAsLiteral(var));

    if (assignment.LiteralIsFalse(mapping->Literal(var))) {
      can_be_fixed_to_false->push_back(var);
    }
  }
  if (!can_be_fixed_to_false->empty()) {
    SOLVER_LOG(context->logger(),
               "[Symmetry] Num fixable by binary propagation in orbit: ",
               can_be_fixed_to_false->size(), " / ", orbit_size);
  }
  return kOk;
}

std::vector<int64_t> BuildInequalityCoeffsForOrbitope(
    absl::Span<const int64_t> maximum_values, int64_t max_linear_size,
    bool* is_approximated) {
  std::vector<int64_t> out(maximum_values.size());
  int64_t range_product = 1;
  uint64_t greatest_coeff = 0;
  for (int i = 0; i < maximum_values.size(); ++i) {
    out[i] = range_product;
    greatest_coeff =
        std::max(greatest_coeff, static_cast<uint64_t>(maximum_values[i]));
    range_product = CapProd(range_product, 1 + maximum_values[i]);
  }

  if (range_product <= max_linear_size) {
    // The product of all ranges fits in an int64_t. This is good news; that
    // means we can interpret each row of the matrix as an integer in a
    // mixed-radix representation and impose row[i] <= row[i+1].
    *is_approximated = false;
    return out;
  }
  *is_approximated = true;

  const auto compute_approximate_coeffs =
      [max_linear_size, maximum_values](double scaling_factor,
                                        std::vector<int64_t>* coeffs) -> bool {
    int64_t max_size = 0;
    double cumulative_product_double = 1.0;
    for (int i = 0; i < maximum_values.size(); ++i) {
      const int64_t max = maximum_values[i];
      const int64_t coeff = static_cast<int64_t>(cumulative_product_double);
      (*coeffs)[i] = coeff;
      cumulative_product_double *= scaling_factor * max + 1;
      max_size = CapAdd(max_size, CapProd(max, coeff));
      if (max_size > max_linear_size) return false;
    }
    return true;
  };

  const double scaling = BinarySearch<double>(
      0.0, 1.0, [&compute_approximate_coeffs, &out](double scaling_factor) {
        return compute_approximate_coeffs(scaling_factor, &out);
      });
  CHECK(compute_approximate_coeffs(scaling, &out));
  return out;
}

// BasicOrbitopeExtraction greedily visits each generator once. Retry missed
// exchanges without relying on the order in which their cycles were stored.
// Only accept a permutation that swaps an entire column with fresh variables
// and moves nothing else. These transpositions generate all column orders.
void ExtendLexOrbitope(
    int num_vars, absl::Span<const std::unique_ptr<SparsePermutation>> generators,
    std::vector<std::vector<int>>* matrix) {
  const int rows = matrix->size();
  std::vector<int> column(num_vars, -1);
  for (const auto& row : *matrix) {
    for (int j = 0; j < row.size(); ++j) column[row[j]] = j;
  }
  std::vector<int> partner(num_vars);
  bool grew;
  do {
    grew = false;
    for (const auto& g : generators) {
      if (g->NumCycles() != rows || g->Support().size() != 2 * rows) continue;
      int from = -1;
      int matched = 0;
      for (int i = 0; i < rows; ++i) {
        const auto cycle = g->Cycle(i);
        if (cycle.size() != 2) break;
        int a = *cycle.begin();
        int b = *(cycle.begin() + 1);
        if (column[a] == -1) std::swap(a, b);
        if (column[a] == -1 || column[b] != -1) break;
        if (from == -1) from = column[a];
        if (column[a] != from) break;
        partner[a] = b;
        ++matched;
      }
      if (matched != rows) continue;
      for (auto& row : *matrix) {
        const int v = partner[row[from]];
        column[v] = row.size();
        row.push_back(v);
      }
      grew = true;
    }
  } while (grew);
}

// Enforce a >=lex b. A tie forces continuation. After a strict win the
// remaining guards can all be false. These are existential auxiliaries.
void AddLexPrefix(absl::Span<const int> a, absl::Span<const int> b,
                  PresolveContext* context) {
  int active = -1;
  for (int i = 0; i < a.size(); ++i) {
    auto add = [&](int lower, int next) {
      ConstraintProto* ct = context->AddConstraint();
      if (active >= 0) ct->add_enforcement_literal(active);
      if (next >= 0) ct->add_enforcement_literal(NegatedRef(next));
      auto* linear = ct->mutable_linear();
      linear->add_vars(a[i]);
      linear->add_coeffs(1);
      linear->add_vars(b[i]);
      linear->add_coeffs(-1);
      linear->add_domain(lower);
      linear->add_domain(kint64max);
      context->CanonicalizeLinearConstraint(ct);
    };
    add(0, -1);
    if (i + 1 == a.size()) break;
    const int next = context->NewBoolVar("adaptive lex");
    add(1, next);
    active = next;
  }
}

// A narrow orbitope can hide other, overlapping swaps. All comparisons
// below are prefixes of x >=lex g(x) in ONE order: all eligible integer
// coordinates in increasing variable index. For an involution the second
// endpoint of each swap is redundant: reaching it means the first endpoint
// tied. Even when different swaps overlap, a lexicographic maximum of each
// orbit satisfies every comparison. Never orient pairs independently.
int TryGeneratorLexPrefixes(
    absl::Span<const std::unique_ptr<SparsePermutation>> generators,
    PresolveContext* context) {
  constexpr int kDepth = 3;
  constexpr int kMaxPrefixes = 8;
  constexpr int64_t kLimit = int64_t{1} << 50;
  const auto eligible = [&](int v) {
    return !context->CanBeUsedAsLiteral(v) && !context->IsFixed(v) &&
           !context->VariableWasRemoved(v) &&
           context->VariableIsAffineRepresentative(v) &&
           context->MinOf(v) >= -kLimit && context->MaxOf(v) <= kLimit;
  };
  const int n = context->NumVariables();
  int64_t support = 0;
  int covered = 0;
  std::vector<bool> used(n);
  using Prefix = std::vector<std::pair<int, int>>;
  std::vector<Prefix> plans;
  for (const auto& g : generators) {
    if (plans.size() >= kMaxPrefixes) break;
    support += g->Support().size();
    if (support > 300000) return 0;
    if (g->NumCycles() < 2 * kDepth ||
        g->Support().size() != 2 * g->NumCycles()) {
      continue;
    }
    Prefix rows;
    for (int i = 0; i < g->NumCycles(); ++i) {
      const auto cycle = g->Cycle(i);
      const int x = *cycle.begin();
      const int y = g->LastElementInCycle(i);
      const bool keep = eligible(x);
      if (cycle.size() != 2 || keep != eligible(y)) {
        rows.clear();
        break;
      }
      if (keep) rows.push_back(std::minmax(x, y));
    }
    if (rows.size() < kDepth || 2 * rows.size() > g->NumCycles()) continue;
    std::partial_sort(rows.begin(), rows.begin() + kDepth, rows.end());
    rows.resize(kDepth);
    if (std::find(plans.begin(), plans.end(), rows) != plans.end()) continue;
    plans.push_back(std::move(rows));
    for (int v : g->Support()) {
      if (!used[v]) ++covered;
      used[v] = true;
    }
  }
  const bool commit = plans.size() >= 2 && 2 * covered >= n &&
                      !context->time_limit()->LimitReached();
  if (context->params().log_symmetry_diagnostics()) {
    SOLVER_LOG(context->logger(), "[LexDiag] reason=",
               commit ? "commit" : "pair_coverage", " pairs=", plans.size(),
               " covered=", covered, " depth=", kDepth);
  }
  if (!commit) return 0;
  for (const auto& plan : plans) {
    std::vector<int> a, b;
    for (const auto& [x, y] : plan) {
      a.push_back(x);
      b.push_back(y);
    }
    AddLexPrefix(a, b, context);
  }
  context->UpdateRuleStats("symmetry: generator lex prefixes", plans.size());
  return plans.size();
}

bool UsesLexV3(SatParameters::AdaptiveLexMode mode) {
  return mode == SatParameters::ADAPTIVE_LEX_V3 ||
         mode == SatParameters::ADAPTIVE_LEX_V3_WITH_OBJECTIVE;
}

// Only compare an isolated pair of integer columns. Reject even equal-cost
// swaps involving the objective. This preserves native objective ordering
// and avoids relying on symmetry detection after floating-point scaling.
int TryObjectiveLex(const std::vector<std::vector<int>>& matrix,
                    PresolveContext* context) {
  constexpr int kDepth = 3;
  constexpr int64_t kLimit = int64_t{1} << 50;
  if (matrix.size() < kDepth || matrix[0].size() != 2 ||
      4 * matrix.size() < context->NumVariables() ||
      context->NumVariables() > 200000 || context->ObjectiveMap().size() != 1 ||
      (context->mapping_model != nullptr &&
       context->mapping_model->has_floating_point_objective()) ||
      context->time_limit()->LimitReached()) {
    return 0;
  }
  std::vector<std::pair<int, int>> rows;
  for (int i = 0; i < matrix.size(); ++i) {
    const auto& row = matrix[i];
    for (const int v : row) {
      if (context->ObjectiveMap().contains(v) ||
          context->CanBeUsedAsLiteral(v) || context->VariableWasRemoved(v) ||
          context->IsFixed(v) || !context->VariableIsAffineRepresentative(v) ||
          context->MinOf(v) < -kLimit || context->MaxOf(v) > kLimit) {
        return 0;
      }
    }
    rows.emplace_back(std::min(row[0], row[1]), i);
  }
  if (context->time_limit()->LimitReached()) return 0;
  std::partial_sort(rows.begin(), rows.begin() + kDepth, rows.end());
  std::vector<int> left, right;
  for (int i = 0; i < kDepth; ++i) {
    const auto& row = matrix[rows[i].second];
    left.push_back(row[0]);
    right.push_back(row[1]);
  }
  // BasicOrbitopeExtraction certifies a swap of the entire columns that
  // moves no other variable. The objective is constant on each such pair.
  AddLexPrefix(left, right, context);
  context->UpdateRuleStats("symmetry: objective-neutral integer lex", 1);
  if (context->params().log_symmetry_diagnostics()) {
    SOLVER_LOG(context->logger(), "[LexDiag] reason=commit kind=integer",
               " depth=", kDepth);
  }
  return 1;
}

// Prefer a few shared integer coordinates to ordering the Boolean payload.
// The thresholds are cost heuristics. Correctness follows from the full
// column symmetry of the orbitope and using the same rows for every key.
int TryAdaptiveLex(
    absl::Span<const std::unique_ptr<SparsePermutation>> generators,
    const std::vector<std::vector<int>>& orbitope, PresolveContext* context) {
  constexpr int kDepth = 3;
  constexpr int kMaxGenerators = 32;
  const int n = context->NumVariables();
  const auto reject = [&](const char* reason) {
    if (context->params().log_symmetry_diagnostics()) {
      SOLVER_LOG(context->logger(), "[LexDiag] reason=", reason);
    }
    return 0;
  };
  if (orbitope.size() < 2 * kDepth) return reject("short");
  if (generators.size() > kMaxGenerators) return reject("generators");
  if (n > 400000) return reject("size");
  if (context->time_limit()->LimitReached()) return reject("limit");
  auto matrix = orbitope;
  ExtendLexOrbitope(n, generators, &matrix);
  const int cols = matrix[0].size();
  if (cols < 4) {
    if (context->params().adaptive_lex() == SatParameters::ADAPTIVE_LEX_V2 ||
        UsesLexV3(context->params().adaptive_lex())) {
      return TryGeneratorLexPrefixes(generators, context);
    }
    return reject("narrow");
  }
  if (2 * matrix.size() * cols < n) return reject("coverage");

  // Order eligible rows by their lowest variable index, independently of
  // the orientation of the transpositions in the original generator list.
  std::vector<std::pair<int, int>> int_rows;
  for (int r = 0; r < matrix.size(); ++r) {
    const auto& row = matrix[r];
    const int v = *std::min_element(row.begin(), row.end());
    if (context->IsFixed(v)) return reject("fixed");
    if (!context->CanBeUsedAsLiteral(v)) int_rows.emplace_back(v, r);
  }
  if (int_rows.size() < kDepth) return reject("few_integers");
  if (2 * int_rows.size() > matrix.size()) return reject("integer_heavy");
  std::sort(int_rows.begin(), int_rows.end());
  std::vector<std::vector<int>> keys(cols);
  for (int i = 0; i < kDepth; ++i) {
    const auto& row = matrix[int_rows[i].second];
    for (int j = 0; j < cols; ++j) {
      const int v = row[j];
      constexpr int64_t kLimit = int64_t{1} << 50;
      if (context->VariableWasRemoved(v) || context->IsFixed(v) ||
          !context->VariableIsAffineRepresentative(v) ||
          context->MinOf(v) < -kLimit || context->MaxOf(v) > kLimit) {
        return reject("invalid_key");
      }
      keys[j].push_back(v);
    }
  }
  std::sort(keys.begin(), keys.end());
  for (int j = 1; j < cols; ++j) {
    AddLexPrefix(keys[j - 1], keys[j], context);
  }
  context->UpdateRuleStats("symmetry: adaptive lex order", cols - 1);
  if (context->params().log_symmetry_diagnostics()) {
    SOLVER_LOG(context->logger(), "[LexDiag] reason=commit depth=", kDepth);
  }
  SOLVER_LOG(context->logger(), "[AdaptiveLex] columns=", cols,
             " before=", orbitope[0].size(), " rows=", matrix.size(),
             " depth=", kDepth, " first=", absl::StrJoin(keys.front(), ","));
  return cols - 1;
}

// After native propagation, arbitrary column exchanges are no longer valid.
// Keep only permutations preserving all fixed entries and the pivot of the
// native implication. The remaining literals of that implication form an
// entire orbit minus the pivot and fixed variables, so their set is invariant.
// Each class of columns can then be sorted independently by a common key.
int TryResidualBooleanLex(const std::vector<std::vector<int>>& matrix,
                          int pivot, PresolveContext* context) {
  constexpr int kDepth = 8;
  if (matrix.size() < kDepth || matrix[0].size() < 4 ||
      matrix[0].size() > 16 || context->NumVariables() > 200000 ||
      2 * matrix.size() * matrix[0].size() < context->NumVariables() ||
      context->time_limit()->LimitReached()) {
    return 0;
  }
  const int cols = matrix[0].size();
  std::vector<std::vector<int>> signatures(cols);
  std::vector<std::pair<int, int>> rows;
  for (int i = 0; i < matrix.size(); ++i) {
    bool usable = true;
    for (int j = 0; j < cols; ++j) {
      const int v = matrix[i][j];
      if (!context->CanBeUsedAsLiteral(v)) return 0;
      if (v == pivot) {
        signatures[j].push_back(3 * i + 2);
        usable = false;
      } else if (context->IsFixed(v)) {
        signatures[j].push_back(3 * i + context->FixedValue(v));
        usable = false;
      } else if (context->VariableWasRemoved(v) ||
                 !context->VariableIsAffineRepresentative(v)) {
        return 0;
      }
    }
    if (usable) {
      rows.emplace_back(*std::min_element(matrix[i].begin(), matrix[i].end()), i);
    }
  }
  if (rows.size() < kDepth || context->time_limit()->LimitReached()) return 0;
  std::partial_sort(rows.begin(), rows.begin() + kDepth, rows.end());
  // Each binary digit outweighs every less significant digit combined.
  // This is an exact lex comparison with no auxiliary literals.
  absl::btree_map<std::vector<int>, int> last;
  int added = 0;
  for (int j = 0; j < cols; ++j) {
    const auto [it, inserted] = last.emplace(signatures[j], j);
    if (inserted) continue;
    const int prev = std::exchange(it->second, j);
    auto* ct = context->AddConstraint();
    auto* linear = ct->mutable_linear();
    for (int i = 0; i < kDepth; ++i) {
      const auto& row = matrix[rows[i].second];
      const int weight = 1 << (kDepth - 1 - i);
      linear->add_vars(row[prev]);
      linear->add_coeffs(weight);
      linear->add_vars(row[j]);
      linear->add_coeffs(-weight);
    }
    linear->add_domain(0);
    linear->add_domain(kint64max);
    context->CanonicalizeLinearConstraint(ct);
    ++added;
  }
  if (added > 0) {
    context->UpdateRuleStats("symmetry: residual Boolean lex order", added);
    if (context->params().log_symmetry_diagnostics()) {
      SOLVER_LOG(context->logger(), "[LexDiag] reason=commit kind=residual",
                 " classes=", last.size(), " depth=", kDepth);
    }
  }
  return added;
}

using Generators = std::vector<std::unique_ptr<SparsePermutation>>;

// Never infer symmetry of a floating objective just from equality of rounded
// coefficients. For MPS imports accept the common case of integer coefficients
// carried in doubles with an exact unit (possibly reversed) scale.
bool HasExactStructuralObjective(const PresolveContext& context) {
  if (context.WorkingModel().has_floating_point_objective()) return false;
  const auto* mapping = context.mapping_model;
  if (!mapping || !mapping->has_floating_point_objective()) return true;
  const auto& fp = mapping->floating_point_objective();
  const auto& obj = mapping->objective();
  const int sign = fp.maximize() ? -1 : 1;
  if (obj.scaling_factor() != sign || obj.vars_size() != fp.vars_size()) {
    return false;
  }
  for (int i = 0; i < obj.vars_size(); ++i) {
    if (obj.vars(i) != fp.vars(i) || obj.coeffs(i) < -(int64_t{1} << 53) ||
        obj.coeffs(i) > (int64_t{1} << 53) ||
        sign * static_cast<double>(obj.coeffs(i)) != fp.coeffs(i)) {
      return false;
    }
  }
  return true;
}

// Collect only unconditional rows with distinct, unfixed Boolean variables.
// Each row has a uniform polarity. Its stored entries are variable indices.
struct FixingRow {
  std::vector<int> vars;
  bool positive;
  bool at_most_one;
  bool cover;
};

std::vector<FixingRow> CollectFixingRows(PresolveContext* context) {
  std::vector<FixingRow> rows;
  std::vector<bool> seen(context->NumVariables());
  int terms = 0;
  for (const ConstraintProto& ct : context->WorkingModel().constraints()) {
    if (!ct.enforcement_literal().empty()) continue;
    const BoolArgumentProto* arg = nullptr;
    if (ct.has_at_most_one()) arg = &ct.at_most_one();
    if (ct.has_exactly_one()) arg = &ct.exactly_one();
    if (ct.has_bool_or()) arg = &ct.bool_or();
    if (!arg || arg->literals_size() < 2) continue;
    terms += arg->literals_size();
    if (terms > 300000) return {};
    FixingRow row{{}, RefIsPositive(arg->literals(0)), !ct.has_bool_or(),
                  !ct.has_at_most_one()};
    for (int lit : arg->literals()) {
      const int v = PositiveRef(lit);
      if (row.positive != RefIsPositive(lit) || seen[v] || context->IsFixed(v) ||
          context->VariableWasRemoved(v) ||
          !context->VariableIsAffineRepresentative(v)) {
        break;
      }
      seen[v] = true;
      row.vars.push_back(v);
    }
    for (int v : row.vars) seen[v] = false;
    if (row.vars.size() == arg->literals_size()) rows.push_back(std::move(row));
  }
  return rows;
}

// Plan all modifications before touching the context, so that a weak plan
// can be discarded and the original presolve heuristics can run unchanged.
struct FixingPlan {
  explicit FixingPlan(int n) : value(n, -1) {}

  void Fix(int v, bool bit) {
    DCHECK_EQ(value[v], -1);
    value[v] = bit;
    variables.push_back(v);
  }

  // Keep only permutations preserving the previous decisions as a set.
  // Equal bits can still be exchanged. This is a subgroup, not necessarily
  // the entire setwise stabilizer.
  void Restrict(Generators* generators) const {
    std::erase_if(*generators, [&](const auto& g) {
      for (int i = 0; i < g->NumCycles(); ++i) {
        const int bit = value[g->LastElementInCycle(i)];
        for (int v : g->Cycle(i)) {
          if (value[v] != bit) return true;
        }
      }
      return false;
    });
  }

  std::string LimitedSteps() const {
    return limited_steps.empty() ? "-" : absl::StrJoin(limited_steps, ",");
  }

  std::vector<int8_t> value;
  std::vector<int> variables;
  std::vector<int> rounds;
  // Diagnostic only. The last fixing may need no subsequent stabilizer.
  int stabilizer_steps = 0;
  std::vector<int> limited_steps;
  int rows = 0;
  int cols = 0;
  int matrix_fixed = 0;
  bool dual_axis = false;
};

// Identify independent row exchanges on a matrix whose columns already
// admit every permutation. A simultaneous row and column swap is NOT enough.
// Outside variables may move along with a certified row exchange.
std::vector<int> ExchangeableRows(
    absl::Span<const std::unique_ptr<SparsePermutation>> generators,
    absl::Span<const int> row, absl::Span<const int> col, int height, int width) {
  std::vector<int> component(height);
  for (int i = 0; i < height; ++i) component[i] = i;
  for (const auto& g : generators) {
    int a = -1, b = -1, matched = 0;
    bool valid = true;
    for (int i = 0; i < g->NumCycles() && valid; ++i) {
      const auto cycle = g->Cycle(i);
      if (cycle.size() != 2) {
        for (int v : cycle) {
          if (row[v] >= 0) valid = false;
        }
        continue;
      }
      const int x = *cycle.begin();
      const int y = g->LastElementInCycle(i);
      if (row[x] < 0 && row[y] < 0) continue;
      const int lo = std::min(row[x], row[y]);
      const int hi = std::max(row[x], row[y]);
      if (matched == 0) {
        a = lo;
        b = hi;
      }
      if (lo < 0 || lo != a || hi != b || col[x] != col[y]) valid = false;
      ++matched;
    }
    if (!valid || matched != width) continue;
    const int old = component[b];
    const int replacement = component[a];
    for (int& c : component) {
      if (c == old) c = replacement;
    }
  }
  return component;
}

// One AMO pair implies mutual exclusion of the entire row by column
// symmetry. With independent row symmetry and an AMO pair on the other
// axis, true entries form a partial matching, which can be moved onto the
// diagonal. No diagonal entry is forced true.
void PlanMatrixFixings(const Generators& generators,
                       const std::vector<std::vector<int>>& orbitope,
                       absl::Span<const FixingRow> rows, FixingPlan* plan) {
  if (orbitope.size() < 2 || generators.size() > 128) return;
  const int n = plan->value.size();
  auto matrix = orbitope;
  ExtendLexOrbitope(n, generators, &matrix);
  const int height = matrix.size();
  const int width = matrix[0].size();
  std::vector<int> row(n, -1), col(n, -1);
  for (int i = 0; i < height; ++i) {
    for (int j = 0; j < width; ++j) {
      const int v = matrix[i][j];
      row[v] = i;
      col[v] = j;
    }
  }
  const auto component = ExchangeableRows(generators, row, col, height, width);
  std::vector<bool> row_amo(height), col_amo(height);
  std::vector<int> last(height, -1);
  absl::flat_hash_set<std::pair<int, int>> touched;
  for (int i = 0; i < rows.size(); ++i) {
    if (!rows[i].positive || !rows[i].at_most_one) continue;
    touched.clear();
    for (const int v : rows[i].vars) {
      const int r = row[v];
      if (r < 0) continue;
      if (last[r] == i) row_amo[r] = true;
      last[r] = i;
      if (!touched.insert({component[r], col[v]}).second) {
        col_amo[component[r]] = true;
      }
    }
  }
  std::vector<std::vector<int>> blocks(height);
  std::vector<int> packing;
  for (int r = 0; r < height; ++r) {
    if (!row_amo[r]) continue;
    packing.push_back(r);
    if (col_amo[component[r]]) blocks[component[r]].push_back(r);
  }
  if (packing.size() < 2) return;
  const auto& best = *std::max_element(
      blocks.begin(), blocks.end(),
      [](const auto& a, const auto& b) { return a.size() < b.size(); });
  // If there is only column symmetry, scan rows in order and introduce
  // at most one previously unused column per row (triangular fixing).
  plan->dual_axis = best.size() >= 2;
  const auto& selected = plan->dual_axis ? best : packing;
  plan->rows = selected.size();
  plan->cols = width;
  for (int i = 0; i < selected.size(); ++i) {
    for (int j = 0; j < width; ++j) {
      if (j > i || (plan->dual_axis && i > j)) {
        plan->Fix(matrix[selected[i]][j], false);
      }
    }
  }
  plan->matrix_fixed = plan->variables.size();
}

// Choose one orbit intersection per step. If a true literal exists in this
// orbit, a permutation can move it to the pivot. Thus the other members in
// an AMO row may be set false. Only a cover contained in one orbit justifies
// forcing the pivot true. Later steps must preserve all previous decisions.
void PlanStabilizerFixings(const Generators& generators,
                           absl::Span<const FixingRow> rows,
                           PresolveContext* context, FixingPlan* plan) {
  Generators residual;
  for (const auto& g : generators) {
    residual.push_back(std::make_unique<SparsePermutation>(*g));
  }
  if (!plan->variables.empty()) plan->Restrict(&residual);
  const int n = context->NumVariables();
  std::vector<int> counts(n);
  std::vector<int> touched;
  for (int step = 0; step < 8 && !residual.empty(); ++step) {
    if (context->time_limit()->LimitReached()) break;
    const std::vector<int> orbit = GetOrbits(n, residual);
    const FixingRow* chosen = nullptr;
    int score = 0;
    int selected = -1;
    bool force = false;
    for (const FixingRow& row : rows) {
      touched.clear();
      int remaining = 0;
      bool satisfied = false;
      for (int v : row.vars) {
        if (plan->value[v] != -1) {
          if (plan->value[v] == row.positive) satisfied = true;
          continue;
        }
        ++remaining;
        const int id = orbit[v];
        if (id >= 0 && counts[id]++ == 0) touched.push_back(id);
      }
      for (int id : touched) {
        const int size = std::exchange(counts[id], 0);
        if (satisfied || size < 2) continue;
        const bool covered = row.cover && remaining == size;
        const int gain = (row.at_most_one ? size - 1 : 0) + covered;
        if (gain > score) {
          score = gain;
          selected = id;
          chosen = &row;
          force = covered;
        }
      }
    }
    if (chosen == nullptr) break;
    int pivot = -1;
    for (int v : chosen->vars) {
      if (plan->value[v] != -1 || orbit[v] != selected) continue;
      if (pivot == -1) {
        pivot = v;
        if (force) plan->Fix(v, chosen->positive);
      } else if (chosen->at_most_one) {
        plan->Fix(v, !chosen->positive);
      }
    }
    plan->rounds.push_back(score);
    if (step == 7) break;
    // A partial stabilizer is sufficient. Also filter by the literal values
    // chosen in AMO rows, since these need not be fixed by the pivot alone.
    const bool complete =
        TransformToGeneratorOfStabilizer(pivot, &residual, orbit);
    if (context->params().log_symmetry_diagnostics()) {
      ++plan->stabilizer_steps;
      if (!complete) plan->limited_steps.push_back(step + 1);
    }
    plan->Restrict(&residual);
  }
}

// A single-axis triangle can exhaust all usable exchanges. For a complete
// packing matrix with one rewarded Boolean per column, compare an independent
// stabilizer chain before committing. Charging for active columns instead
// can make native objective ordering particularly important, so abstain there.
bool IsRewardedPacking(const FixingPlan& plan,
                       const std::vector<std::vector<int>>& orbitope,
                       const PresolveContext& context) {
  if (plan.dual_axis || !plan.rounds.empty() || plan.rows < plan.cols ||
      plan.cols < 3 || orbitope.empty() ||
      orbitope.front().size() != plan.cols ||
      context.ObjectiveMap().size() != plan.cols) {
    return false;
  }
  for (const auto& row : orbitope) {
    const auto it = context.ObjectiveMap().find(row.front());
    if (it == context.ObjectiveMap().end() || it->second >= 0) continue;
    return std::all_of(row.begin(), row.end(), [&](int v) {
      const auto term = context.ObjectiveMap().find(v);
      return term != context.ObjectiveMap().end() &&
             term->second == it->second && context.CanBeUsedAsLiteral(v);
    });
  }
  return false;
}

// On a successful commit the caller must finish this symmetry pass. Further
// symmetry breaking requires fresh generators for the modified model.
FeasibilityStatus TryStructuralFixing(
    const Generators& generators, const std::vector<std::vector<int>>& orbitope,
    int native_fixable, PresolveContext* context, bool* committed) {
  const auto mode = context->params().structural_symmetry();
  const bool compare = mode == SatParameters::AUTO_FIXING_V2;
  const bool automatic = mode == SatParameters::AUTO_FIXING || compare;
  const bool diagnose = context->params().log_symmetry_diagnostics();
  const int n = context->NumVariables();
  if (generators.size() > 2048 || n > 200000 ||
      context->NumConstraints() > 200000 || context->time_limit()->LimitReached() ||
      !HasExactStructuralObjective(*context)) {
    if (diagnose) {
      SOLVER_LOG(context->logger(), "[AutoDiag] reason=",
                 generators.size() > 2048 || n > 200000 ||
                         context->NumConstraints() > 200000
                     ? "size"
                     : context->time_limit()->LimitReached() ? "limit"
                                                             : "objective");
    }
    return kOk;
  }
  int64_t support = 0;
  for (const auto& g : generators) support += g->Support().size();
  if (support > 300000) {
    if (diagnose) SOLVER_LOG(context->logger(), "[AutoDiag] reason=support");
    return kOk;
  }
  const double start = context->time_limit()->GetElapsedTime();
  const std::vector<FixingRow> rows = CollectFixingRows(context);
  FixingPlan plan(n);
  if (!rows.empty() && mode != SatParameters::STABILIZER_FIXING) {
    PlanMatrixFixings(generators, orbitope, rows, &plan);
  }
  if (!rows.empty() && mode != SatParameters::ROW_COLUMN_FIXING) {
    PlanStabilizerFixings(generators, rows, context, &plan);
  }
  if (compare && plan.matrix_fixed > native_fixable &&
      IsRewardedPacking(plan, orbitope, *context) &&
      !context->time_limit()->LimitReached()) {
    FixingPlan alternative(n);
    PlanStabilizerFixings(generators, rows, context, &alternative);
    const bool select = alternative.rounds.size() >= 2 &&
                        alternative.variables.size() >= 4 &&
                        alternative.variables.size() > native_fixable;
    if (diagnose) {
      SOLVER_LOG(context->logger(), "[AutoDiag] triangle=", plan.matrix_fixed,
                 " independent=", alternative.variables.size(),
                 " selected=", select, " retry_steps=",
                 alternative.stabilizer_steps,
                 " retry_limited=", alternative.LimitedSteps());
    }
    // Both plans started from the original generators. Never append one
    // to the other without recomputing the residual group.
    if (select) plan = std::move(alternative);
  }
  const int gain = plan.variables.size();
  bool use = gain > 0 && !context->time_limit()->LimitReached();
  // In optimization a one-axis triangle may overlap native AMO fixings.
  // Price only the chain, and require four additional fixings instead
  // of four total before replacing a plan with a known native gain.
  const bool thin_margin = compare && context->WorkingModel().has_objective() &&
                           !plan.dual_axis && native_fixable > 0 &&
                           gain - plan.matrix_fixed < native_fixable + 4;
  if (automatic) {
    // Avoid replacing native propagation for a single opportunistic fixing.
    use &= !thin_margin && gain > native_fixable &&
           (plan.dual_axis || plan.rounds.size() >= 2) && gain >= 4;
  }
  for (int v : plan.variables) {
    if (context->VariableWasRemoved(v) || context->IsFixed(v) ||
        !context->VariableIsAffineRepresentative(v)) {
      use = false;
      break;
    }
  }
  if (diagnose) {
    const char* reason = use ? "commit" : "ineligible";
    if (!use) {
      if (rows.empty()) {
        reason = "no_rows";
      } else if (gain == 0) {
        reason = "no_plan";
      } else if (context->time_limit()->LimitReached()) {
        reason = "limit";
      } else if (automatic && gain <= native_fixable) {
        reason = "native";
      } else if (automatic && gain < 4) {
        reason = "small";
      } else if (automatic && !plan.dual_axis && plan.rounds.size() < 2) {
        reason = "single_axis";
      } else if (thin_margin) {
        reason = "thin_margin";
      }
    }
    SOLVER_LOG(context->logger(), "[AutoDiag] reason=", reason,
               " native=", native_fixable, " rows=", rows.size(),
               " matrix=", plan.matrix_fixed, " height=", plan.rows,
               " width=", plan.cols, " dual=", plan.dual_axis,
               " rounds=", plan.rounds.size(), " gain=", gain,
               " steps=", plan.stabilizer_steps,
               " limited=", plan.LimitedSteps());
  }
  if (use) {
    *committed = true;
    for (int v : plan.variables) {
      const int literal = plan.value[v] ? v : NegatedRef(v);
      if (context->SetLiteralToTrue(literal).unsat()) return kUnsat;
    }
    context->UpdateRuleStats("symmetry: structural fixing", gain);
  }
  SOLVER_LOG(context->logger(), "[Structural] rounds=",
             use ? plan.rounds.size() : 0, " fixed=",
             use ? gain - plan.matrix_fixed : 0, " matrices=",
             plan.rows > 0 ? 1 : 0, " rows=", plan.rows, " cols=", plan.cols,
             " matrix_fixed=", use ? plan.matrix_fixed : 0, " time=",
             context->time_limit()->GetElapsedTime() - start,
             " detail=", use && !plan.rounds.empty()
                             ? absl::StrJoin(plan.rounds, ",")
                             : "-");
  if (plan.rows > 0) {
    SOLVER_LOG(context->logger(), "[RowColumn] independent_axes=",
               plan.dual_axis ? 2 : 1);
  }
  return kOk;
}

}  // namespace

FeasibilityStatus DetectAndExploitSymmetriesInPresolve(
    PresolveContext* context, bool first_iteration) {
  const SatParameters& params = context->params();
  const CpModelProto& proto = context->WorkingModel();

  // We need to make sure the proto is up to date before computing symmetries!
  if (proto.has_objective()) {
    context->WriteObjectiveToProto();
  }
  context->WriteVariableDomainsToProto();

  // Tricky: the equivalence relations are not part of the proto.
  // We thus add them temporarily to compute the symmetry, but we can't
  // use the context functions while doing that though!
  //
  // TODO(user): we should be able to always remove all affine relations, so
  // this complexity can probably be removed now.
  const int num_vars = proto.variables_size();
  std::vector<std::pair<int, AffineRelation::Relation>> to_add;
  for (int var = 0; var < num_vars; ++var) {
    if (context->IsFixed(var)) continue;
    if (context->VariableWasRemoved(var)) continue;
    if (context->VariableIsNotUsedAnymore(var)) continue;

    const AffineRelation::Relation r = context->GetAffineRelation(var);
    if (r.representative == var) continue;

    // Skip non-representative variables whose only remaining usage is
    // kAffineRelationConstraint (appearing nowhere in the working model,
    // objective, or assumptions). Adding temporary equality constraints for
    // them attaches dangling leaves to r.representative that can introduce
    // spurious twin-leaf symmetries and disrupt orbitope extraction.
    if (context->VariableIsUnique(var)) {
      DCHECK(
          context->VarToConstraints(var).contains(kAffineRelationConstraint));
      continue;
    }

    to_add.push_back({var, r});
  }

  // Temporarily add affine relations still required.
  int64_t num_added = 0;
  const int initial_ct_index = proto.constraints().size();
  CpModelProto* mutable_model = context->UnsafeMutableWorkingModel();
  for (const auto [var, r] : to_add) {
    ++num_added;
    ConstraintProto* ct = mutable_model->add_constraints();
    auto* arg = ct->mutable_linear();
    arg->add_vars(var);
    arg->add_coeffs(1);
    arg->add_vars(r.representative);
    arg->add_coeffs(-r.coeff);
    arg->add_domain(r.offset);
    arg->add_domain(r.offset);
  }

  // Find symmetries.
  std::vector<std::unique_ptr<SparsePermutation>> generators;
  FindCpModelSymmetries(params, proto, &generators, context->logger(),
                        context->time_limit());

  // Remove temporary affine relations.
  mutable_model->mutable_constraints()->DeleteSubrange(initial_ct_index,
                                                       num_added);
  const bool diagnose = first_iteration && params.log_symmetry_diagnostics();
  if (diagnose && generators.empty()) {
    SOLVER_LOG(context->logger(), "[SymDiag] generators=0");
  }
  if (generators.empty()) return kOk;

  // Never stack independent representative choices based on stale generators.
  // On success finish this round. Later rounds detect the residual symmetries.
  const bool lex_allowed =
      first_iteration &&
      params.adaptive_lex() != SatParameters::ADAPTIVE_LEX_OFF &&
      !proto.has_floating_point_objective() &&
      !proto.has_symmetry() && proto.assumptions().empty() &&
      !proto.has_solution_hint() &&
      !context->solution_crush().SolutionIsLoaded() &&
      context->lrat_proof_handler == nullptr;
  const bool lex_enabled = lex_allowed && !proto.has_objective();
  const bool allow_v3 =
      lex_allowed && UsesLexV3(params.adaptive_lex()) &&
      params.symmetry_level() > 0 && params.cp_model_presolve() &&
      !params.keep_all_feasible_solutions_in_presolve() &&
      !params.enumerate_all_solutions() && !params.keep_symmetry_in_presolve() &&
      !params.fill_tightened_domains_in_response() &&
      !params.cp_model_direct_solve();
  std::vector<std::vector<int>> orbitope = BasicOrbitopeExtraction(generators);
  if (diagnose) {
    int ints = 0;
    int fixed = 0;
    int64_t support = 0;
    for (const auto& g : generators) support += g->Support().size();
    for (const auto& row : orbitope) {
      ints += !context->CanBeUsedAsLiteral(row.front());
      fixed += context->IsFixed(row.front());
    }
    SOLVER_LOG(context->logger(), "[SymDiag] generators=", generators.size(),
               " support=", support, " vars=", num_vars, " rows=",
               orbitope.size(), " cols=",
               orbitope.empty() ? 0 : orbitope[0].size(),
               " ints=", ints, " fixed=", fixed, " objective=",
               proto.has_objective() || proto.has_floating_point_objective());
  }
  auto try_lex = [&]() {
    const double start = context->time_limit()->GetElapsedTime();
    const int added = TryAdaptiveLex(generators, orbitope, context);
    SOLVER_LOG(context->logger(), "[AdaptiveLex] added=", added, " time=",
               context->time_limit()->GetElapsedTime() - start);
    return added != 0;
  };
  if (lex_enabled &&
      params.adaptive_lex() == SatParameters::ADAPTIVE_LEX_FIRST &&
      try_lex()) {
    return kOk;
  }

  // Collect the at most ones.
  //
  // NOTE(user): This relies on the fact that the pointers remain stable when
  // we add new constraints. It should be the case, but it is a bit unsafe.
  // On the other hand it is annoying to deal with both cases below.
  std::vector<const google::protobuf::RepeatedField<int32_t>*> at_most_ones;
  for (int i = 0; i < proto.constraints_size(); ++i) {
    if (proto.constraints(i).constraint_case() == ConstraintProto::kAtMostOne) {
      at_most_ones.push_back(&proto.constraints(i).at_most_one().literals());
    }
    if (proto.constraints(i).constraint_case() ==
        ConstraintProto::kExactlyOne) {
      at_most_ones.push_back(&proto.constraints(i).exactly_one().literals());
    }
  }

  // We have a few heuristics. The first only looks at the global orbits under
  // the symmetry group and try to infer Boolean variable fixing via symmetry
  // breaking. Note that nothing is fixed yet, we will decide later if we fix
  // these Booleans or not.
  int distinguished_var = -1;
  std::vector<int> can_be_fixed_to_false;

  // Get the global orbits and their size.
  const std::vector<int> orbits = GetOrbits(num_vars, generators);
  std::vector<int> orbit_sizes;
  int max_orbit_size = 0;
  int sum_of_orbit_sizes = 0;
  for (int var = 0; var < num_vars; ++var) {
    const int rep = orbits[var];
    if (rep == -1) continue;
    if (rep >= orbit_sizes.size()) orbit_sizes.resize(rep + 1, 0);
    ++sum_of_orbit_sizes;
    orbit_sizes[rep]++;
    if (orbit_sizes[rep] > max_orbit_size) {
      distinguished_var = var;
      max_orbit_size = orbit_sizes[rep];
    }
  }

  // Log orbit info.
  LogOrbitInformation(orbits, context->logger());

  // First heuristic based on propagation, see the function comment.
  if (max_orbit_size > 2) {
    if (OrbitAndPropagation(orbits, distinguished_var, &can_be_fixed_to_false,
                            context)
            .unsat()) {
      return kUnsat;
    }
  }
  const int first_heuristic_size = can_be_fixed_to_false.size();

  // If an at most one intersects with one or more orbits, in each intersection,
  // we can fix all but one variable to zero. For now we only test positive
  // literal, and maximize the number of fixing.
  //
  // TODO(user): Doing that is not always good, on cod105.mps, fixing variables
  // instead of letting the inner solver handle Boolean symmetries make the
  // problem unsolvable instead of easily solved. This is probably because this
  // fixing does not exploit the full structure of these symmetries. Note
  // however that the fixing via propagation above close cod105 even more
  // efficiently.
  std::vector<int> var_can_be_true_per_orbit(num_vars, -1);
  {
    std::vector<int> tmp_to_clear;
    std::vector<int> tmp_sizes(num_vars, 0);
    for (const google::protobuf::RepeatedField<int32_t>* literals :
         at_most_ones) {
      tmp_to_clear.clear();

      // Compute how many variables we can fix with this at most one.
      int num_fixable = 0;
      for (const int literal : *literals) {
        if (!RefIsPositive(literal)) continue;
        if (context->IsFixed(literal)) continue;

        const int var = PositiveRef(literal);
        const int rep = orbits[var];
        if (rep == -1) continue;

        // We count all but the first one in each orbit.
        if (tmp_sizes[rep] == 0) tmp_to_clear.push_back(rep);
        if (tmp_sizes[rep] > 0) ++num_fixable;
        tmp_sizes[rep]++;
      }

      // Redo a pass to copy the intersection.
      if (num_fixable > can_be_fixed_to_false.size()) {
        distinguished_var = -1;
        can_be_fixed_to_false.clear();
        for (const int literal : *literals) {
          if (!RefIsPositive(literal)) continue;
          if (context->IsFixed(literal)) continue;

          const int var = PositiveRef(literal);
          const int rep = orbits[var];
          if (rep == -1) continue;
          if (distinguished_var == -1 ||
              orbit_sizes[rep] > orbit_sizes[orbits[distinguished_var]]) {
            distinguished_var = var;
          }

          // We push all but the first one in each orbit.
          if (tmp_sizes[rep] == 0) {
            can_be_fixed_to_false.push_back(var);
          } else {
            var_can_be_true_per_orbit[rep] = var;
          }
          tmp_sizes[rep] = 0;
        }
      } else {
        // Sparse clean up.
        for (const int rep : tmp_to_clear) tmp_sizes[rep] = 0;
      }
    }

    if (can_be_fixed_to_false.size() > first_heuristic_size) {
      SOLVER_LOG(
          context->logger(),
          "[Symmetry] Num fixable by intersecting at_most_one with orbits: ",
          can_be_fixed_to_false.size(), " largest_orbit: ", max_orbit_size);
    }
  }

  // Orbitope approach.
  //
  // This is basically the same as the generic approach, but because of the
  // extra structure, computing the orbit of any stabilizer subgroup is easy.
  // We look for orbits intersecting at most one constraints, so we can break
  // symmetry by fixing variables.
  //
  // TODO(user): The same effect could be achieved by adding symmetry breaking
  // constraints of the form "a >= b " between Booleans and let the presolve do
  // the reduction. This might be less code, but it is also less efficient.
  // Similarly, when we cannot just fix variables to break symmetries, we could
  // add these constraints, but it is unclear if we should do it all the time or
  // not.
  //
  // TODO(user): code the generic approach with orbits and stabilizer.
  const bool automatic =
      params.structural_symmetry() == SatParameters::AUTO_FIXING ||
      params.structural_symmetry() == SatParameters::AUTO_FIXING_V2;
  if (diagnose) {
    SOLVER_LOG(context->logger(), "[SymDiag] propagation=", first_heuristic_size,
               " native=", can_be_fixed_to_false.size());
    if (first_heuristic_size > 0 && automatic) {
      SOLVER_LOG(context->logger(), "[AutoDiag] reason=propagation");
    }
    if (!lex_enabled || !can_be_fixed_to_false.empty()) {
      SOLVER_LOG(context->logger(), "[LexDiag] reason=",
                 proto.has_objective() || proto.has_floating_point_objective()
                     ? "objective"
                     : lex_enabled ? "native" : "disabled");
    }
  }
  if (lex_enabled &&
      (params.adaptive_lex() == SatParameters::ADAPTIVE_LEX_AFTER_ORBIT ||
       params.adaptive_lex() == SatParameters::ADAPTIVE_LEX_V2 ||
       allow_v3) &&
      can_be_fixed_to_false.empty() && try_lex()) {
    return kOk;
  }
  if (first_iteration &&
      params.structural_symmetry() != SatParameters::STRUCTURAL_SYMMETRY_OFF &&
      params.symmetry_level() > 0 && params.cp_model_presolve() &&
      !params.keep_all_feasible_solutions_in_presolve() &&
      !params.enumerate_all_solutions() && !params.keep_symmetry_in_presolve() &&
      !params.fill_tightened_domains_in_response() &&
      !params.cp_model_direct_solve() && !proto.has_solution_hint() &&
      !proto.has_symmetry() && proto.assumptions().empty() &&
      !context->solution_crush().SolutionIsLoaded() &&
      context->lrat_proof_handler == nullptr &&
      (!automatic || first_heuristic_size == 0)) {
    bool committed = false;
    if (TryStructuralFixing(generators, orbitope, can_be_fixed_to_false.size(),
                            context, &committed).unsat()) {
      return kUnsat;
    }
    if (committed) return kOk;
  }
  // Structural fixing gets first refusal. Do not replace an existing
  // propagation, AMO or objective-row candidate with an integer order.
  if (allow_v3 && proto.has_objective() &&
      params.adaptive_lex() == SatParameters::ADAPTIVE_LEX_V3_WITH_OBJECTIVE &&
      can_be_fixed_to_false.empty() && at_most_ones.empty() &&
      generators.size() <= 32) {
    const double start = context->time_limit()->GetElapsedTime();
    const int added = TryObjectiveLex(orbitope, context);
    SOLVER_LOG(context->logger(), "[AdaptiveLex] added=", added, " time=",
               context->time_limit()->GetElapsedTime() - start);
    if (added > 0) return kOk;
  }
  if (!orbitope.empty()) {
    SOLVER_LOG(context->logger(), "[Symmetry] Found orbitope of size ",
               orbitope.size(), " x ", orbitope[0].size());
  }

  // HACK for flatzinc wordpress* problem.
  //
  // If we have a large orbitope, with one objective term by column, we break
  // the symmetry by ordering the objective terms. This usually increase
  // drastically the objective lower bounds we can discover.
  //
  // TODO(user): generalize somehow. See if we can exploit this in
  // lb_tree_search directly. We also have a lot more structure than just the
  // objective can be ordered. Like if the objective is a max, we can still do
  // that.
  //
  // TODO(user): Actually the constraint we add is really just breaking the
  // orbitope symmetry on one line. But this line being the objective is key. We
  // can also explicitly look for a full permutation group of the objective
  // terms directly instead of finding the largest orbitope first.
  if (!orbitope.empty() && context->WorkingModel().has_objective()) {
    const int num_objective_terms = context->ObjectiveMap().size();
    if (orbitope[0].size() == num_objective_terms) {
      int num_in_column = 0;
      int objective_row = 0;
      for (int row = 0; row < orbitope.size(); ++row) {
        if (context->ObjectiveMap().contains(orbitope[row][0])) {
          ++num_in_column;
          objective_row = row;
        }
      }
      if (num_in_column == 1) {
        context->WriteObjectiveToProto();
        const auto& obj = context->WorkingModel().objective();
        CHECK_EQ(num_objective_terms, obj.vars().size());
        for (int i = 1; i < num_objective_terms; ++i) {
          ConstraintProto* ct = context->AddConstraint();
          auto* new_ct = ct->mutable_linear();
          new_ct->add_vars(obj.vars(i - 1));
          new_ct->add_vars(obj.vars(i));
          new_ct->add_coeffs(1);
          new_ct->add_coeffs(-1);
          new_ct->add_domain(0);
          new_ct->add_domain(kint64max);
          context->CanonicalizeLinearConstraint(ct);
        }
        context->UpdateRuleStats("symmetry: objective is one orbitope row.");
        context->solution_crush().SortOrbitopeColumns(orbitope, objective_row);
        return kOk;
      }
    }
  }

  // Super simple heuristic to use the orbitope or not.
  //
  // In an orbitope with an at most one on each row, we can fix the upper right
  // triangle. We could use a formula, but the loop is fast enough.
  //
  // TODO(user): Compute the stabilizer under the only non-fixed element and
  // iterate!
  int max_num_fixed_in_orbitope = 0;
  if (!orbitope.empty()) {
    int size_left = orbitope[0].size();
    for (int col = 0; size_left > 1 && col < orbitope.size(); ++col) {
      max_num_fixed_in_orbitope += size_left - 1;
      --size_left;
    }
  }

  // Fixing just a few variables to break large symmetry can be really bad. See
  // for example cdc7-4-3-2.pb.gz where we don't find solution if we do that. On
  // the other hand, enabling this makes it worse on neos-3083784-nive.pb.gz.
  //
  // In general, enabling this works better in single thread with max_lp_sym,
  // but worse in multi-thread, where fewer workers are using symmetries, and so
  // it is better to fix more stuff.
  //
  // TODO(user): Tune more, especially as we handle symmetry better. Also the
  // estimate is pretty bad, we should probably compute stabilizer and decide
  // when we actually know how much we can fix compared to how many symmetries
  // we lose.
  const int num_fixable =
      std::max<int>(max_num_fixed_in_orbitope, can_be_fixed_to_false.size());
  if (/* DISABLES CODE */ (false) && !can_be_fixed_to_false.empty() &&
      100 * num_fixable < sum_of_orbit_sizes) {
    SOLVER_LOG(context->logger(),
               "[Symmetry] Not fixing anything as gain seems too small.");
    return kOk;
  }

  // Fix "can_be_fixed_to_false" instead of the orbitope if it is larger.
  if (max_num_fixed_in_orbitope < can_be_fixed_to_false.size()) {
    const int orbit_index = orbits[distinguished_var];
    if (first_heuristic_size < can_be_fixed_to_false.size()) {
      // We have one or more orbits intersecting an AMO. We want to set each var
      // in can_be_fixed_to_false to false, so we would naively pick a symmetry
      // to enforce that. But that will be wrong if we do this twice: after we
      // permute the hint to fix the first one we would look for a symmetry
      // group element that fixes the second one to false. But there are many of
      // those, and picking the wrong one would risk making the first one true
      // again. Since this is a AMO, fixing the one that is true doesn't have
      // this problem. We don't know where the "1" is, but we can do one
      // "MaybeUpdate" per orbit, with the one of `distinguished_var` done last
      // (since calling "MaybeUpdate" can undo the effect of the previous calls;
      // and because the implication constraint added below requires
      // `distinguished_var` to be true if not all the orbit is false).
      for (int i = 0; i < can_be_fixed_to_false.size(); ++i) {
        const int var = can_be_fixed_to_false[i];
        if (orbits[var] == orbit_index) continue;
        if (var_can_be_true_per_orbit[orbits[var]] == -1) continue;
        context->solution_crush().MaybeUpdateVarWithSymmetriesToValue(
            var_can_be_true_per_orbit[orbits[var]], true, generators);
        // There is no point calling "MaybeUpdate" more than once per orbit.
        var_can_be_true_per_orbit[orbits[var]] = -1;
      }
    }
    // Whether we have a single orbit (first heuristic), or one or more orbits
    // intersecting an AMO, we need this step for the implication constraint
    // added below.
    context->solution_crush().MaybeUpdateVarWithSymmetriesToValue(
        distinguished_var, true, generators);

    int num_in_orbit = 0;
    for (int i = 0; i < can_be_fixed_to_false.size(); ++i) {
      const int var = can_be_fixed_to_false[i];
      if (orbits[var] == orbit_index) ++num_in_orbit;
      context->UpdateRuleStats("symmetry: fixed to false in general orbit");
      if (context->SetLiteralToFalse(var).unsat()) return kUnsat;
    }

    // Moreover, we can add the implication that in the orbit of
    // distinguished_var, either everything is false, or distinguished_var is
    // true.
    if (orbit_sizes[orbit_index] > num_in_orbit + 1) {
      context->UpdateRuleStats(
          "symmetry: added orbit symmetry breaking implications");
      auto* ct = context->AddConstraint();
      auto* bool_and = ct->mutable_bool_and();
      ct->add_enforcement_literal(NegatedRef(distinguished_var));
      for (int var = 0; var < num_vars; ++var) {
        if (orbits[var] != orbit_index) continue;
        if (var == distinguished_var) continue;
        if (context->IsFixed(var)) continue;
        bool_and->add_literals(NegatedRef(var));
      }
    }
    if (lex_enabled && allow_v3 &&
        first_heuristic_size == can_be_fixed_to_false.size()) {
      const double start = context->time_limit()->GetElapsedTime();
      const int added =
          TryResidualBooleanLex(orbitope, distinguished_var, context);
      SOLVER_LOG(context->logger(), "[AdaptiveLex] added=", added, " time=",
                 context->time_limit()->GetElapsedTime() - start);
    }
    return kOk;
  }
  if (orbitope.empty()) return kOk;

  // This will always be kept all zero after usage.
  std::vector<int> tmp_to_clear;
  std::vector<int> tmp_sizes(num_vars, 0);
  std::vector<int> tmp_num_positive(num_vars, 0);

  // TODO(user): The code below requires that no variable appears twice in the
  // same at most one. In particular lit and not(lit) cannot appear in the same
  // at most one.
  for (const google::protobuf::RepeatedField<int32_t>* literals :
       at_most_ones) {
    for (const int lit : *literals) {
      const int var = PositiveRef(lit);
      CHECK_NE(tmp_sizes[var], 1);
      tmp_sizes[var] = 1;
    }
    for (const int lit : *literals) {
      tmp_sizes[PositiveRef(lit)] = 0;
    }
  }

  if (!orbitope.empty() && orbitope[0].size() > 1) {
    const int num_cols = orbitope[0].size();
    const std::vector<int> orbitope_orbits =
        GetOrbitopeOrbits(num_vars, orbitope);

    // Using the orbitope orbits and intersecting at most ones, we will be able
    // in some cases to derive a property of the literals of one row of the
    // orbitope. Namely that:
    // - All literals of that row take the same value.
    // - At most one literal can be true.
    // - At most one literal can be false.
    //
    // See the comment below for how we can infer this.
    const int num_rows = orbitope.size();
    std::vector<bool> row_is_all_equivalent(num_rows, false);
    std::vector<bool> row_has_at_most_one_true(num_rows, false);
    std::vector<bool> row_has_at_most_one_false(num_rows, false);

    // Because in the orbitope case, we have a full symmetry group of the
    // columns, we can infer more than just using the orbits under a general
    // permutation group. If an at most one contains two variables from the
    // row, we can infer:
    // 1/ If the two variables appear positively, then there is an at most one
    //    on the full row, and we can set n - 1 variables to zero to break the
    //    symmetry.
    // 2/ If the two variables appear negatively, then the opposite situation
    //    arises and there is at most one zero on the row, we can set n - 1
    //    variables to one.
    // 3/ If two literals of opposite sign appear, then the only possibility
    //    for the row are all at one or all at zero, thus we can mark all
    //    variables as equivalent.
    //
    // This property comes from the fact that when we permute a line of the
    // orbitope in any way, then the position that ends up in the at most one
    // must never be both at one.
    //
    // Note that 3/ can be done without breaking any symmetry, but for 1/ and 2/
    // by choosing which variable is not fixed, we will break some symmetry.
    //
    // TODO(user): for 1/ and 2/ we could add an at most one constraint on the
    // full row if it is not already there!
    //
    // NOTE(user): On the miplib, only 1/ and 2/ happen currently. Not sure
    // with LNS though.
    for (const google::protobuf::RepeatedField<int32_t>* literals :
         at_most_ones) {
      tmp_to_clear.clear();
      for (const int literal : *literals) {
        if (context->IsFixed(literal)) continue;
        const int var = PositiveRef(literal);
        const int row = orbitope_orbits[var];
        if (row == -1) continue;

        if (tmp_sizes[row] == 0) tmp_to_clear.push_back(row);
        tmp_sizes[row]++;
        if (RefIsPositive(literal)) tmp_num_positive[row]++;
      }

      // An at most one touching two positions in an orbitope row can be
      // extended to include the full row.
      //
      // NOTE(user): I am not sure we care about that here. By symmetry, if we
      // have an at most one touching two positions, then we should have others
      // touching all pairs of positions. And the at most one expansion would
      // already have extended it. So this is more FYI.
      bool possible_extension = false;

      // TODO(user): if the same at most one touches more than one row, we can
      // deduce more. It is a bit tricky and maybe not frequent enough to make a
      // big difference. Also, as we start to fix things, at most one might
      // propagate by themselves.
      for (const int row : tmp_to_clear) {
        const int size = tmp_sizes[row];
        const int num_positive = tmp_num_positive[row];
        const int num_negative = tmp_sizes[row] - tmp_num_positive[row];
        tmp_sizes[row] = 0;
        tmp_num_positive[row] = 0;

        if (num_positive > 0 && num_negative > 0) {
          row_is_all_equivalent[row] = true;
        }
        if (num_positive > 1 && num_negative == 0) {
          if (size < num_cols) possible_extension = true;
          row_has_at_most_one_true[row] = true;
        } else if (num_positive == 0 && num_negative > 1) {
          if (size < num_cols) possible_extension = true;
          row_has_at_most_one_false[row] = true;
        }
      }

      if (possible_extension) {
        context->UpdateRuleStats(
            "TODO symmetry: possible at most one extension.");
      }
    }

    // List the rows in "at most one" by score. We will be able to fix a
    // "triangle" of literals in order to break some of the symmetry.
    std::vector<std::pair<int, int64_t>> rows_by_score;

    // Mark all the equivalence or fixed rows.
    // Note that this operation does not change the symmetry group.
    //
    // TODO(user): We could remove these rows from the orbitope. Note that
    // currently this never happens on the miplib (maybe in LNS though).
    for (int i = 0; i < num_rows; ++i) {
      if (row_has_at_most_one_true[i] && row_has_at_most_one_false[i]) {
        // If we have both properties, it means we have
        // - sum_j orbitope[row][j] <= 1
        // - sum_j not(orbitope[row][j]) <= 1 which is the same as
        //   sum_j orbitope[row][j] >= num_cols - 1.
        // This is only possible if we have two elements and we don't have
        // row_is_all_equivalent.
        if (num_cols == 2 && !row_is_all_equivalent[i]) {
          // We have [1, 0] or [0, 1].
          context->UpdateRuleStats("symmetry: equivalence in orbitope row");
          if (context
                  ->StoreBooleanEqualityRelation(orbitope[i][0],
                                                 NegatedRef(orbitope[i][1]))
                  .unsat()) {
            return kUnsat;
          }
        } else {
          // No solution.
          return context->NotifyUnsat("orbitope and at most one");
        }
        continue;
      }

      if (row_is_all_equivalent[i]) {
        // Here we proved that the row is either all ones or all zeros.
        // This was because we had:
        //   at_most_one = [x, ~y, ...]
        //   orbitope = [x, y, ...]
        // and by symmetry we have
        //   at_most_one = [~x, y, ...]
        // This for all pairs of positions in that row.
        if (row_has_at_most_one_false[i]) {
          context->UpdateRuleStats("symmetry: all true in orbitope row");
          for (int j = 0; j < num_cols; ++j) {
            if (context->SetLiteralToTrue(orbitope[i][j]).unsat()) {
              return kUnsat;
            }
          }
        } else if (row_has_at_most_one_true[i]) {
          context->UpdateRuleStats("symmetry: all false in orbitope row");
          for (int j = 0; j < num_cols; ++j) {
            if (context->SetLiteralToFalse(orbitope[i][j]).unsat()) {
              return kUnsat;
            }
          }
        } else {
          context->UpdateRuleStats("symmetry: all equivalent in orbitope row");
          for (int j = 1; j < num_cols; ++j) {
            if (context
                    ->StoreBooleanEqualityRelation(orbitope[i][0],
                                                   orbitope[i][j])
                    .unsat()) {
              return kUnsat;
            }
          }
        }
        continue;
      }

      // We use as the score the number of constraints in which variables from
      // this row participate.
      const int64_t score =
          context->VarToConstraints(PositiveRef(orbitope[i][0])).size();
      if (row_has_at_most_one_true[i]) {
        rows_by_score.push_back({i, score});
      } else if (row_has_at_most_one_false[i]) {
        rows_by_score.push_back({i, score});
      }
    }

    // Break the symmetry by fixing at each step all but one literal to true or
    // false. Note that each time we do that for a row, we need to exclude the
    // non-fixed column from the rest of the row processing. We thus fix a
    // "triangle" of literals.
    //
    // This is the same as ordering the columns in some lexicographic order and
    // using the at_most_ones to fix known positions. Note that we can still add
    // lexicographic symmetry breaking inequality on the columns as long as we
    // do that in the same order as these fixing.
    absl::c_stable_sort(rows_by_score, [](const std::pair<int, int64_t>& p1,
                                          const std::pair<int, int64_t>& p2) {
      return p1.second > p2.second;
    });
    int num_processed_rows = 0;
    for (const auto [row, score] : rows_by_score) {
      if (num_processed_rows + 1 >= num_cols) break;
      ++num_processed_rows;
      if (row_has_at_most_one_true[row]) {
        context->UpdateRuleStats(
            "symmetry: fixed all but one to false in orbitope row");
        context->solution_crush().MaybeSwapOrbitopeColumns(
            orbitope, row, num_processed_rows - 1, true);
        for (int j = num_processed_rows; j < num_cols; ++j) {
          if (context->SetLiteralToFalse(orbitope[row][j]).unsat()) {
            return kUnsat;
          }
        }
      } else {
        CHECK(row_has_at_most_one_false[row]);
        context->UpdateRuleStats(
            "symmetry: fixed all but one to true in orbitope row");
        context->solution_crush().MaybeSwapOrbitopeColumns(
            orbitope, row, num_processed_rows - 1, false);
        for (int j = num_processed_rows; j < num_cols; ++j) {
          if (context->SetLiteralToTrue(orbitope[row][j]).unsat()) {
            return kUnsat;
          }
        }
      }
    }

    // For correctness of the code below, reduce the orbitope.
    //
    // TODO(user): This is probably not needed if we add lexicographic
    // constraint instead of just breaking a single row below.
    if (num_processed_rows > 0) {
      // Remove the first num_processed_rows.
      int new_size = 0;
      for (int i = num_processed_rows; i < orbitope.size(); ++i) {
        orbitope[new_size++] = std::move(orbitope[i]);
      }
      CHECK_LT(new_size, orbitope.size());
      orbitope.resize(new_size);

      // For each of them remove the first num_processed_rows entries.
      for (int i = 0; i < orbitope.size(); ++i) {
        CHECK_LT(num_processed_rows, orbitope[i].size());
        orbitope[i].erase(orbitope[i].begin(),
                          orbitope[i].begin() + num_processed_rows);
      }
    }
  }

  // The transformations below seem to hurt more than what they help.
  // Especially when we handle symmetry during the search like with max_lp_sym
  // worker. See for instance neos-948346.pb or map06.pb.gz.
  if (params.symmetry_level() <= 3) return kOk;

  // If we are left with a set of variables that can all be permuted, let's
  // break the symmetry by ordering them.
  if (orbitope.size() == 1) {
    const int num_cols = orbitope[0].size();
    for (int i = 0; i + 1 < num_cols; ++i) {
      // Add orbitope[0][i] >= orbitope[0][i+1].
      if (context->CanBeUsedAsLiteral(orbitope[0][i]) &&
          context->CanBeUsedAsLiteral(orbitope[0][i + 1])) {
        context->AddImplication(orbitope[0][i + 1], orbitope[0][i]);
        context->UpdateRuleStats(
            "symmetry: added symmetry breaking implication");
        continue;
      }

      ConstraintProto* ct = context->AddConstraint();
      ct->mutable_linear()->add_coeffs(1);
      ct->mutable_linear()->add_vars(orbitope[0][i]);
      ct->mutable_linear()->add_coeffs(-1);
      ct->mutable_linear()->add_vars(orbitope[0][i + 1]);
      ct->mutable_linear()->add_domain(0);
      ct->mutable_linear()->add_domain(kint64max);
      context->CanonicalizeLinearConstraint(ct);
      context->UpdateRuleStats("symmetry: added symmetry breaking inequality");
    }
  } else if (orbitope.size() > 1) {
    std::vector<int64_t> max_values(orbitope.size());
    for (int i = 0; i < orbitope.size(); ++i) {
      const int var = orbitope[i][0];
      const int64_t max = std::max(std::abs(context->MaxOf(var)),
                                   std::abs(context->MinOf(var)));
      max_values[i] = max;
    }
    constexpr int kMaxBits = 60;
    bool is_approximated;
    const std::vector<int64_t> coeffs = BuildInequalityCoeffsForOrbitope(
        max_values, (int64_t{1} << kMaxBits), &is_approximated);
    for (int i = 0; i + 1 < orbitope[0].size(); ++i) {
      ConstraintProto* ct = context->AddConstraint();
      auto* arg = ct->mutable_linear();
      for (int j = 0; j < orbitope.size(); ++j) {
        const int64_t coeff = coeffs[j];
        arg->add_vars(orbitope[j][i + 1]);
        arg->add_coeffs(coeff);
        arg->add_vars(orbitope[j][i]);
        arg->add_coeffs(-coeff);
        DCHECK_EQ(context->MaxOf(orbitope[j][i + 1]),
                  context->MaxOf(orbitope[j][i]));
        DCHECK_EQ(context->MinOf(orbitope[j][i + 1]),
                  context->MinOf(orbitope[j][i]));
      }
      arg->add_domain(0);
      arg->add_domain(kint64max);
      context->CanonicalizeLinearConstraint(ct);
      DCHECK(!PossibleIntegerOverflow(context->WorkingModel(), arg->vars(),
                                      arg->coeffs()));
    }
    context->UpdateRuleStats(
        absl::StrCat("symmetry: added linear ",
                     is_approximated ? "approximated " : "",
                     "inequality ordering orbitope columns"),
        orbitope[0].size());
    return kOk;
  }

  return kOk;
}

namespace {

std::vector<absl::Span<int>> GetCyclesAsSpan(
    SparsePermutationProto& permutation) {
  std::vector<absl::Span<int>> result;
  int start = 0;
  const int num_cycles = permutation.cycle_sizes().size();
  for (int i = 0; i < num_cycles; ++i) {
    const int size = permutation.cycle_sizes(i);
    result.push_back(
        absl::MakeSpan(&permutation.mutable_support()->at(start), size));
    start += size;
  }
  return result;
}

}  // namespace

void FilterOrbitOnUnusedOrFixedVariables(SymmetryProto* symmetry,
                                         PresolveContext* context) {
  std::vector<absl::Span<int>> cycles;
  int num_problematic_generators = 0;
  for (SparsePermutationProto& generator : *symmetry->mutable_permutations()) {
    // We process each cycle at once.
    // If all variables from a cycle are fixed to the same value, this is
    // fine and we can just remove the cycle.
    //
    // TODO(user): These are just basic checks and do not guarantee that we
    // properly kept this symmetry in the presolve.
    //
    // TODO(user): Deal with case where all variables in an orbit have been
    // found to be equivalent to each other. Or all variables have affine
    // representative, like if all domains were [0][2], we should have remapped
    // all such variables to Booleans.
    cycles = GetCyclesAsSpan(generator);
    bool problematic = false;

    int new_num_cycles = 0;
    const int old_num_cycles = cycles.size();
    for (int i = 0; i < old_num_cycles; ++i) {
      if (cycles[i].empty()) continue;
      const int reference_var = cycles[i][0];
      const Domain reference_domain = context->DomainOf(reference_var);
      const AffineRelation::Relation reference_relation =
          context->GetAffineRelation(reference_var);

      int num_affine_relations = 0;
      int num_with_same_representative = 0;

      int num_fixed = 0;
      int num_unused = 0;
      for (const int var : cycles[i]) {
        CHECK(RefIsPositive(var));
        if (context->DomainOf(var) != reference_domain) {
          context->UpdateRuleStats(
              "TODO symmetry: different domain in symmetric variables");
          problematic = true;
          break;
        }

        if (context->DomainOf(var).IsFixed()) {
          ++num_fixed;
          continue;
        }

        // If we have affine relations, we only support the case where they
        // are all the same.
        const auto affine_relation = context->GetAffineRelation(var);
        if (affine_relation == reference_relation) {
          ++num_with_same_representative;
        }
        if (affine_relation.representative != var) {
          ++num_affine_relations;
        }

        if (context->VariableIsNotUsedAnymore(var)) {
          ++num_unused;
          continue;
        }
      }

      if (problematic) break;

      if (num_fixed > 0) {
        if (num_fixed != cycles[i].size()) {
          context->UpdateRuleStats(
              "TODO symmetry: not all variables fixed in cycle");
          problematic = true;
          break;
        }
        continue;  // We can skip this cycle
      }

      if (num_affine_relations > 0) {
        if (num_with_same_representative != cycles[i].size()) {
          context->UpdateRuleStats(
              "TODO symmetry: not all variables have same representative");
          problematic = true;
          break;
        }
        continue;  // We can skip this cycle
      }

      // Note that the order matters.
      // If all have the same representative, we don't care about this one.
      if (num_unused > 0) {
        if (num_unused != cycles[i].size()) {
          context->UpdateRuleStats(
              "TODO symmetry: not all variables unused in cycle");
          problematic = true;
          break;
        }
        continue;  // We can skip this cycle
      }

      // Let's keep this cycle.
      cycles[new_num_cycles++] = cycles[i];
    }

    if (problematic) {
      ++num_problematic_generators;
      generator.clear_support();
      generator.clear_cycle_sizes();
      continue;
    }

    if (new_num_cycles < old_num_cycles) {
      cycles.resize(new_num_cycles);
      generator.clear_cycle_sizes();
      int new_support_size = 0;
      for (const absl::Span<int> cycle : cycles) {
        for (const int var : cycle) {
          generator.set_support(new_support_size++, var);
        }
        generator.add_cycle_sizes(cycle.size());
      }
      generator.mutable_support()->Truncate(new_support_size);
    }
  }

  if (num_problematic_generators > 0) {
    SOLVER_LOG(context->logger(), "[Symmetry] ", num_problematic_generators,
               " generators were problematic !! Fix.");
  }

  // Let's remove empty generators.
  int new_size = 0;
  const int old_size = symmetry->permutations().size();
  for (int i = 0; i < old_size; ++i) {
    if (symmetry->permutations(i).support().empty()) continue;
    if (new_size != i) {
      symmetry->mutable_permutations()->SwapElements(new_size, i);
    }
    ++new_size;
  }
  if (new_size != old_size) {
    symmetry->mutable_permutations()->DeleteSubrange(new_size,
                                                     old_size - new_size);
  }

  // Let's output the new statistics.
  // TODO(user): Avoid the reconversion.
  {
    const int num_vars = context->WorkingModel().variables().size();
    std::vector<std::unique_ptr<SparsePermutation>> generators;
    for (const SparsePermutationProto& perm : symmetry->permutations()) {
      generators.emplace_back(CreateSparsePermutationFromProto(num_vars, perm));
    }
    SOLVER_LOG(context->logger(),
               "[Symmetry] final processing #generators:", generators.size());
    const std::vector<int> orbits = GetOrbits(num_vars, generators);
    LogOrbitInformation(orbits, context->logger());
  }
}

}  // namespace sat
}  // namespace operations_research
