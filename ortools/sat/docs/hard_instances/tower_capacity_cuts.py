"""Compare threshold clauses and projected overload cuts for the tower benchmark."""

import argparse
from bisect import bisect_right
from collections import defaultdict
import hashlib
from itertools import accumulate, groupby
import json
from pathlib import Path
import re
import shlex
from tempfile import TemporaryDirectory

from reblock_prefix import clause, linear_constraint
from tower_fzn_window import with_window
from tower_shared import EFFECTIVE, load_data, read_power, verify_power


DATA_HASH = 'a1bd43990b806559dade3072cff67fc064eeea5485c4d3c632410690da0b363e'
ORIGINAL_HASH = '6dc0b8a346f83f667acb76f8e313e52873e8305a220504aa7271f3919bd902d3'
# The event-model proof with 20 unrestricted towers was rebuilt from
# tower_event_model.py. Ignore the compiler's path-dependent banner.
EVENT_WINDOW_FZN_HASH = '6b50909e04ae7715ff5e2254db3202d91868e4bc219cf441d89cc2c3c7233055'
EVENT_WINDOW_SPEC_HASH = '48f9693830fe3b587509e0a9b0a5dee8ba02f71b7beec2bedcfe0c85e8067211'
MAX_POWER = 10


class TowerData:
    def __init__(self, source):
        if hashlib.sha256(source.read_bytes()).hexdigest() != DATA_HASH:
            raise ValueError('expected the verified tower benchmark data')
        self.attenuation, self.capacity, self.demand, self.signal = load_data(source)
        self.rounded = [[int(a + 0.5) for a in row] for row in self.attenuation]
        self.levels = [[[a * EFFECTIVE[p] for p in range(MAX_POWER + 1)] for a in row]
                       for row in self.rounded]
        self.towers = range(len(self.capacity))
        self.min_cover = [
            [next((p for p in range(1, MAX_POWER + 1) if a * EFFECTIVE[p] >= self.signal), MAX_POWER + 1)
             for a in row] for row in self.attenuation
        ]
        self.lower = [1] * len(self.capacity)
        for row in self.min_cover:
            options = [t for t, p in enumerate(row) if p <= MAX_POWER]
            if len(options) == 1:
                t, = options
                self.lower[t] = max(self.lower[t], row[t])
        self.candidates = []
        for h, cover in enumerate(self.min_cover):
            choices = {}
            for t in self.towers:
                for p in range(max(cover[t], self.lower[t]), MAX_POWER + 1):
                    limits = self.winner_limits(h, t, p)
                    if all(q == t or limits[q] >= self.lower[q] for q in self.towers):
                        choices[t] = p
                        break
            if not choices:
                raise ValueError(f'no possible serving tower for handset {h + 1}')
            self.candidates.append(choices)

    def winner_limits(self, h, t, p):
        signal = self.levels[h][t][p]
        return tuple(MAX_POWER if q == t else bisect_right(strength, signal - int(q < t)) - 1
                     for q, strength in enumerate(self.levels[h]))

    def evaluate(self, powers):
        if len(powers) != len(self.capacity) or any(not lo <= p <= MAX_POWER
                                                   for lo, p in zip(self.lower, powers, strict=True)):
            raise ValueError('power assignment outside the verified domains')
        winners = [max(self.towers, key=lambda t: (row[t][powers[t]], -t)) for row in self.levels]
        attached = [[] for t in self.towers]
        invalid = []
        for h, t in enumerate(winners):
            attached[t].append(h)
            if powers[t] < self.min_cover[h][t]:
                invalid.append((h, t))
        loads = [sum(self.demand[h] for h in phones) for phones in attached]
        return attached, loads, invalid

    def minimize_powers(self, reference):
        attached, _, invalid = self.evaluate(reference)
        if invalid:
            raise ValueError('power normalization requires a covered assignment')
        powers = self.lower.copy()
        while True:
            updated = powers.copy()
            for t, phones in enumerate(attached):
                for h in phones:
                    rival = max(self.levels[h][q][powers[q]] + int(q < t)
                                for q in self.towers if q != t)
                    p = next(p for p in range(max(updated[t], self.min_cover[h][t]), reference[t] + 1)
                             if self.levels[h][t][p] >= rival)
                    updated[t] = p
            if updated == powers:
                break
            powers = updated
        if self.evaluate(powers)[0] != attached:
            raise ValueError('power normalization changed attachments')
        return powers


def negative(lit):
    return -lit - 1


class NativeModel:
    def __init__(self):
        self.variables = ['variables { name: "true" domain: [1, 1] }']
        self.rows = []

    def var(self, name, low=0, high=1):
        index = len(self.variables)
        self.variables.append(f'variables {{ name: "{name}" domain: [{low}, {high}] }}')
        return index

    def disjunction(self, lits):
        unique = set(lits)
        if 0 in unique or any(negative(lit) in unique for lit in unique):
            return
        self.rows.append(clause(sorted(unique - {-1})))

    def cardinality(self, lits, exact):
        kind = 'exactly_one' if exact else 'at_most_one'
        self.rows.append(f'constraints {{ {kind} {{ literals: {list(lits)} }} }}')

    def linear(self, name, terms, low, high, guard=None):
        if low > high:
            self.disjunction([] if guard is None else [negative(guard)])
        else:
            self.rows.append(linear_constraint(name, terms, low, high, guard))

    def body(self, objective, hint):
        lines = [*self.variables, *self.rows]
        if objective is not None:
            lines.append(objective)
        if hint:
            lines.append(f'solution_hint {{ vars: {list(hint)} values: {list(hint.values())} }}')
        return lines

    def write(self, path, objective, hint):
        path.write_text('\n'.join([f'name: "{path.stem}"', *self.body(objective, hint)]) + '\n')


def add_forced_winners(data, model, at_least, loads, good):
    """Use load that is unavoidable when at most one rival power is limited."""
    attachments, coverage, overloads = {}, {}, {}
    for t in data.towers:
        attach_by_phone = dict(loads[t])
        for p in range(data.lower[t], MAX_POWER + 1):
            unavoidable = 0
            by_rival = defaultdict(list)
            for h, weight in enumerate(data.demand):
                limits = data.winner_limits(h, t, p)
                rivals = tuple((q, cap) for q, cap in enumerate(limits) if cap < MAX_POWER)
                if len(rivals) > 1 or any(cap < data.lower[q] for q, cap in rivals):
                    continue
                minimum = data.min_cover[h][t]
                if p < minimum:
                    coverage.setdefault((t, minimum, rivals), p)
                else:
                    attachments.setdefault((t, attach_by_phone[h], rivals), p)
                if not rivals:
                    unavoidable += weight
                else:
                    q, cap = rivals[0]
                    by_rival[q].append((cap, weight))
            if unavoidable > data.capacity[t]:
                overloads.setdefault((t, ()), p)
                continue
            for q, demands in by_rival.items():
                total = unavoidable
                # At P[q] <= cap, all earlier entries also force attachment.
                for cap, weight in sorted(demands, reverse=True):
                    total += weight
                    if total > data.capacity[t]:
                        overloads.setdefault((t, ((q, cap),)), p)
                        break
    for (t, attach, rivals), p in attachments.items():
        model.disjunction([attach, negative(at_least(t, p)),
                           *(at_least(q, cap + 1) for q, cap in rivals)])
    for (t, minimum, rivals), p in coverage.items():
        model.disjunction([at_least(t, minimum), negative(at_least(t, p)),
                           *(at_least(q, cap + 1) for q, cap in rivals)])
    for (t, rivals), p in overloads.items():
        model.disjunction([negative(good[t]), negative(at_least(t, p)),
                           *(at_least(q, cap + 1) for q, cap in rivals)])
    print(f'{len(attachments)} forced attachment clauses, {len(coverage)} coverage clauses, '
          f'{len(overloads)} overload clauses')


