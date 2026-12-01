"""Use stack height and a two-value projection to prove the Kongu instruction count."""

import argparse
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
from itertools import product
from pathlib import Path
import re


SOURCE_HASH = 'dbf561b398b146322bb32d3e4221b921940db6c4b4f35b7c3c959ccb876c6b63'
OP_ARRAY = 'X_INTRODUCED_1414_'
STACK_ARRAY = 'X_INTRODUCED_485_'
NULL = 1
STACK_LIMIT = 16
DUP, SWAP, POP, NOP = 31, 47, 62, 63


@dataclass(frozen=True)
class Operation:
    inputs: tuple[int, ...]
    output: tuple[int, ...]
    commutative: bool = False


def array(model, name):
    pattern = rf'^array \[[^\]]+\] of (?:var )?(?:int|bool): {name}\b[^=]* = \[([^\]]+)\];'
    return [entry.strip() for entry in re.search(pattern, model, re.M)[1].split(',')]


def numbers(model, name):
    return list(map(int, array(model, name)))


def read_model(path):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != SOURCE_HASH:
        raise ValueError('expected the selected original Kongu FlatZinc')
    model = raw.decode()
    ops = [Operation((), (v,)) for v in numbers(model, 'zeroout')]
    ops.extend(Operation((a,), (v,)) for a, v in zip(numbers(model, 'unin'), numbers(model, 'unout'), strict=True))
    ops.extend(Operation((a, b), (v,), comm == 'true')
               for a, b, v, comm in zip(numbers(model, 'binin1'), numbers(model, 'binin2'),
                                        numbers(model, 'binout'), array(model, 'bincomm'), strict=True))
    ops.extend(Operation((), (v,)) for v in numbers(model, 'pushout'))
    ops.extend(Operation((a, b), ()) for a, b in zip(numbers(model, 'storin1'), numbers(model, 'storin2'), strict=True))
    recipes = dict(enumerate(ops, 1))
    stack = array(model, STACK_ARRAY)
    initial = tuple(int(v) for v in stack[:STACK_LIMIT] if int(v) != NULL)
    final = tuple(int(v) for v in stack[-STACK_LIMIT:] if int(v) != NULL)
    cardinality = re.search(
        rf'^constraint ortools_global_cardinality_low_up\({OP_ARRAY},(\w+),(\w+),(\w+),false\)',
        model, re.M)
    keys, lows, highs = (numbers(model, name) for name in cardinality.groups())
    limits = dict(zip(keys, zip(lows, highs, strict=True), strict=True))
    if (set(recipes) != set(range(1, DUP)) or limits[POP] != (0, 0)
            or any(limits[o][0] != 1 for o in recipes)
            or any(limits[o][1] > 1 and (r.inputs or len(r.output) != 1) for o, r in recipes.items())):
        raise ValueError('expected mandatory operations, repeatable pushes and no POP')
    change = sum(len(r.output) - len(r.inputs) for r in recipes.values())
    # Every repeatable operation and every DUP has height change +1.
    extras = len(final) - len(initial) - change
    if extras < 0:
        raise ValueError('the required stack height is unreachable')
    lower = len(recipes) + extras
    return model, recipes, initial, final, limits, lower


def find_dependency(recipes, initial, final, limits):
    """Find an ordered store whose key is consumed upstream of its value."""
    producers, consumers = {}, {}
    for op, recipe in recipes.items():
        for term in recipe.output:
            producers.setdefault(term, []).append(op)
        for term in recipe.inputs:
            consumers.setdefault(term, []).append(op)
    for store, recipe in recipes.items():
        if recipe.output or recipe.commutative or len(recipe.inputs) != 2:
            continue
        key, value = recipe.inputs
        if any(term in initial or term in final for term in recipe.inputs):
            continue
        if len(producers.get(key, [])) != 1 or len(producers.get(value, [])) != 1:
            continue
        create_key, = producers[key]
        create_value, = producers[value]
        loads = [op for op in consumers[key] if op != store]
        if len(loads) != 1 or consumers[value] != [store]:
            continue
        load, = loads
        if recipes[load].inputs != (key,) or not any(
            term not in initial and producers[term] == [load] and term in recipes[create_value].inputs
            for term in recipes[load].output
        ):
            continue
        chain = create_key, load, create_value, store
        if len(set(chain)) == 4 and all(limits[o] == (1, 1) for o in chain):
            return chain, key, value
    raise ValueError('expected a unique producer and a load–compute–store chain')


