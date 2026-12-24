// Helpers for the isolated holdout runner. All indices and row types are
// checked before building the CP models used for independent witness checks.
#ifndef SATSUMA_HOLDOUT_BIP_H_
#define SATSUMA_HOLDOUT_BIP_H_
#include <cstdint>
#include <fstream>
#include <limits>
#include <string>
#include <vector>

#include "absl/log/check.h"
#include "ortools/sat/cp_model.pb.h"

namespace operations_research::sat::satsuma_ref {
inline void ReadBip(const std::string& file, CpModelProto* base,
                    CpModelProto* strong) {
  std::ifstream in(file);
  int n, main_rows, cuts;
  CHECK(in >> n >> main_rows >> cuts);
  CHECK_GT(n, 0);
  CHECK_GE(main_rows, 0);
  CHECK_GE(cuts, 0);
  std::vector<int64_t> ub(n);
  for (int i = 0; i < n; ++i) {
    CHECK(in >> ub[i]);
    CHECK_GT(ub[i], 0);
    auto* var = base->add_variables();
    var->add_domain(0);
    var->add_domain(ub[i]);
  }
  for (int i = 0; i < n; ++i) {
    int64_t coeff;
    CHECK(in >> coeff);
    if (coeff == 0) continue;
    base->mutable_objective()->add_vars(i);
    base->mutable_objective()->add_coeffs(coeff);
  }
  std::vector<int> seen(n, -1);
  for (int r = 0; r < main_rows + cuts; ++r) {
    char op;
    int size;
    int64_t rhs;
    CHECK(in >> op >> rhs >> size);
    CHECK(op == 'E' || op == 'L' || op == 'G');
    CHECK_GT(size, 0);
    auto* row = base->add_constraints()->mutable_linear();
    row->add_domain(op == 'L' ? std::numeric_limits<int64_t>::min() : rhs);
    row->add_domain(op == 'G' ? std::numeric_limits<int64_t>::max() : rhs);
    for (int i = 0; i < size; ++i) {
      int v;
      int64_t coeff;
      CHECK(in >> v >> coeff);
      CHECK_GE(v, 0);
      CHECK_LT(v, n);
      CHECK_NE(seen[v], r);
      CHECK_NE(coeff, 0);
      seen[v] = r;
      row->add_vars(v);
      row->add_coeffs(coeff);
    }
  }
  std::string trailing;
  CHECK(!(in >> trailing));
  *strong = *base;
  base->mutable_constraints()->DeleteSubrange(main_rows, cuts);
}
}  // namespace operations_research::sat::satsuma_ref
#endif