def add_pair_conflicts(data, model, loads):
    """Two attachments must admit a common choice of both stations' powers."""
    pairs = conflicts = 0
    for t in data.towers:
        for q in range(t + 1, len(data.capacity)):
            slots = [(p, r) for p in range(data.lower[t], MAX_POWER + 1)
                     for r in range(data.lower[q], MAX_POWER + 1)]
            supports = []
            for station in (t, q):
                side = []
                for h, attach in loads[station]:
                    minimum = data.candidates[h][station]
                    levels = data.levels[h]
                    if station == t:
                        mask = sum(1 << i for i, (p, r) in enumerate(slots)
                                   if p >= minimum and levels[t][p] >= levels[q][r])
                    else:
                        mask = sum(1 << i for i, (p, r) in enumerate(slots)
                                   if r >= minimum and levels[q][r] > levels[t][p])
                    side.append((h, attach, mask))
                supports.append(side)
            left, right = supports
            groups = defaultdict(list)
            pair_conflicts = 0
            for h, attach, mask in left:
                blocked = [(k, other) for k, other, other_mask in right if not mask & other_mask]
                # The exactly-one row already excludes alternatives for one handset.
                distinct = sum(k != h for k, _ in blocked)
                if distinct:
                    groups[tuple(other for _, other in blocked)].append(attach)
                    pair_conflicts += distinct
            if not groups:
                continue
            pairs += 1
            conflicts += pair_conflicts
            for i, (blocked, triggers) in enumerate(groups.items()):
                if len(blocked) == 1:
                    guard, forbidden = blocked[0], triggers
                elif len(triggers) == 1:
                    guard, forbidden = triggers[0], blocked
                else:
                    # Either side may be empty in a solution. One flag suffices
                    # to ensure that the two sides cannot both be occupied.
                    guard = model.var(f'pair_conflict_{t}_{q}_{i}')
                    model.rows.append(f'constraints {{ enforcement_literal: {negative(guard)} '
                                      f'bool_and {{ literals: {[negative(v) for v in triggers]} }} }}')
                    forbidden = blocked
                model.rows.append(f'constraints {{ enforcement_literal: {guard} '
                                  f'bool_and {{ literals: {[negative(v) for v in forbidden]} }} }}')
    print(f'{conflicts} distinct handset conflicts between {pairs} pairs of stations')


def add_power_support(data, model, at_least, loads):
    """Require a reason why a station cannot lower its power one level."""
    count = 0
    for t in data.towers:
        reasons = []
        if data.lower[t] == MAX_POWER:
            continue
        for h, attachment in loads[t]:
            reason = model.var(f'power_support_{h}_{t}')
            model.disjunction([negative(reason), attachment])
            reasons.append(reason)
            # At the first permitted power this handset always justifies
            # the level. Above it, a rival must beat the reduced signal.
            for p in range(data.candidates[h][t] + 1, MAX_POWER + 1):
                before = data.winner_limits(h, t, p - 1)
                after = data.winner_limits(h, t, p)
                rivals = [at_least(q, old + 1) for q, (old, current) in enumerate(zip(before, after, strict=True))
                          if old < current]
                model.disjunction([negative(reason), negative(at_least(t, p)), at_least(t, p + 1), *rivals])
        model.cardinality([negative(at_least(t, data.lower[t] + 1)), *reasons], True)
        count += len(reasons)
    print(f'{count} candidate witnesses for retaining power levels')


def verify_proof_command(report, binary, input_arg):
    command = shlex.split((report.parent / 'command.txt').read_text())
    if (not command or Path(command[0]).name != binary or input_arg not in command
            or any(re.search(r'\bfix_variables_to_their_hinted_value\s*:\s*(true|1)\b', arg, re.I)
                   for arg in command)):
        raise ValueError('the proof must solve the complete branch without fixing hints')
    return command


def native_model_body(result):
    lines = Path(result['instance']).read_text().splitlines()
    if not lines[0].startswith('name:'):
        raise ValueError('expected a named native model')
    return [line for line in lines[1:] if not line.startswith('solution_hint {')]


def native_proof_response(report, result):
    command = verify_proof_command(report, 'sat_runner', f'--input={result["instance"]}')
    response = (report.parent / result['response']).resolve()
    inputs = [arg for arg in command if arg.startswith('--input=')]
    outputs = [arg for arg in command if arg.startswith('--output=')]
    if inputs != [f'--input={result["instance"]}'] or outputs != [f'--output={response}']:
        raise ValueError('the native proof must use the recorded input and response')
    return response.read_text()


def infeasible_body(report):
    result = json.loads(report.read_text())
    if result['status'] != 'INFEASIBLE' or result['returncode'] != 20:
        raise ValueError('every branch must have a completed CP-SAT infeasibility result')
    response = native_proof_response(report, result)
    if not re.search(r'^status: INFEASIBLE$', response, re.M):
        raise ValueError('the native response must certify infeasibility')
    return native_model_body(result)


def score_exclusion_body(report, score_floor):
    result = json.loads(report.read_text())
    if result['status'] == 'INFEASIBLE':
        return infeasible_body(report)
    result_codes = {'UNKNOWN': 0, 'FEASIBLE': 10, 'OPTIMAL': 10}
    if result_codes.get(result['status'], -1) != result['returncode']:
        raise ValueError('a score exclusion needs a completed CP-SAT bound result')
    response = native_proof_response(report, result)
    match = re.search(r'^status: (\w+)$', response, re.M)
    status = match[1] if match else 'UNKNOWN'
    bound = re.search(r'^best_objective_bound: (\d+)$', response, re.M)
    if status != result['status'] or not bound or bound[1] != result['bound'] or int(bound[1]) >= score_floor:
        raise ValueError('the checked score upper bound must be below the target')
    return native_model_body(result)


def verified_loss_lower(body, retained, reports):
    body = [line for line in body if not line.startswith('solution_hint {')]
    lower = 0
    for report in reports:
        lines = infeasible_body(report)
        branches = [line for line in lines if line.startswith('constraints { name: "retained_reference_handsets"')]
        if len(branches) != 1 or [
            line for line in lines if line != branches[0]
        ] != body:
            raise ValueError('the loss branch must differ only in its retained-handset constraint')
        domain = re.search(r'domain: \[(\d+), (\d+)\]', branches[0])
        low, high = map(int, domain.groups())
        if (not 0 <= low <= high <= len(retained) or len(retained) - high != lower
                or branches[0] != linear_constraint('retained_reference_handsets', retained, low, high)):
            raise ValueError('loss branches must cover consecutive intervals starting at zero')
        lower = len(retained) - low + 1
    return lower


def add_handset_counts(model, scoring, retained, score, lower, upper, lost_min, lost_max):
    gained = [lit for lit in scoring if lit not in retained]
    lost = model.var('lost_handsets', lost_min, lost_max)
    gain_min = max(0, lower - len(retained) + lost_min)
    gain_max = min(len(gained), upper - len(retained) + lost_max)
    if gain_min > gain_max:
        model.disjunction([])
        gain_min = gain_max = 0
    gain = model.var('gained_handsets', gain_min, gain_max)
    model.linear('lost_handsets', {**retained, lost: 1}, len(retained), len(retained))
    model.linear('gained_handsets', {**dict.fromkeys(gained, 1), gain: -1}, 0, 0)
    model.linear('score_change', {score: 1, gain: -1, lost: 1}, len(retained), len(retained))
    return gained, gain_min, gain_max


def change_objective(model, scoring, retained, score, lower, upper, lost_min, lost_max, metric):
    gained, gain_min, gain_max = add_handset_counts(
        model, scoring, retained, score, lower, upper, lost_min, lost_max)
    if metric == 'loss':
        return (f'objective {{ vars: {list(retained)} coeffs: {[-1] * len(retained)} '
                f'domain: [{lost_min - len(retained)}, {lost_max - len(retained)}] '
                f'offset: {len(retained)} scaling_factor: 1 }}')
    return (f'objective {{ vars: {gained} coeffs: {[-1] * len(gained)} '
            f'domain: [{-gain_max}, {-gain_min}] scaling_factor: -1 }}')


def verified_gain_lower(model, scoring, retained, score, lower, upper, lost_min, reports, overload_row=None):
    for report in reports:
        branch = NativeModel()
        branch.variables = model.variables.copy()
        branch.rows = model.rows.copy()
        kept = len(retained) - lost_min
        branch.linear('retained_reference_handsets', retained, kept, kept)
        objective = change_objective(branch, scoring, retained, score, lower, upper, lost_min, lost_min, 'gain')
        solved = infeasible_body(report)
        expected = branch.body(objective, {})
        if expected != solved and overload_row is not None:
            expected.insert(-1, overload_row)
        if expected != solved:
            raise ValueError(f'the gain proof must match the regenerated branch losing {lost_min} handsets')
        lost_min += 1
    return lost_min


def covered_by_retention_proof(expected, proved):
    """Check that the generated model only tightens the retained-handset domain."""
    pattern = re.compile(r'^(constraints \{ name: "retained_reference_handsets".*domain: )\[(\d+), (\d+)\] \} \}$')
    if len(expected) != len(proved):
        return False
    for current, prior in zip(expected, proved, strict=True):
        if current == prior:
            continue
        new, old = pattern.fullmatch(current), pattern.fullmatch(prior)
        if (not new or not old or new[1] != old[1]
                or not int(old[2]) <= int(new[2]) <= int(new[3]) <= int(old[3])):
            return False
    return True


def add_power_window(model, at_least, reference, radius, unrestricted, outside):
    violations = [
        lit
        for t, p in enumerate(reference)
        if t + 1 not in unrestricted
        for lit in (negative(at_least(t, p - radius)), at_least(t, p + radius + 1))
    ]
    if outside:
        model.disjunction(violations)
    else:
        for lit in violations:
            model.disjunction([negative(lit)])