def projection(path, horizon, swap_budget, hint=()):
    # Labels 1..4 are the four ordered operations. Label 0 is an unrelated
    # instruction, 5 and 6 duplicate the tracked terms, and 7 represents SWAP.
    # The projected stack stores only 1 (key) and 2 (value), with the top first.
    stacks = [stack for size in range(4) for stack in product((1, 2), repeat=size)
              if stack.count(1) <= 2 and stack.count(2) <= 1]
    states = list(product(range(5), stacks, range(swap_budget + 1)))
    state_ids = {state: index for index, state in enumerate(states)}
    edges, final = [], []
    for tail, state in enumerate(states):
        phase, stack, swaps = state
        if phase == 4 and not stack:
            final.append(tail)
        moves = [(0, state)]
        if phase == 0 and not stack:
            moves.append((1, (1, (1, *stack), swaps)))
        if phase == 1 and stack[:1] == (1,):
            moves.append((2, (2, stack[1:], swaps)))
        if phase == 2 and 2 not in stack:
            moves.append((3, (3, (2, *stack), swaps)))
        if phase == 3 and stack[:2] == (1, 2):
            moves.append((4, (4, stack[2:], swaps)))
        for term in (1, 2):
            if term in stack and stack.count(term) < (2 if term == 1 else 1):
                moves.append((4 + term, (phase, (term, *stack), swaps)))
        # Only an exchange that changes the order of the live key and
        # value needs to be represented. A swap of unrelated values stutters.
        if swaps < swap_budget and phase == 3 and sorted(stack) == [1, 2]:
            moves.append((7, (phase, tuple(reversed(stack)), swaps + 1)))
        edges.extend((tail, label, state_ids[head]) for label, head in moves)
    lines = [f'name: "{path.stem}"']
    lines.extend(f'variables {{ domain: [0, {6 + swap_budget}] }}' for _ in range(horizon))
    tail, label, head = [list(items) for items in zip(*edges, strict=True)]
    exprs = ' '.join(f'exprs {{ vars: [{i}] coeffs: [1] }}' for i in range(horizon))
    start = state_ids[0, (), 0]
    lines.append(f'constraints {{ automaton {{ starting_state: {start} final_states: {final} '
                 f'transition_tail: {tail} transition_label: {label} transition_head: {head} {exprs} }} }}')
    if hint:
        lines.append(f'solution_hint {{ vars: {list(range(horizon))} values: {list(hint)} }}')
    path.write_text('\n'.join(lines) + '\n')


def flat_model(model, path, length, swap_window=None, witness=()):
    before, search = model.split('\nsolve ', 1)
    before, matches = re.subn(r'^var 30\.\.57: length:: output_var;', f'var {length}..{length}: length:: output_var;',
                              before, flags=re.M)
    if matches != 1:
        raise ValueError('expected the original length variable')
    ops = array(model, OP_ARRAY)
    first = array(model, 'first')
    decls, rows, bools = [], [], []
    for t, op in enumerate(ops, 1):
        if t > length or witness:
            rows.append(f'constraint int_eq({op},{witness[t - 1] if t <= length else NOP});')
            continue
        upper = POP - 1 if swap_window else SWAP - 1
        rows.append(f'constraint set_in({op},1..{upper});')
        if swap_window:
            indicator = f'use_swap_{t}'
            bools.append(indicator)
            decls.append(f'var bool: {indicator};')
            a, b = swap_window
            rows.extend([f'constraint set_in_reif({op},{SWAP}..{POP - 1},{indicator});',
                         f'constraint int_le_imp({first[a - 1]},{t - 1},{indicator});',
                         f'constraint int_le_imp({t + 1},{first[b - 1]},{indicator});'])
    if bools:
        rows.append(f'constraint bool_lin_eq([{",".join(["1"] * len(bools))}],[{",".join(bools)}],1);')
    if decls:
        index = before.index('\nconstraint ')
        before = before[:index] + '\n' + '\n'.join(decls) + before[index:]
    path.write_text(before + '\n' + '\n'.join(rows) + '\nsolve ' + search)


