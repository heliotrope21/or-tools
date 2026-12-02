"""Compare threshold clauses and projected overload cuts for the tower benchmark."""

import argparse
from bisect import bisect_right
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import shlex
from tempfile import TemporaryDirectory

from reblock_prefix import clause, linear_constraint
from tower_shared import EFFECTIVE, load_data, read_power, verify_power


DATA_HASH = 'a1bd43990b806559dade3072cff67fc064eeea5485c4d3c632410690da0b363e'
ORIGINAL_HASH = '6dc0b8a346f83f667acb76f8e313e52873e8305a220504aa7271f3919bd902d3'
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
        lines = [*self.variables, *self.rows, objective]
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


def infeasible_body(report):
    result = json.loads(report.read_text())
    if result['status'] != 'INFEASIBLE' or result['returncode'] != 20:
        raise ValueError('every branch must have a completed CP-SAT infeasibility result')
    verify_proof_command(report, 'sat_runner', f'--input={result["instance"]}')
    response = (report.parent / result['response']).read_text()
    if not re.search(r'^status: INFEASIBLE$', response, re.M):
        raise ValueError('the native response must certify infeasibility')
    lines = Path(result['instance']).read_text().splitlines()
    if not lines[0].startswith('name:'):
        raise ValueError('expected a named native model')
    return [line for line in lines[1:] if not line.startswith('solution_hint {')]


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


def change_objective(model, scoring, retained, score, lower, upper, lost_min, lost_max, metric):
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


def write_model(data, output, lower, upper, exact, cuts, *, reference=None, shared=False, direct=False,
                balanced_load=False, handset_score=False, lost_reference=None, forced_winners=False,
                loss_proofs=(), metric='score', minimal_power=False, gain_proofs=(),
                overload_mask=None, new_overloads=None, new_overload_proofs=()):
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
    if lost_reference is not None or loss_proofs or gain_proofs or metric != 'score':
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
    model.write(output, objective, hint)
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
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--exact', action='store_true')
    modes.add_argument('--original', type=Path)
    modes.add_argument('--refine', type=Path)
    args = parser.parse_args()
    if args.balanced_load and not args.exact:
        parser.error('--balanced-load requires a complete attachment model')
    if args.forced_winners and not args.exact:
        parser.error('--forced-winners requires a complete attachment model')
    if args.minimal_power and not args.exact:
        parser.error('--minimal-power requires --exact')
    if (args.lost_reference or args.outside_loss_proofs or args.outside_gain_proofs or args.objective != 'score') and not (
        args.reference and args.exact and args.handset_score
    ):
        parser.error('the requested service-change analysis requires --reference, --exact and --handset-score')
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
        overload_mask = None
        if args.native_mask_proofs:
            original, *reports = args.native_mask_proofs
            _, loads, _ = data.evaluate(reference)
            overload_mask = [load > capacity for load, capacity in zip(loads, data.capacity, strict=True)]
            verify_closed_masks(original, overload_mask, reports)
        write_model(data, args.output, args.lower, args.upper, args.exact, cuts, reference=reference,
                    shared=args.shared, direct=args.direct, balanced_load=args.balanced_load,
                    handset_score=args.handset_score, lost_reference=args.lost_reference,
                    forced_winners=args.forced_winners, loss_proofs=args.outside_loss_proofs or (),
                    metric=args.objective, minimal_power=args.minimal_power, gain_proofs=args.outside_gain_proofs or (),
                    overload_mask=overload_mask, new_overloads=args.new_overloads,
                    new_overload_proofs=args.outside_new_overload_proofs or ())


if __name__ == '__main__':
    main()
