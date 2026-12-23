#!/bin/sh
# Runs the pairing client against the disposable HTTPS fixture (needs python3 and openssl on PATH).
#   desktop/macos/Tests/pairing.sh        after `desktop/macos/build.sh --test` has built build/selftest
# One fixture per scenario, in a private temporary directory. The fixture prints a test invitation only.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
test_bin="$here/../build/selftest"
[ -x "$test_bin" ] || { echo "build the self-test first: desktop/macos/build.sh --test" >&2; exit 1; }
work=$(mktemp -d); chmod 700 "$work"
trap 'kill $(jobs -p) 2>/dev/null; rm -rf "$work"' EXIT INT TERM
status=0
for scenario in ok expired used throttled mesh; do
    fixture_scenario=$scenario; backend=agent
    [ "$scenario" = mesh ] && { fixture_scenario=ok; backend=mesh; }
    python3 -I "$here/fixtures/pair_mock.py" --scenario "$fixture_scenario" --backend "$backend" > "$work/qr" &
    i=0
    while [ ! -s "$work/qr" ] && [ $i -lt 50 ]; do sleep 0.2; i=$((i + 1)); done
    qr=$(head -1 "$work/qr")
    printf '%s: ' "$scenario"
    H_UI_PAIR_QR="$qr" H_UI_PAIR_SCENARIO="$scenario" "$test_bin" | tail -3 || status=1
    kill $(jobs -p) 2>/dev/null; wait 2>/dev/null || true
    : > "$work/qr"
done
exit $status