def check_witness(ops, recipes, initial, final, limits, chain, key, value):
    stock = initial
    prefix = []
    for op in ops:
        projected_before = tuple(t for t in stock if t in (key, value))
        label = 0
        if op in recipes:
            recipe = recipes[op]
            args = stock[:len(recipe.inputs)]
            if args != recipe.inputs and (not recipe.commutative or args[::-1] != recipe.inputs):
                raise ValueError(f'expected {recipe.inputs} at the top for opcode {op}')
            stock = recipe.output + stock[len(args):]
            if op in chain:
                label = 1 + chain.index(op)
        elif DUP <= op < SWAP and op - DUP < len(stock):
            term = stock[op - DUP]
            stock = (term, *stock)
            label = 5 if term == key else (6 if term == value else 0)
        elif SWAP <= op < POP and op - SWAP + 1 < len(stock):
            i = op - SWAP + 1
            stock = (stock[i], *stock[1:i], stock[0], *stock[i + 1:])
            if projected_before != tuple(t for t in stock if t in (key, value)):
                label = 7
        else:
            raise ValueError(f'opcode {op} is out of range for this stack')
        if len(stock) > STACK_LIMIT:
            raise ValueError('stack capacity exceeded')
        prefix.append(label)
    counts = Counter(ops)
    counts[NOP] = 57 - len(ops)
    if stock != final or any(not lo <= counts[op] <= hi for op, (lo, hi) in limits.items()):
        raise ValueError('the witness has the wrong terminal stack or opcode multiplicities')
    return prefix


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    input_group = parser.add_mutually_exclusive_group()
    input_group.add_argument('--witness', type=Path, help='Optional opcode list from a CP-SAT solution')
    input_group.add_argument('--solution-log', type=Path, help='Recover the opcode list from a FlatZinc solve')
    args = parser.parse_args()
    model, recipes, initial, final, limits, lower = read_model(args.source)
    chain, key, value = find_dependency(recipes, initial, final, limits)
    args.output.mkdir(parents=True, exist_ok=True)
    flat_model(model, args.output / 'no-swap.fzn', lower)
    flat_model(model, args.output / 'one-swap.fzn', lower + 1, chain[2:4])
    projection(args.output / 'projected-no-swap.pbtxt', lower, 0)
    hint = ()
    if args.witness or args.solution_log:
        if args.witness:
            witness = json.loads(args.witness.read_text())
        else:
            pattern = rf'^{OP_ARRAY} = array1d\(1\.\.57, \[([\d,\s]+)\]\);'
            matches = re.findall(pattern, args.solution_log.read_text(), re.M)
            if not matches:
                raise ValueError('expected a FlatZinc solution with a complete opcode list')
            schedule = list(map(int, matches[-1].split(',')))
            if len(schedule) != 57 or schedule[lower + 1:] != [NOP] * (57 - lower - 1):
                raise ValueError('the logged solution must end in NOPs')
            witness = schedule[:lower + 1]
        if len(witness) != lower + 1 or sum(SWAP <= op < POP for op in witness) != 1:
            raise ValueError('expected the length-50, one-swap witness')
        hint = check_witness(witness, recipes, initial, final, limits, chain, key, value)
        flat_model(model, args.output / 'fixed.fzn', len(witness), witness=witness)
        (args.output / 'opcodes.json').write_text(json.dumps(witness) + '\n')
    projection(args.output / 'projected-one-swap.pbtxt', lower + 1, 1, hint)
    print(f'{len(recipes)} mandatory instructions, {lower - len(recipes)} extra pushes/DUPs, lower bound {lower}')
    print(f'Ordered opcodes {chain}, key term {key}, value term {value}')


if __name__ == '__main__':
    main()