def add_one_far_tower(data, model, at_least, reference, radius, unrestricted, escapes, loads,
                      *, good=None, served=None):
    """Keep exactly one window violation and prune attachments by its possible directions."""
    lower = [max(data.lower[t], p - radius) if t + 1 not in unrestricted else data.lower[t]
             for t, p in enumerate(reference)]
    upper = [min(MAX_POWER, p + radius) if t + 1 not in unrestricted else MAX_POWER
             for t, p in enumerate(reference)]
    violations = []
    scenarios = []
    for t in data.towers:
        if t + 1 in unrestricted:
            continue
        for lit, down in [(negative(at_least(t, lower[t])), True), (at_least(t, upper[t] + 1), False)]:
            if lit == -1:
                continue
            violations.append(lit)
            if escapes and t + 1 not in escapes:
                model.disjunction([negative(lit)])
                continue
            lo, hi = lower.copy(), upper.copy()
            if down:
                lo[t], hi[t] = data.lower[t], lower[t] - 1
            else:
                lo[t], hi[t] = upper[t] + 1, MAX_POWER
            scenarios.append((lit, lo, hi))
    model.cardinality(violations, True)

    possible = defaultdict(lambda: defaultdict(list))
    for t in data.towers:
        for h, attach in loads[t]:
            supporting = []
            for lit, lo, hi in scenarios:
                p = hi[t]
                if p < data.candidates[h][t]:
                    continue
                limits = data.winner_limits(h, t, p)
                if all(limit >= bound for limit, bound in zip(limits, lo, strict=True)):
                    supporting.append(lit)
                    if good is not None:
                        possible[lit][h].append(t)
            if len(supporting) < len(scenarios):
                model.disjunction([negative(attach), *supporting])

    if good is not None:
        for lit, _, _ in scenarios:
            add_scenario_load_bounds(data, model, lit, possible[lit], good, served)


def add_scenario_load_bounds(data, model, guard, possible, good, served):
    if len(possible) != len(data.demand):
        model.disjunction([negative(guard)])
        return
    candidates = defaultdict(set)
    mandatory = defaultdict(set)
    for h, towers in possible.items():
        for t in towers:
            candidates[t].add(h)
        if len(towers) == 1:
            mandatory[towers[0]].add(h)
    for t in data.towers:
        capacity = data.capacity[t]
        required = sum(data.demand[h] for h in mandatory[t])
        if required > capacity:
            model.disjunction([negative(guard), negative(good[t])])
        elif sum(data.demand[h] for h in candidates[t]) <= capacity:
            model.disjunction([negative(guard), good[t]])
        elif mandatory[t]:
            optional = sorted(data.demand[h] for h in candidates[t] - mandatory[t])
            count = len(mandatory[t]) + bisect_right(list(accumulate(optional)), capacity - required)
            terms = {v: 1 for h, v in served[t] if h in candidates[t]}
            model.linear(f'conditional_served_{t}', {**terms, good[t]: -count}, -count, 0, guard)


def literal_count_expression(literals):
    offset = sum(lit < 0 for lit in literals)
    terms = {negative(lit) if lit < 0 else lit: -1 if lit < 0 else 1 for lit in literals}
    return terms, offset


def constrain_literal_count(model, name, literals, lower, upper):
    terms, offset = literal_count_expression(literals)
    model.linear(name, terms, lower - offset, upper - offset)


def complete_far_directions(down, up, missing_down, missing_up, required):
    """Check whether disjoint down/up selections can fill the remaining counts."""
    def enough(down, up, count_down, count_up):
        return (down.bit_count() >= count_down and up.bit_count() >= count_up
                and (down | up).bit_count() >= count_down + count_up)

    if min(missing_down, missing_up) < 0 or not enough(down, up, missing_down, missing_up):
        return False
    if not required:
        return True
    for candidates, count_down, count_up in (
        (down & required, missing_down - 1, missing_up),
        (up & required, missing_down, missing_up - 1),
    ):
        if min(count_down, count_up) < 0:
            continue
        while candidates:
            reserved = candidates & -candidates
            if enough(down & ~reserved, up & ~reserved, count_down, count_up):
                return True
            candidates ^= reserved
    return False


def group_down_quotas(total, down, within):
    return range(max(0, down - (total - within)), min(down, within) + 1)


def fits_group_departures(down, up, missing_down, missing_up, group, missing_group, missing_group_down=None):
    if min(missing_down, missing_up, missing_group) < 0:
        return False
    choices = (group_down_quotas(missing_down + missing_up, missing_down, missing_group)
               if missing_group_down is None else (missing_group_down,))
    for group_down in choices:
        group_up = missing_group - group_down
        if (complete_far_directions(down & group, up & group, group_down, group_up, 0)
                and complete_far_directions(down & ~group, up & ~group,
                                            missing_down - group_down, missing_up - group_up, 0)):
            return True
    return False


def fits_far_directions(limits, lower, upper, can_move_down, required, t, p, count, down_count,
                        group_count=None, group_down_count=None):
    forced_down = sum(1 << q for q, limit in enumerate(limits) if limit < lower[q])
    if p < lower[t]:
        forced_down |= 1 << t
    forced_up = 1 << t if p > upper[t] else 0
    occupied = forced_down | forced_up | (1 << t)
    optional_up = sum(1 << q for q, limit in enumerate(limits) if limit > upper[q])
    allowed_down, allowed_up = can_move_down & ~occupied, optional_up & ~occupied
    remaining_down = down_count - forced_down.bit_count()
    remaining_up = count - down_count - forced_up.bit_count()
    if group_count is not None:
        remaining_group = group_count - ((forced_down | forced_up) & required).bit_count()
        remaining_group_down = (None if group_down_count is None
                                else group_down_count - (forced_down & required).bit_count())
        return fits_group_departures(allowed_down, allowed_up, remaining_down, remaining_up,
                                     required, remaining_group, remaining_group_down)
    return complete_far_directions(
        allowed_down, allowed_up, remaining_down, remaining_up,
        required if not required & (forced_down | forced_up) else 0)


def far_thresholds(data, at_least, reference, radius, unrestricted):
    lower = [max(data.lower[t], p - radius) if t + 1 not in unrestricted else data.lower[t]
             for t, p in enumerate(reference)]
    upper = [min(MAX_POWER, p + radius) if t + 1 not in unrestricted else MAX_POWER
             for t, p in enumerate(reference)]
    literals = [(t + 1, lit) for t in data.towers
                for lit in (negative(at_least(t, lower[t])), at_least(t, upper[t] + 1)) if lit != -1]
    return lower, upper, literals


def add_far_count(model, literals, lower, upper, required):
    constrain_literal_count(model, 'far_tower_count', [lit for _, lit in literals], lower, upper)
    if required:
        model.disjunction([lit for t, lit in literals if t in required])


def add_minimum_far_cuts(model, total, down, within, minimum, maximum, directions, groups):
    allowed = [(d, minimum - d, g, minimum - g)
               for d in range(minimum + 1) for g in range(1, minimum + 1)
               if (minimum, d) not in directions and (minimum, d, g) not in groups]
    if not allowed:
        return
    forms = (
        ('downward', {down: 1}, 0),
        ('upward', {total: 1, down: -1}, 0),
        ('inside_group', {within: 1}, 1),
        ('outside_group', {total: 1, within: -1}, 0),
    )
    bounds = [min(row[i] for row in allowed) for i in range(len(forms))]
    for i, (name, terms, baseline) in enumerate(forms):
        if bounds[i] > baseline:
            add_minimum_far_cut(model, name, total, terms, minimum, maximum, bounds[i], baseline)
    for i in (0, 1):
        for j in (2, 3):
            bound = min(row[i] + row[j] for row in allowed)
            if bound > bounds[i] + bounds[j]:
                left, a, lower_a = forms[i]
                right, b, lower_b = forms[j]
                terms = dict(a)
                for v, coeff in b.items():
                    terms[v] = terms.get(v, 0) + coeff
                add_minimum_far_cut(model, f'{left}_{right}', total, terms, minimum, maximum,
                                    bound, lower_a + lower_b)


def add_minimum_far_cut(model, name, total, terms, minimum, maximum, bound, baseline):
    # Adding one departure pays the difference between the conditional
    # minimum and the bound valid for all larger totals.
    strength = bound - baseline
    terms = {**terms, total: terms.get(total, 0) + strength}
    upper = maximum * sum(max(0, coeff) for coeff in terms.values())
    model.linear(f'{name}_or_more_departures', terms, bound + strength * minimum, upper)


