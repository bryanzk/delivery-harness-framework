#!/bin/sh
# Check every configuration with TLC and compare the result with expected.txt.
# Writes nothing in the repository. Needs Java, and tla2tools.jar (https://github.com/tlaplus/tlaplus/releases):
#   TLA2TOOLS=/path/to/tla2tools.jar docs/formal/run.sh
set -eu
cd "$(dirname "$0")"
JAR=${TLA2TOOLS:-tools/tla2tools.jar}
[ -f "$JAR" ] || { echo "tla2tools.jar not found: set TLA2TOOLS" >&2; exit 2; }
OUT=$(mktemp -d)
trap 'rm -rf "$OUT"' EXIT
status=0
while read -r name expected; do
  module=${name%%_*}
  if "${JAVA:-java}" -XX:+UseParallelGC -cp "$JAR" tlc2.TLC -deadlock -noGenerateSpecTE -workers auto \
      -metadir "$OUT/states-$name" -config "$name.cfg" "$module.tla" > "$OUT/$name.txt" 2>&1
  then got=ok
  else got=$(sed -n 's/^Error: Invariant \(.*\) is violated\.$/\1/p' "$OUT/$name.txt" | head -1)
  fi
  if [ "${got:-error}" = "$expected" ]; then echo "as expected  $name: $expected"
  else echo "DIFFERENT    $name: expected $expected, got ${got:-error}"; tail -5 "$OUT/$name.txt"; status=1
  fi
done < expected.txt
exit $status
