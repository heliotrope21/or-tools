"""Build a separate experimental coloring presolver without editing the solver."""
from pathlib import Path
import sys


def change(s, old, new):
    if s.count(old) != 1:
        raise ValueError(f"Expected one insertion site for {old}")
    return s.replace(old, new)


def instrument(source, dest):
    code = Path(source).read_text()
    code = change(code, '#include "ortools/sat/coloring_cuts.h"',
                  '#include "ortools/sat/coloring_cuts.h"\n'
                  '#include "experiments/satsuma_ref/forced_bound/primal.h"')
    if "std::vector<int> first;" not in code:
        code = change(code, "struct Matrix {", "struct Matrix {\n  std::vector<int> first;")
        code = change(code, "    if (++n > kMaxVertices)",
                      "    matrix->first.push_back(vars.Get(0));\n    if (++n > kMaxVertices)")
    code = change(code, "  const double dtime = 1e-8", """  bool hint = false;
  if (forced_only && !clique && !odd && stats.lower_bound == m &&
      !cliques.empty()) {
    hint = coloring_experiment::TryHint(matrix, *cliques.begin(), context, &work);
  }
  const double dtime = 1e-8""")
    code = change(code, '" dtime=", dtime);', '" dtime=", dtime, " primal=", int(hint));')
    Path(dest).write_text(code)


if __name__ == "__main__":
    instrument(*sys.argv[1:])