def exclude_far_cases(model, literals, minimum, maximum, required, excluded_directions, excluded_groups):
    total = model.var('total_departures', minimum, maximum)
    down = model.var('downward_departures', 0, maximum)
    counts = [
        ('total_departures', total, [lit for _, lit in literals]),
        ('downward_departures', down, [lit for _, lit in literals if lit < 0]),
    ]
    if excluded_groups:
        within = model.var('required_group_departures', 1, len(required))
        counts.append(('required_group_departures', within, [lit for t, lit in literals if t in required]))
    for name, count, group in counts:
        terms, offset = literal_count_expression(group)
        terms[count] = -1
        model.linear(name, terms, -offset, -offset)
    if excluded_directions:
        values = [value for pair in sorted(excluded_directions) for value in pair]
        model.rows.append(f'constraints {{ table {{ vars: [{total}, {down}] values: {values} negated: true }} }}')
    if excluded_groups:
        values = [value for triple in sorted(excluded_groups) for value in triple]
        model.rows.append(
            f'constraints {{ table {{ vars: [{total}, {down}, {within}] values: {values} negated: true }} }}')
        add_minimum_far_cuts(model, total, down, within, minimum, maximum, excluded_directions, excluded_groups)


def merge_far_exclusions(minimum, directions, groups, required_size, other_size):
    directions = set(directions)
    for total, down in {(total, down) for total, down, _ in groups}:
        lower = max(1, total - other_size)
        upper = min(total, required_size)
        if all((total, down, within) in groups for within in range(lower, upper + 1)):
            directions.add((total, down))
    while all((minimum, down) in directions for down in range(minimum + 1)):
        minimum += 1
    return (minimum,
            {pair for pair in directions if pair[0] >= minimum},
            {triple for triple in groups if triple[0] >= minimum and triple[:2] not in directions})


def add_exact_far_count(data, model, at_least, reference, radius, unrestricted, count, required, loads,
                        down_count=None, group_count=None, group_down_count=None):
    lower, upper, literals = far_thresholds(data, at_least, reference, radius, unrestricted)
    add_far_count(model, literals, count, count, required)
    if down_count is not None:
        constrain_literal_count(model, 'far_down_count',
                                [lit for _, lit in literals if lit < 0], down_count, down_count)
    if group_count is not None:
        constrain_literal_count(model, 'required_far_count',
                                [lit for t, lit in literals if t in required], group_count, group_count)
        if group_count == count:
            for t, lit in literals:
                if t not in required:
                    model.disjunction([negative(lit)])
    if group_down_count is not None:
        # The four sets are disjoint. Separate equalities let each quota propagate directly.
        group_up_count = group_count - group_down_count
        for name, inside, down, quota in (
            ('required_down_count', True, True, group_down_count),
            ('required_up_count', True, False, group_up_count),
            ('outside_down_count', False, True, down_count - group_down_count),
            ('outside_up_count', False, False, count - down_count - group_up_count),
        ):
            subset = [lit for t, lit in literals if (t in required) == inside and (lit < 0) == down]
            constrain_literal_count(model, name, subset, quota, quota)
    can_move_down = sum(1 << t for t in data.towers if data.lower[t] < lower[t])
    required_mask = sum(1 << (t - 1) for t in required)

    for t in data.towers:
        for h, attach in loads[t]:
            impossible = []
            for p in range(data.candidates[h][t], MAX_POWER + 1):
                limits = data.winner_limits(h, t, p)
                # A rival unable to stay in its window must move down.
                needed = {q + 1 for q, limit in enumerate(limits) if limit < lower[q]}
                if not lower[t] <= p <= upper[t]:
                    needed.add(t + 1)
                if (any(limit < minimum for limit, minimum in zip(limits, data.lower, strict=True))
                        or len(needed) > count
                        or (required and len(needed) == count and needed.isdisjoint(required))
                        or (down_count is not None and not fits_far_directions(
                            limits, lower, upper, can_move_down, required_mask, t, p, count, down_count,
                            group_count, group_down_count))):
                    impossible.append(p)
            for _, block in groupby(enumerate(impossible), key=lambda item: item[1] - item[0]):
                levels = [p for _, p in block]
                model.disjunction([negative(attach), negative(at_least(t, levels[0])),
                                   at_least(t, levels[-1] + 1)])


def add_capacity_count_bounds(data, model, at_least, good, served, loads, scoring, retained):
    previously_unscored = {h for h, literal in enumerate(scoring) if literal not in retained}
    for t in data.towers:
        capacity = data.capacity[t]
        powers = range(data.lower[t], MAX_POWER + 1)
        gained = [(h, v) for h, v in served[t] if h in previously_unscored]
        groups = [('served', served[t]), ('gained', gained)]
        for name, group in groups:
            terms = {v: 1 for _, v in group}
            counts = [
                bisect_right(list(accumulate(sorted(
                    data.demand[h] for h, _ in group if data.candidates[h][t] <= p
                ))), capacity)
                for p in powers
            ]
            if counts[-1] < len(group):
                model.linear(f'{name}_count_{t}', {**terms, good[t]: -counts[-1]}, -counts[-1], 0)
            if counts[0] < counts[-1]:
                # Each threshold contributes the increase in the count bound.
                levels = {at_least(t, p): before - after for p, before, after
                          in zip(range(data.lower[t] + 1, MAX_POWER + 1), counts[:-1], counts[1:], strict=True)
                          if before != after}
                model.linear(f'{name}_count_by_power_{t}', {**terms, good[t]: -counts[0], **levels}, -counts[-1], 0)
        rejected = {**{v: 1 for _, v in loads[t]}, **{v: -1 for _, v in served[t]}}
        weights = sorted((data.demand[h] for h, _ in loads[t]), reverse=True)
        min_overloaded = bisect_right(list(accumulate(weights)), capacity) + 1
        model.linear(f'overload_count_{t}', {**rejected, good[t]: min_overloaded},
                     min_overloaded, len(weights) + min_overloaded)
        first_overload = next((p for p in powers if sum(data.demand[h] for h, _ in loads[t]
                                                       if data.candidates[h][t] <= p) > capacity), MAX_POWER + 1)
        model.disjunction([good[t], at_least(t, first_overload)])


