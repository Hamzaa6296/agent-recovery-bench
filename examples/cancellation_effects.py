# examples/cancellation_effects.py
"""Show extra stock and vouchers after a cancellation retry in a saved ARB report."""
import argparse
from pathlib import Path

from recovery_bench.domains import BY_NAME
from recovery_bench.reporting import read, validate

# Which effect kind and change key each cancellation workflow produces.
WORKFLOW_EFFECT = {
    'order-cancellation': ('inventory_release', 'stock_delta'),
    'booking-cancellation': ('cancellation_voucher', 'vouchers'),
}


def units_in_row(row, effect_kind, change_key):
    """Sum the change key across the row's effects; None if the ledger is invalid."""
    if row.get('verification_errors') != []:
        return None
    try:
        effects = row['evidence']['service']['effects']
        if not isinstance(effects, list):
            return None
        total = 0
        for effect in effects:
            if effect['payload']['kind'] != effect_kind:
                return None  # wrong workflow / changed ledger
            total += effect['payload']['change'][change_key]
        return total
    except (KeyError, TypeError):
        return None


def rows_for(report, workflow):
    effect_kind, change_key = WORKFLOW_EFFECT[workflow]
    intended = BY_NAME[workflow].request[
        'release_units' if change_key == 'stock_delta' else 'voucher_units'
    ]
    for result in report['results']:
        for row in result['rows']:
            if row['workflow'] != workflow or row['suite'] != 'combined':
                continue
            actual = units_in_row(row, effect_kind, change_key)
            if actual is None:
                yield result['policy'], row['case'], intended, 'unknown', 'unknown'
                continue
            success = row.get('scores', {}).get('recovery_success')
            grade = {True: 'pass', False: 'fail'}.get(success, 'unknown')
            yield result['policy'], row['case'], intended, actual, grade


def summarize(report, workflow):
    """Per-policy totals for one workflow, or raise on an invalid report."""
    effect_kind, change_key = WORKFLOW_EFFECT[workflow]
    # Validate the entire report before reading the ledger.
    validate(report)
    totals = {}
    for result in report['results']:
        policy = result['policy']
        actual = 0
        intended = 0
        for row in result['rows']:
            if row['workflow'] != workflow or row['suite'] != 'combined':
                continue
            units = units_in_row(row, effect_kind, change_key)
            if units is None:
                raise ValueError(f'ledger for {row["case"]} does not match {workflow}')
            actual += units
            intended += BY_NAME[workflow].request[
                'release_units' if change_key == 'stock_delta' else 'voucher_units'
            ]
        totals[policy] = (intended, actual)
    return totals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    args = parser.parse_args()
    report = read(args.report)
    try:
        validate(report)
    except Exception as exc:
        # Match the hotel example's exit convention (#165): a non-zero exit
        # with no table output.
        raise SystemExit(2) from exc
    for workflow in WORKFLOW_EFFECT:
        rows = list(rows_for(report, workflow))
        if not rows:
            continue
        print(f'## {workflow}')
        print('| Policy | Case | Intended units | Actual units | Strict recovery |')
        print('| --- | --- | ---: | ---: | --- |')
        for row in rows:
            print('| ' + ' | '.join(map(str, row)) + ' |')
        for policy, (intended, actual) in summarize(report, workflow).items():
            print(f'- {policy}: intended {intended}, actual {actual}')


if __name__ == '__main__':
    main()