def write_model(data, output, lower, upper, exact, cuts, *, reference=None, shared=False, direct=False,
                balanced_load=False, handset_score=False, lost_reference=None, forced_winners=False,
                loss_proofs=(), metric='score', minimal_power=False, gain_proofs=(),
                overload_mask=None, new_overloads=None, new_overload_proofs=(),
                score_counts=False, target_score=None, power_window=None, capacity_counts=False,
                escape_towers=None, far_load_bounds=False, exact_far_count=None, required_far=(),
                far_down_count=None, minimum_far_count=None, feasibility_only=False, excluded_far_directions=(),
                required_far_count=None, excluded_far_groups=(), required_down_count=None, pair_conflicts=False,
                additional_windows=()):
    model = NativeModel()
    levels = {}
    hint = {}
    for t in data.towers:
        for p in range(data.lower[t] + 1, MAX_POWER + 1):
            levels[t, p] = model.var(f'power_{t}_ge_{p}')
            if reference is not None:
                hint[levels[t, p]] = int(reference[t] >= p)

    def at_least(t, p):
        if p <= data.lower[t]:
            return 0
        if p > MAX_POWER:
            return -1
        return levels[t, p]

    for (t, p), lit in levels.items():
        model.disjunction([negative(lit), at_least(t, p - 1)])

    def comparison(t, q, limits, minimum, guard):
        for i, cap in enumerate(limits):
            # The strictest applicable upper limit is the current power's
            # limit. Equal consecutive limits need just one clause.
            if cap < MAX_POWER and (i + 1 == len(limits) or cap != limits[i + 1]):
                model.disjunction([negative(guard), at_least(t, minimum + i + 1),
                                   negative(at_least(q, cap + 1))])

    profiles = defaultdict(list)
    good = [model.var(f'good_{t}') for t in data.towers]
    overload_row = None
    if overload_mask is not None:
        # R counts recoveries, N counts new overloads. The original
        # FlatZinc proofs establish R + 2*N >= 2.
        terms = {good[t]: 1 if was_bad else -2 for t, was_bad in enumerate(overload_mask)}
        old_good = [good[t] for t, was_bad in enumerate(overload_mask) if not was_bad]
        overload_row = linear_constraint('outside_closed_overload_masks', terms,
                                         2 - 2 * len(old_good), sum(overload_mask))
    served = [[] for t in data.towers]
    loads = [[] for t in data.towers]
    scoring = []
    forced_load = [0] * len(good)
    unique = set()
    for h, choices in enumerate(data.candidates):
        attachments = []
        service_choices = []
        if not exact:
            model.disjunction([at_least(t, p) for t, p in choices.items()])
            if len(choices) == 1:
                t, = choices
                forced_load[t] += data.demand[h]
                unique.add(h)
        for t, p_min in choices.items():
            service = model.var(f'serve_{h}_{t}')
            attach = model.var(f'attach_{h}_{t}') if exact else service
            attachments.append(attach)
            model.disjunction([negative(attach), at_least(t, p_min)])
            minimum = data.lower[t] if shared else p_min
            limits = [data.winner_limits(h, t, p) for p in range(minimum, MAX_POWER + 1)]
            for q, rival in enumerate(zip(*limits, strict=True)):
                if rival[p_min - minimum] >= MAX_POWER:
                    continue
                if shared:
                    profiles[t, q, rival].append((attach, p_min))
                else:
                    comparison(t, q, rival, p_min, attach)
            model.disjunction([negative(service), good[t]])
            if exact:
                model.disjunction([negative(service), attach])
                model.disjunction([negative(attach), negative(good[t]), service])
            served[t].append((h, service))
            loads[t].append((h, attach))
            service_choices.append(service)
        model.cardinality(attachments, exact)
        if handset_score:
            connected = model.var(f'connected_{h}')
            model.cardinality([*service_choices, negative(connected)], True)
            scoring.append(connected)
    shared_profiles = 0
    for (t, q, limits), watchers in profiles.items():
        if len(watchers) == 1:
            lit, minimum = watchers[0]
            comparison(t, q, limits[minimum - data.lower[t]:], minimum, lit)
            continue
        minimum = min(p for _, p in watchers)
        shared_profiles += 1
        test = model.var(f'comparison_{shared_profiles}')
        comparison(t, q, limits[minimum - data.lower[t]:], minimum, test)
        for lit, _ in watchers:
            model.disjunction([negative(lit), test])
    for t in data.towers:
        terms = {v: data.demand[h] for h, v in loads[t] if h not in unique}
        if balanced_load:
            # A selected attachment contributes to exactly one of the two
            # loads. The score gates already enforce service <= attachment.
            serviced_load = {v: data.demand[h] for h, v in served[t]}
            model.linear(f'good_load_{t}', {**serviced_load, good[t]: -data.capacity[t]},
                         -data.capacity[t], 0)
            rejected_load = {**terms, **{v: -w for v, w in serviced_load.items()}}
            model.linear(f'overloaded_load_{t}', {**rejected_load, good[t]: data.capacity[t] + 1},
                         data.capacity[t] + 1, sum(terms.values()) + data.capacity[t] + 1)
        else:
            model.linear(f'capacity_{t}', terms, 0, data.capacity[t] - forced_load[t], good[t])
        if exact and not balanced_load:
            model.linear(f'overloaded_{t}', terms, data.capacity[t] + 1, sum(terms.values()), negative(good[t]))
        if not exact:
            model.disjunction([negative(good[t]), *(lit for _, lit in served[t])])

    if forced_winners:
        add_forced_winners(data, model, at_least, loads, good)

    for entry in cuts:
        t, p, phones = entry['tower'], entry['power'], entry['phones']
        if (t not in data.towers or not data.lower[t] <= p <= MAX_POWER
                or not phones or len(set(phones)) != len(phones)
                or any(not 0 <= h < len(data.demand) for h in phones)):
            raise ValueError('malformed attachment cut')
        profiles = [data.winner_limits(h, t, p) for h in phones]
        rivals = [at_least(q, min(group) + 1) for q, group in enumerate(zip(*profiles, strict=True))]
        common = [negative(at_least(t, p)), *rivals]
        if entry['kind'] == 'capacity':
            if sum(data.demand[h] for h in phones) <= data.capacity[t]:
                raise ValueError('the proposed cover does not exceed capacity')
            model.disjunction([negative(good[t]), *common])
        elif entry['kind'] == 'coverage' and len(phones) == 1:
            model.disjunction([*common, at_least(t, data.min_cover[phones[0]][t])])
        else:
            raise ValueError('invalid coverage cut')

    score = model.var('score', lower, upper)
    objective_vars = scoring if handset_score else [lit for group in served for _, lit in group]
    terms = dict.fromkeys(objective_vars, 1)
    terms[score] = -1
    model.linear('score', terms, 0, 0)
    retained = {}
    if lost_reference is not None or loss_proofs or gain_proofs or metric != 'score' or score_counts or capacity_counts:
        attached, load, invalid = data.evaluate(reference)
        if invalid:
            raise ValueError('a covered reference assignment is required')
        retained = {scoring[h]: 1 for t in data.towers if load[t] <= data.capacity[t] for h in attached[t]}
    lost_min, lost_max = 0, len(retained)
    if lost_reference is not None:
        lost_min, lost_max = lost_reference
        if not 0 <= lost_min <= lost_max <= len(retained):
            raise ValueError('invalid range of lost reference handsets')
        model.linear('retained_reference_handsets', retained, len(retained) - lost_max, len(retained) - lost_min)
    if direct:
        objective = (f'objective {{ vars: {objective_vars} coeffs: {[-1] * len(objective_vars)} '
                     f'domain: [{-upper}, {-lower}] scaling_factor: -1 }}')
    else:
        objective = f'objective {{ vars: [{score}] coeffs: [-1] scaling_factor: -1 }}'
    if loss_proofs:
        lost_min = verified_loss_lower(model.body(objective, hint), retained, loss_proofs)
    if gain_proofs:
        lost_min = verified_gain_lower(model, scoring, retained, score, lower, upper, lost_min, gain_proofs,
                                       overload_row)
    if loss_proofs or gain_proofs:
        model.linear('retained_reference_handsets', retained, 0, len(retained) - lost_min)
        print(f'Minimum loss after verifying closed branches: {lost_min}')
    if metric != 'score' and lost_min <= lost_max:
        objective = change_objective(model, scoring, retained, score, lower, upper, lost_min, lost_max, metric)
    if minimal_power:
        add_power_support(data, model, at_least, loads)
    if overload_row is not None:
        model.rows.append(overload_row)
        old_good_terms = dict.fromkeys(old_good, 1)
        if new_overloads is not None:
            min_new, max_new = new_overloads
            if not 0 <= min_new <= max_new <= len(old_good):
                raise ValueError('invalid interval of newly overloaded towers')
            model.linear('still_not_overloaded', old_good_terms,
                         len(old_good) - max_new, len(old_good) - min_new)
        for count, report in enumerate(new_overload_proofs):
            kept = len(old_good) - count
            fixed = linear_constraint('still_not_overloaded', old_good_terms, kept, kept)
            expected = model.body(objective, {})
            expected.insert(-1, fixed)
            if not covered_by_retention_proof(expected, infeasible_body(report)):
                raise ValueError(f'the overload proof must solve this model with {count} new overloads')
        if new_overload_proofs:
            model.linear('still_not_overloaded', old_good_terms, 0, len(old_good) - len(new_overload_proofs))
    if target_score is not None:
        model.linear('target_score', {score: 1}, target_score, target_score)
    if score_counts and lost_min <= lost_max:
        add_handset_counts(model, scoring, retained, score,
                           lower if target_score is None else target_score,
                           upper if target_score is None else target_score, lost_min, lost_max)
    if escape_towers is not None:
        radius, unrestricted, _ = power_window
        add_one_far_tower(data, model, at_least, reference, radius, unrestricted, escape_towers, loads,
                          good=good if far_load_bounds else None, served=served)
    elif exact_far_count is not None:
        radius, unrestricted, _ = power_window
        add_exact_far_count(data, model, at_least, reference, radius, unrestricted, exact_far_count,
                            required_far, loads, far_down_count, required_far_count, required_down_count)
    elif minimum_far_count is not None:
        radius, unrestricted, _ = power_window
        _, _, literals = far_thresholds(data, at_least, reference, radius, unrestricted)
        maximum = len(data.towers) - len(unrestricted)
        add_far_count(model, literals, minimum_far_count, maximum, required_far)
        if excluded_far_directions or excluded_far_groups:
            exclude_far_cases(model, literals, minimum_far_count, maximum, required_far,
                              excluded_far_directions, excluded_far_groups)
    elif power_window is not None:
        add_power_window(model, at_least, reference, *power_window)
    for radius, unrestricted in additional_windows:
        add_power_window(model, at_least, reference, radius, unrestricted, True)
    if capacity_counts:
        add_capacity_count_bounds(data, model, at_least, good, served, loads, scoring, retained)
    if pair_conflicts:
        add_pair_conflicts(data, model, loads)
    model.write(output, None if feasibility_only else objective, hint)
    print(f'{len(model.variables)} variables, {len(model.rows)} rows, '
          f'{sum(map(len, data.candidates))} candidate attachments, '
          f'{len(unique)} mandatory attachments, {len(cuts)} extra cuts, {shared_profiles} shared profiles')


def read_native_solution(report, data):
    result = json.loads(report.read_text())
    if result['status'] not in ('FEASIBLE', 'OPTIMAL') or result['returncode'] != 10:
        raise ValueError('a completed trial with a native solution is required')
    model = Path(result['instance']).read_text()
    names = re.findall(r'^variables \{ name: "([^"]+)"', model, re.M)
    response = (report.parent / result['response']).read_text()
    solution = dict(zip(names, map(int, re.findall(r'^solution: (-?\d+)$', response, re.M)), strict=True))
    power = [max([data.lower[t], *(p for p in range(data.lower[t] + 1, MAX_POWER + 1)
                                   if solution[f'power_{t}_ge_{p}'])]) for t in data.towers]
    return power, [t for t in data.towers if solution[f'good_{t}']], solution['score']


def cover(data, t, p, phones):
    limits = {h: data.winner_limits(h, t, p) for h in phones}
    joint = [MAX_POWER] * len(data.capacity)
    remaining = set(phones)
    selected = []
    weight = 0
    while weight <= data.capacity[t]:
        def order(h):
            cost = sum(max(0, cap - limit) for cap, limit in zip(joint, limits[h], strict=True))
            return cost / data.demand[h], -data.demand[h], h

        h = min(remaining, key=order)
        selected.append(h)
        remaining.remove(h)
        weight += data.demand[h]
        joint = list(map(min, zip(joint, limits[h], strict=True)))
    return sorted(selected)


def refine(data, report, cuts, destination, powers_path):
    powers, chosen, score = read_native_solution(report, data)
    attached, loads, invalid = data.evaluate(powers)
    actual = sum(len(group) for t, group in enumerate(attached) if loads[t] <= data.capacity[t])
    if not invalid:
        verify = verify_power(data.attenuation, data.rounded, data.capacity, data.demand, data.signal, powers)
        if verify != actual:
            raise ValueError('power evaluator mismatch')
        powers_path.write_text(f'power = {powers};\n')
    added = []
    for t in chosen:
        if loads[t] > data.capacity[t]:
            for p in range(data.lower[t], powers[t] + 1):
                candidates = [h for h in attached[t] if all(
                    powers[q] <= cap for q, cap in enumerate(data.winner_limits(h, t, p)))]
                if sum(data.demand[h] for h in candidates) > data.capacity[t]:
                    added.append({'kind': 'capacity', 'tower': t, 'power': p,
                                  'phones': cover(data, t, p, candidates)})
    for h, t in invalid:
        added.append({'kind': 'coverage', 'tower': t, 'power': powers[t], 'phones': [h]})
    merged = {json.dumps(entry, sort_keys=True): entry for entry in [*cuts, *added]}
    destination.write_text(json.dumps(list(merged.values()), indent=2) + '\n')
    print(f'Projected score {score}, original score {actual if not invalid else "invalid"}, '
          f'{len(chosen)} scoring towers, {len(invalid)} uncovered, {len(merged) - len(cuts)} new cuts')


def original_model(original, output, lower, upper, powers=None, overloaded=None, changes=(0, 0),
                   outside=False):
    contents = original.read_bytes()
    if hashlib.sha256(contents).hexdigest() != ORIGINAL_HASH:
        raise ValueError('expected the selected original FlatZinc')
    model, count = re.subn(r'^var 0\.\.300(: objective:: is_defined_var;)$',
                           rf'var {lower}..{upper}\1', contents.decode(), flags=re.M)
    if count != 1:
        raise ValueError('cannot find objective domain')
    rows = []
    if powers is not None:
        match = re.search(r'^array \[1\.\.50\] of var int: power[^=]+ = \[([^]]+)\];', model, re.M)
        variables = match[1].split(',')
        if len(variables) != len(powers):
            raise ValueError('power assignment has the wrong dimension')
        rows.extend(f'constraint int_eq({v},{p});' for v, p in zip(variables, powers, strict=True))
    if overloaded is not None:
        match = re.search(r'^array \[1\.\.50\] of var bool: overloaded = \[([^]]+)\];', model, re.M)
        variables = match[1].split(',')
        recovered, newly_overloaded = changes
        if outside:
            # The fixed mask and the mask with exactly one recovery have
            # been excluded. Thus 2 * newly_overloaded + recovered >= 2.
            coefficients = ','.join('1' if flag else '-2' for flag in overloaded)
            rows.append(f'constraint bool_lin_le([{coefficients}],[{",".join(variables)}],'
                        f'{sum(overloaded)-2});')
        elif recovered == newly_overloaded == 0:
            rows.extend(f'constraint bool_eq({v},{str(flag).lower()});'
                        for v, flag in zip(variables, overloaded, strict=True))
        else:
            for was_overloaded, change in ((False, newly_overloaded), (True, recovered)):
                group = [v for v, flag in zip(variables, overloaded, strict=True) if flag == was_overloaded]
                count = len(group) - change if was_overloaded else change
                if count == 0 or count == len(group):
                    flag = 'true' if count else 'false'
                    rows.extend(f'constraint bool_eq({v},{flag});' for v in group)
                else:
                    coeffs = ','.join(['1'] * len(group))
                    rows.append(f'constraint bool_lin_eq([{coeffs}],[{",".join(group)}],{count});')
    if rows:
        before, solve = model.split('\nsolve ', 1)
        model = before + '\n' + '\n'.join(rows) + '\nsolve ' + solve
    output.write_text(model)


def verify_closed_masks(original, overloaded, reports):
    with TemporaryDirectory() as folder:
        model = Path(folder) / 'branch.fzn'
        for changes, report in zip(((0, 0), (1, 0)), reports, strict=True):
            result = json.loads(report.read_text())
            original_model(original, model, 214, 219, overloaded=overloaded, changes=changes)
            if (result['status'] != 'INFEASIBLE' or result['returncode'] != 0
                    or Path(result['instance']).read_bytes() != model.read_bytes()):
                raise ValueError('expected a completed proof of the regenerated overload branch')
            verify_proof_command(report, 'fzn-cp-sat', result['instance'])
            log = (report.parent / result['log']).read_text()
            if not re.search(r'^%% status: INFEASIBLE$', log, re.M):
                raise ValueError('the CP-SAT log must report infeasibility')


def flatzinc_body(contents):
    return re.sub(rb'\A(?:%[^\n]*\n)*\n?', b'', contents)


def verify_power_window(source, report, reference, radius, unrestricted, lower):
    contents = source.read_bytes()
    result = json.loads(report.read_text())
    if (result['status'] != 'OPTIMAL' or result['returncode'] != 0
            or result['objective'] != result['bound'] or not result['objective']
            or not re.fullmatch(r'\d+', result['objective']) or int(result['objective']) >= lower):
        raise ValueError('the CP-SAT report must prove the optimum of this exact power window below the cutoff')
    recorded = Path(result['instance']).read_bytes()
    if hashlib.sha256(contents).hexdigest() == ORIGINAL_HASH:
        expected = with_window(contents.decode(), reference, radius, unrestricted).encode()
    else:
        spec = repr((reference, radius, sorted(unrestricted))).encode()
        expected = flatzinc_body(contents)
        if (hashlib.sha256(spec).hexdigest() != EVENT_WINDOW_SPEC_HASH
                or hashlib.sha256(expected).hexdigest() != EVENT_WINDOW_FZN_HASH):
            raise ValueError('expected the known event FlatZinc and its certified power window')
        recorded = flatzinc_body(recorded)
    if recorded != expected:
        raise ValueError('the CP-SAT proof must use the regenerated window instance')
    verify_proof_command(report, 'fzn-cp-sat', result['instance'])
    log = (report.parent / result['log']).read_text()
    for key, value in [('status', 'OPTIMAL'), ('objective', result['objective']), ('best_bound', result['bound'])]:
        if not re.search(rf'^%% {key}: {value}$', log, re.M):
            raise ValueError('the CP-SAT window log does not match the reported optimum')


def verify_native_branch(report, data, lower, upper, exact, cuts, options, *, score_floor=None, **restrictions):
    recorded = infeasible_body(report) if score_floor is None else score_exclusion_body(report, score_floor)
    with TemporaryDirectory() as folder:
        witness = Path(folder) / 'branch.pbtxt'
        write_model(data, witness, lower, upper, exact, cuts, **options, **restrictions)
        expected = [line for line in witness.read_text().splitlines()[1:]
                    if not line.startswith('solution_hint {')]
        if expected != recorded:
            raise ValueError(f'the proof must match the regenerated full-interval branch: {report}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('data', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--lower', type=int, default=214)
    parser.add_argument('--upper', type=int, default=219)
    parser.add_argument('--reference', type=Path)
    parser.add_argument('--cuts', type=Path)
    parser.add_argument('--shared', action='store_true', help='Factor identical monotone power comparisons')
    parser.add_argument('--direct', action='store_true', help='Put scoring literals directly in the objective')
    parser.add_argument('--balanced-load', action='store_true',
                        help='Model capacity separately for scoring and overloaded attachments')
    parser.add_argument('--handset-score', action='store_true', help='Use one scoring literal per handset')
    parser.add_argument('--lost-reference', type=int, nargs=2, metavar=('MIN', 'MAX'),
                        help='Restrict the count of previously scoring handsets that stop scoring')
    parser.add_argument('--outside-loss-proofs', nargs='+', type=Path, metavar='RESULT',
                        help='Exclude initial loss intervals after verifying their ordered proof results')
    parser.add_argument('--outside-gain-proofs', nargs='+', type=Path, metavar='RESULT',
                        help='Continue the excluded loss prefix with exact-loss gain proofs')
    parser.add_argument('--objective', choices=('score', 'loss', 'gain'), default='score',
                        help='Optimize score, lost reference handsets, or newly scoring handsets')
    parser.add_argument('--forced-winners', action='store_true',
                        help='Add forced attachments and overload clauses from one rival power')
    parser.add_argument('--pair-conflicts', action='store_true',
                        help='Exclude pairs of attachments with disjoint two-station power supports')
    parser.add_argument('--minimal-power', action='store_true',
                        help='Keep only locally minimal powers for each attachment assignment')
    parser.add_argument('--mask', type=Path, help='Use the reference overload flags when branching')
    parser.add_argument('--mask-changes', type=int, nargs=2, default=(0, 0),
                        metavar=('RECOVER', 'NEW'), help='Exact overload changes relative to --mask')
    parser.add_argument('--outside-mask-proofs', nargs=2, type=Path, metavar=('FIXED', 'ONE_RECOVERY'),
                        help='Exclude the two overload branches after checking their proof results')
    parser.add_argument('--native-mask-proofs', nargs=3, type=Path, metavar=('ORIGINAL', 'FIXED', 'ONE_RECOVERY'),
                        help='Transfer the checked FlatZinc overload exclusions to the exact native model')
    parser.add_argument('--new-overloads', type=int, nargs=2, metavar=('MIN', 'MAX'),
                        help='Branch on how many non-overloaded reference towers become overloaded')
    parser.add_argument('--outside-new-overload-proofs', type=Path, nargs='+', metavar='RESULT',
                        help='Exclude consecutive checked overload branches starting at zero')
    parser.add_argument('--score-counts', action='store_true',
                        help='Keep explicit lost and gained handset counts with the score objective')
    parser.add_argument('--capacity-counts', action='store_true',
                        help='Add capacity-derived handset counts per tower and power level')
    parser.add_argument('--target-score', type=int, help='Fix the score after verifying the full-interval proofs')
    parser.add_argument('--feasibility-only', action='store_true',
                        help='Check a fixed score as a satisfaction problem')
    window = parser.add_mutually_exclusive_group()
    window.add_argument('--inside-power-window', action='store_true', help='Search only the specified power window')
    window.add_argument('--outside-power-window', type=Path, nargs=2, metavar=('FLATZINC', 'RESULT'),
                        help='Exclude this power window after checking its FlatZinc optimum')
    window.add_argument('--outside-native-power-window', type=Path, metavar='RESULT',
                        help='Exclude a window proved infeasible by the same native model over the full score interval')
    parser.add_argument('--additional-window-proof', action='append', nargs='+', metavar='RESULT_OR_TOWER',
                        help='Exclude an independently verified window: RESULT followed by its unrestricted tower IDs')
    far = parser.add_mutually_exclusive_group()
    far.add_argument('--one-far-tower', action='store_true', help='Require exactly one tower outside the window')
    far.add_argument('--exact-far-towers', type=int, help='Require this many towers outside the window')
    far.add_argument('--outside-far-count-proofs', type=Path, nargs='+', metavar='RESULT',
                     help='Exclude consecutive certified deviation counts starting at one')
    parser.add_argument('--far-required-window-proof', type=Path, metavar='RESULT',
                        help='Proof that the group specified by --require-far-from must contain a deviation')
    parser.add_argument('--far-direction-proof', action='append', nargs=3, metavar=('TOTAL', 'DOWN', 'RESULT'),
                        help='Exclude a certified combination of total and downward departures')
    parser.add_argument('--far-group-proof', action='append', nargs=4, metavar=('TOTAL', 'DOWN', 'GROUP', 'RESULT'),
                        help='Exclude a certified combination including the required-group departure count')
    parser.add_argument('--far-quota-proof', action='append', nargs=5,
                        metavar=('TOTAL', 'DOWN', 'GROUP', 'GROUP_DOWN', 'RESULT'),
                        help='Exclude a group branch when every possible group-down count has a verified proof')
    parser.add_argument('--far-down-count', type=int, help='With --exact-far-towers, fix the downward count')
    parser.add_argument('--required-far-count', type=int,
                        help='Fix the number of departures in the group given by --require-far-from')
    parser.add_argument('--required-down-count', type=int,
                        help='With --required-far-count, fix how many of those departures are downward')
    parser.add_argument('--require-far-from', type=int, nargs='+', default=[], metavar='TOWER',
                        help='With --exact-far-towers, require a deviation among these tower IDs')
    parser.add_argument('--escape-towers', type=int, nargs='+', default=[], metavar='TOWER',
                        help='Restrict which tower may be outside the window in the one-far-tower branch')
    parser.add_argument('--far-load-bounds', action='store_true',
                        help='Use the possible and mandatory attachments in each one-far scenario to bound loads')
    parser.add_argument('--window-radius', type=int, default=1, help='Power radius around the reference solution')
    parser.add_argument('--window-unrestricted', type=int, nargs='+', default=[], metavar='TOWER',
                        help='One-based tower IDs with unrestricted power inside the window')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--exact', action='store_true')
    modes.add_argument('--original', type=Path)
    modes.add_argument('--refine', type=Path)
    args = parser.parse_args()
    if args.balanced_load and not args.exact:
        parser.error('--balanced-load requires a complete attachment model')
    if args.forced_winners and not args.exact:
        parser.error('--forced-winners requires a complete attachment model')
    if args.pair_conflicts and not args.exact:
        parser.error('--pair-conflicts requires a complete attachment model')
    if args.minimal_power and not args.exact:
        parser.error('--minimal-power requires --exact')
    service_change = (args.lost_reference or args.outside_loss_proofs or args.outside_gain_proofs
                      or args.objective != 'score' or args.score_counts or args.capacity_counts)
    if service_change and not (args.reference and args.exact and args.handset_score):
        parser.error('the requested service-change analysis requires --reference, --exact and --handset-score')
    if args.score_counts and args.objective != 'score':
        parser.error('--score-counts is for the score objective')
    if args.target_score is not None and not (args.exact and args.lower <= args.target_score <= args.upper):
        parser.error('--target-score requires an exact native model and a score in the objective interval')
    if args.feasibility_only and (args.target_score is None or args.objective != 'score'):
        parser.error('--feasibility-only needs a fixed score and the score objective')
    window_requested = args.inside_power_window or args.outside_power_window or args.outside_native_power_window
    if window_requested and not (args.exact and args.reference):
        parser.error('a native power window requires --exact and --reference')
    if args.additional_window_proof and not (args.exact and args.reference):
        parser.error('--additional-window-proof requires --exact and --reference')
    if args.inside_power_window and args.minimal_power:
        parser.error('power normalization can change membership in the restricted window')
    if (args.one_far_tower or args.exact_far_towers is not None) and not (
        args.outside_power_window or args.outside_native_power_window
    ):
        parser.error('a deviation count requires an outside-window model')
    if (args.escape_towers or args.far_load_bounds) and not args.one_far_tower:
        parser.error('--escape-towers and --far-load-bounds require --one-far-tower')
    if args.require_far_from and args.exact_far_towers is None and not args.outside_far_count_proofs:
        parser.error('--require-far-from requires --exact-far-towers or --outside-far-count-proofs')
    if args.outside_far_count_proofs and not args.outside_power_window:
        parser.error('the deviation complement needs a verified original power window')
    if args.far_direction_proof and not args.outside_far_count_proofs:
        parser.error('--far-direction-proof needs the verified deviation complement')
    if (args.far_group_proof or args.far_quota_proof) and not (args.outside_far_count_proofs and args.require_far_from):
        parser.error('--far-group-proof and --far-quota-proof need the verified deviation complement and required group')
    if bool(args.far_required_window_proof) != bool(args.outside_far_count_proofs and args.require_far_from):
        parser.error('reusing deviation proofs for a required group needs its verified window proof')
    if args.far_down_count is not None and (args.exact_far_towers is None
                                           or not 0 <= args.far_down_count <= args.exact_far_towers):
        parser.error('--far-down-count must be inside the exact departure count')
    if args.required_far_count is not None and (
        args.far_down_count is None or not args.require_far_from
        or not 1 <= args.required_far_count <= min(args.exact_far_towers, len(set(args.require_far_from)))
    ):
        parser.error('--required-far-count needs a fixed direction count and a valid required-group count')
    if args.required_down_count is not None and (
        args.required_far_count is None
        or args.required_down_count not in group_down_quotas(args.exact_far_towers, args.far_down_count,
                                                              args.required_far_count)
    ):
        parser.error('--required-down-count must fit both the direction count and the required-group count')
    if args.objective == 'gain' and (not args.lost_reference or args.lost_reference[0] != args.lost_reference[1]):
        parser.error('--objective gain needs one exact loss count')
    if args.lost_reference and (args.outside_loss_proofs or args.outside_gain_proofs):
        parser.error('choose a loss interval or its verified complement')
    if (args.mask and not args.original) or (any(args.mask_changes) and not args.mask):
        parser.error('the overload mask requires --original, and mask changes require --mask')
    if args.outside_mask_proofs and (not args.mask or any(args.mask_changes)
                                      or not 214 <= args.lower <= args.upper <= 219):
        parser.error('the proof complement requires --mask and an objective interval within [214, 219]')
    if args.native_mask_proofs and not (
        args.exact and args.reference and 214 <= args.lower <= args.upper <= 219
    ):
        parser.error('native overload proofs require --exact, --reference and an interval within [214, 219]')
    if args.new_overloads and not args.native_mask_proofs:
        parser.error('--new-overloads requires --native-mask-proofs')
    if args.outside_new_overload_proofs and (not args.native_mask_proofs or args.new_overloads):
        parser.error('the new-overload complement needs native mask proofs and no new-overload interval')
    data = TowerData(args.data)
    if not 0 <= args.lower <= args.upper <= len(data.demand):
        parser.error('invalid objective interval')
    unrestricted = set(args.window_unrestricted)
    if args.window_radius < 0 or any(t < 1 or t > len(data.towers) for t in unrestricted):
        parser.error('a power window needs a nonnegative radius and valid unrestricted tower IDs')
    escapes = set(args.escape_towers)
    if any(t < 1 or t > len(data.towers) or t in unrestricted for t in escapes):
        parser.error('escape tower IDs must be among the towers restricted by the window')
    required_far = set(args.require_far_from)
    if any(t < 1 or t > len(data.towers) or t in unrestricted for t in required_far):
        parser.error('required tower IDs must be among the towers restricted by the window')
    if args.exact_far_towers is not None and not 2 <= args.exact_far_towers <= len(data.towers) - len(unrestricted):
        parser.error('--exact-far-towers must be between 2 and the number of restricted towers')
    if (args.required_down_count is not None
            and args.exact_far_towers - args.required_far_count > len(data.towers) - len(unrestricted | required_far)):
        parser.error('the outside departure count exceeds the number of towers outside the required group')
    reference = read_power(args.reference) if args.reference else None
    if reference is not None:
        score = verify_power(data.attenuation, data.rounded, data.capacity, data.demand, data.signal, reference)
        print(f'Reference score {score}')
        if args.minimal_power:
            normalized = data.minimize_powers(reference)
            print(f'Normalized power on {sum(p != q for p, q in zip(reference, normalized, strict=True))} towers')
            reference = normalized
    cuts = json.loads(args.cuts.read_text()) if args.cuts else []
    if args.refine:
        refine(data, args.refine, cuts, args.output, args.output.with_suffix('.dzn'))
    elif args.original:
        overloaded = None
        if args.mask:
            _, loads, invalid = data.evaluate(read_power(args.mask))
            if invalid:
                raise ValueError('the overload mask must come from a covered reference')
            overloaded = [load > cap for load, cap in zip(loads, data.capacity, strict=True)]
            recovered, newly_overloaded = args.mask_changes
            if not 0 <= recovered <= sum(overloaded) or not 0 <= newly_overloaded <= len(overloaded) - sum(overloaded):
                parser.error('invalid overload change counts')
            if args.outside_mask_proofs:
                verify_closed_masks(args.original, overloaded, args.outside_mask_proofs)
        original_model(args.original, args.output, args.lower, args.upper, reference, overloaded,
                       args.mask_changes, outside=bool(args.outside_mask_proofs))
    else:
        power_window = None
        if window_requested:
            if args.outside_power_window:
                source, report = args.outside_power_window
                cutoff = args.lower if args.target_score is None else args.target_score
                verify_power_window(source, report, reference, args.window_radius, unrestricted, cutoff)
            power_window = (args.window_radius, unrestricted, not args.inside_power_window)
        overload_mask = None
        if args.native_mask_proofs:
            original, *reports = args.native_mask_proofs
            _, loads, _ = data.evaluate(reference)
            overload_mask = [load > capacity for load, capacity in zip(loads, data.capacity, strict=True)]
            verify_closed_masks(original, overload_mask, reports)
        options = dict(reference=reference, shared=args.shared, direct=args.direct, balanced_load=args.balanced_load,
                       handset_score=args.handset_score, lost_reference=args.lost_reference,
                       forced_winners=args.forced_winners, loss_proofs=args.outside_loss_proofs or (),
                       metric=args.objective, minimal_power=args.minimal_power, gain_proofs=args.outside_gain_proofs or (),
                       overload_mask=overload_mask, new_overloads=args.new_overloads,
                       new_overload_proofs=args.outside_new_overload_proofs or (), score_counts=args.score_counts,
                       capacity_counts=args.capacity_counts)
        branch_model = (data, args.lower, args.upper, args.exact, cuts, options)
        additional_windows = []
        for filename, *tower_ids in args.additional_window_proof or ():
            try:
                free = set(map(int, tower_ids))
            except ValueError:
                parser.error('additional window tower IDs must be integers')
            if not free.issubset(range(1, len(data.towers) + 1)):
                parser.error('additional window tower IDs must be in the original tower range')
            verify_native_branch(Path(filename), *branch_model, power_window=(args.window_radius, free, False))
            additional_windows.append((args.window_radius, free))
        if args.outside_native_power_window:
            verify_native_branch(args.outside_native_power_window, *branch_model,
                                 power_window=(args.window_radius, unrestricted, False))
            print('Verified the native power-window infeasibility proof')
        if args.far_required_window_proof:
            free = set(range(1, len(data.towers) + 1)) - required_far
            verify_native_branch(args.far_required_window_proof, *branch_model,
                                 power_window=(args.window_radius, free, False))
        minimum_far_count = None
        for count, report in enumerate(args.outside_far_count_proofs or (), 1):
            restriction = (dict(escape_towers=required_far, far_load_bounds=True) if count == 1
                           else dict(exact_far_count=count, required_far=required_far))
            verify_native_branch(report, *branch_model, power_window=power_window, **restriction)
            minimum_far_count = count + 1
            print(f'Verified infeasibility with {count} power departures')
        excluded_far_directions = set()
        maximum = len(data.towers) - len(unrestricted)
        score_floor = args.target_score if args.objective == 'score' else None
        for raw_count, raw_down, filename in args.far_direction_proof or ():
            try:
                count, down = int(raw_count), int(raw_down)
            except ValueError:
                parser.error('departure proof counts must be integers')
            if not (minimum_far_count <= count <= maximum and 0 <= down <= count):
                parser.error('the departure proof counts must be in the remaining domain')
            verify_native_branch(Path(filename), *branch_model, score_floor=score_floor, power_window=power_window,
                                 exact_far_count=count, required_far=required_far, far_down_count=down)
            excluded_far_directions.add((count, down))
            print(f'Verified the exclusion of {count} power departures, {down} downward')
        excluded_far_groups = set()
        verified_quotas = defaultdict(set)
        for *counts, filename in (args.far_group_proof or []) + (args.far_quota_proof or []):
            try:
                count, down, within, *quota = map(int, counts)
            except ValueError:
                parser.error('departure proof counts must be integers')
            if not (minimum_far_count <= count <= maximum and 0 <= down <= count
                    and max(1, count - maximum + len(required_far)) <= within <= min(count, len(required_far))):
                parser.error('the group proof counts must be in the remaining domain')
            group_down = quota[0] if quota else None
            if group_down is not None and group_down not in group_down_quotas(count, down, within):
                parser.error('the group-down proof count must fit both the direction count and the required-group count')
            verify_native_branch(Path(filename), *branch_model, score_floor=score_floor, power_window=power_window,
                                 exact_far_count=count, required_far=required_far, far_down_count=down,
                                 required_far_count=within, required_down_count=group_down)
            if group_down is None:
                excluded_far_groups.add((count, down, within))
            else:
                verified_quotas[count, down, within].add(group_down)
        for branch, proved in verified_quotas.items():
            remaining = set(group_down_quotas(*branch)) - proved
            if remaining:
                print(f'Group branch {branch} still has unchecked downward quotas {sorted(remaining)}')
            else:
                excluded_far_groups.add(branch)
        for count, down, within in sorted(excluded_far_groups):
            print(f'Verified the exclusion of {count} departures, {down} downward, {within} in the required group')
        if excluded_far_directions or excluded_far_groups:
            minimum_far_count, excluded_far_directions, excluded_far_groups = merge_far_exclusions(
                minimum_far_count, excluded_far_directions, excluded_far_groups,
                len(required_far), maximum - len(required_far))
        write_model(data, args.output, args.lower, args.upper, args.exact, cuts, **options,
                    target_score=args.target_score, power_window=power_window,
                    escape_towers=escapes if args.one_far_tower else None, far_load_bounds=args.far_load_bounds,
                    exact_far_count=args.exact_far_towers, required_far=required_far,
                    far_down_count=args.far_down_count, minimum_far_count=minimum_far_count,
                    feasibility_only=args.feasibility_only, excluded_far_directions=excluded_far_directions,
                    required_far_count=args.required_far_count, excluded_far_groups=excluded_far_groups,
                    required_down_count=args.required_down_count, pair_conflicts=args.pair_conflicts,
                    additional_windows=additional_windows)


if __name__ == '__main__':
    main()
