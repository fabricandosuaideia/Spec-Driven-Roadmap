#!/usr/bin/env bash
# Layer: maintainer
#
# bump-version.sh — set the release version in the three places that declare it.
#
# WHY THIS EXISTS
# ---------------
# This repository states its version three times, and nothing keeps the three in step:
#
#   SKILL.md                          metadata.version     what an installed skill reports
#   .claude-plugin/plugin.json        version              what `/plugin install` reports
#   .claude-plugin/marketplace.json   plugins[0].version   what the marketplace listing shows
#
# The drift is not hypothetical — it already happened here. A commit ("Offer a loop
# prompt at handoff") bumped `SKILL.md` and `plugin.json` to 3.2.0 and never touched
# `marketplace.json`. A later commit repeated the omission for 3.3.0. So the marketplace
# advertised **3.1.0 across two whole releases** — including the release that first shipped
# the `/loop` prompt — and was corrected only later, when it jumped straight from
# 3.1.0 to 3.4.0. Anyone installing from that listing had no way to tell what they got.
#
# Hence the two things this script does that a `sed -i` one-liner would not:
#
#   1. It rewrites all three declarations or none of them.
#   2. It **refuses to run at all** when the three already disagree. Bumping over a
#      divergence would erase the only evidence of which release each file was left at,
#      so the divergence has to be reconciled and committed as its own fix first.
#
# Usage:  scripts/bump-version.sh <new-version>
#         scripts/bump-version.sh --gate-only     (the release gate alone; writes nothing in the working tree)
#         scripts/bump-version.sh 3.5.0
#
# The new version must be bare `MAJOR.MINOR.PATCH` (no leading `v`, no pre-release suffix)
# and must be strictly greater than the current one.
#
# Dependencies: bash, sed, grep; `python3` (required by the release gate); `node` (optional: without it the gate skips the node suite and says so); `pwsh` or `powershell` (optional: without it the installer suite's
# install.ps1 cases are not judged, and the gate says so). No `jq` — the manifests are edited as text, one located
# line at a time, which is also what keeps `marketplace.json`'s *other* `version` key (the
# `metadata.version` of the marketplace itself, unrelated to the plugin) from being hit.
#
set -euo pipefail

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"

SKILL_FILE="$REPO_ROOT/SKILL.md"
PLUGIN_FILE="$REPO_ROOT/.claude-plugin/plugin.json"
MARKET_FILE="$REPO_ROOT/.claude-plugin/marketplace.json"

SEMVER_GREP='[0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*'

# The command that runs the release gate again and writes nothing in the working tree. Printed after every failed gate.
RERUN_GATE='bash scripts/bump-version.sh --gate-only'

# 1 while `--gate-only` runs: the gate's last message must not say that a version was bumped when none was.
GATE_ONLY=0

# Parallel arrays, filled by locate_all: file path, human label of the field, line number,
# current version. Index order is fixed: 0 = SKILL.md, 1 = plugin.json, 2 = marketplace.json.
FILES=("$SKILL_FILE" "$PLUGIN_FILE" "$MARKET_FILE")
FIELDS=("metadata.version" "version" "plugins[0].version")
LINES=()
VERSIONS=()

die() {
    printf 'bump-version: %s\n' "$1" >&2
    exit "${2:-1}"
}

# Prints the usage text and exits with $1 (default 2, a usage error, on stderr; 0 is `--help`, on stdout).
usage() {
    local code="${1:-2}" out=2
    [ "$code" -eq 0 ] && out=1
    cat >&"$out" <<'EOF'
usage: scripts/bump-version.sh <new-version>
       scripts/bump-version.sh --gate-only
       scripts/bump-version.sh -h | --help

<new-version> sets the release version in all three declarations at once, then runs the
release gate:

  SKILL.md                          metadata.version
  .claude-plugin/plugin.json        version
  .claude-plugin/marketplace.json   plugins[0].version

<new-version> must be bare MAJOR.MINOR.PATCH and strictly greater than the current version.
The script aborts without writing anything if the three declarations already disagree.

--gate-only runs the same release gate on the tree as it is and writes nothing in the working tree: no version
is read from the command line and the three declarations are left untouched (they must
agree, whatever the version). Its exit status is the gate's.

Exit status: 0 done, 1 refused or a release check failed, 2 usage error.
EOF
    exit "$code"
}

# Print the first bare semver found in the given text, or nothing.
extract_semver() {
    printf '%s\n' "$1" | grep -o "$SEMVER_GREP" | sed -n '1p' || true
}

# --------------------------------------------------------------------------------------
# Locating the declarations
#
# Each locator prints "<lineno>" for its file and nothing when the declaration cannot be
# found. Line numbers are resolved fresh on every run, so none of this depends on the
# current shape of the files beyond the anchors named here.
# --------------------------------------------------------------------------------------

# SKILL.md: the `version:` key inside the YAML frontmatter, i.e. above the closing `---`.
# Bounded that way so a version string mentioned in the prose below can never be picked up.
locate_skill() {
    local fm_end offset
    fm_end="$(grep -n -m 2 '^---[[:space:]]*$' "$SKILL_FILE" | sed -n '2s/:.*//p' || true)"
    [ -n "$fm_end" ] || return 0
    offset="$(sed -n "1,${fm_end}p" "$SKILL_FILE" \
        | grep -n -m 1 "^[[:space:]]*version:[[:space:]]*\"\{0,1\}${SEMVER_GREP}" \
        | sed -n '1s/:.*//p' || true)"
    [ -n "$offset" ] || return 0
    printf '%s\n' "$offset"
}

# plugin.json: the single top-level `"version"` key.
locate_plugin() {
    grep -n -m 1 "\"version\"[[:space:]]*:[[:space:]]*\"${SEMVER_GREP}\"" "$PLUGIN_FILE" \
        | sed -n '1s/:.*//p' || true
}

# marketplace.json: the first `"version"` key *after* `"plugins"`, which is plugins[0]'s.
# Anchoring on `"plugins"` is what steps over `metadata.version` — the marketplace's own
# version, which lives earlier in the file and must not move when the plugin is released.
locate_marketplace() {
    local pstart offset
    pstart="$(grep -n -m 1 '"plugins"[[:space:]]*:' "$MARKET_FILE" | sed -n '1s/:.*//p' || true)"
    [ -n "$pstart" ] || return 0
    offset="$(sed -n "${pstart},\$p" "$MARKET_FILE" \
        | grep -n -m 1 "\"version\"[[:space:]]*:[[:space:]]*\"${SEMVER_GREP}\"" \
        | sed -n '1s/:.*//p' || true)"
    [ -n "$offset" ] || return 0
    printf '%s\n' "$(( pstart + offset - 1 ))"
}

# Fill LINES and VERSIONS for all three files, failing loudly on anything unreadable.
locate_all() {
    local i file lineno raw version
    for i in 0 1 2; do
        file="${FILES[$i]}"
        [ -f "$file" ] || die "not found: $file"
        case "$i" in
            0) lineno="$(locate_skill)" ;;
            1) lineno="$(locate_plugin)" ;;
            2) lineno="$(locate_marketplace)" ;;
        esac
        [ -n "$lineno" ] || die "could not find ${FIELDS[$i]} in $file"
        raw="$(sed -n "${lineno}p" "$file")"
        version="$(extract_semver "$raw")"
        [ -n "$version" ] || die "no MAJOR.MINOR.PATCH version on line $lineno of $file"
        LINES[$i]="$lineno"
        VERSIONS[$i]="$version"
    done
}

# Replace the version on one known line. Writes through a sibling temp file and copies the
# bytes back, so the target keeps its own inode and mode even if it is a symlink or +x.
write_version() {
    local file="$1" lineno="$2" new="$3" tmp
    tmp="${file}.bump.$$"
    sed "${lineno}s/${SEMVER_GREP}/${new}/" "$file" > "$tmp"
    cat "$tmp" > "$file"
    rm -f "$tmp"
}

# True when $1 is strictly greater than $2, comparing numerically field by field.
version_gt() {
    local a1 a2 a3 b1 b2 b3
    IFS=. read -r a1 a2 a3 <<< "$1"
    IFS=. read -r b1 b2 b3 <<< "$2"
    if [ "$((10#$a1))" -ne "$((10#$b1))" ]; then [ "$((10#$a1))" -gt "$((10#$b1))" ]; return; fi
    if [ "$((10#$a2))" -ne "$((10#$b2))" ]; then [ "$((10#$a2))" -gt "$((10#$b2))" ]; return; fi
    [ "$((10#$a3))" -gt "$((10#$b3))" ]
}

# Exit 1 with the table of the three declarations when they disagree. $1 and $2 are the two closing
# lines, which differ by mode (a bump would erase the evidence; a gate would audit no one version).
refuse_divergence() {
    local i
    if [ "${VERSIONS[0]}" != "${VERSIONS[1]}" ] || [ "${VERSIONS[1]}" != "${VERSIONS[2]}" ]; then
        printf 'bump-version: the three version declarations already disagree.\n\n' >&2
        for i in 0 1 2; do
            printf '  %-8s %s  (%s, line %s)\n' \
                "${VERSIONS[$i]}" "${FILES[$i]}" "${FIELDS[$i]}" "${LINES[$i]}" >&2
        done
        printf '\n%s\n%s\n' "$1" "$2" >&2
        exit 1
    fi
}

# What every failed gate ends with, whichever line of release_gate refused: the command that runs it again.
# It prints and nothing else: the exit status stays the one the gate ended the script with.
gate_failed() {
    printf '\n%s\n  %s\n' "To run the release gate again (it writes nothing in the working tree):" "$RERUN_GATE" >&2
}

# The gate, as a PLAIN call. Never `release_gate || ...` and never inside an `if`: bash switches `set -e` off inside a
# function called there, and a gate line that lost its `|| ok=1` would then fail open (the script would exit 0 on a red
# check). Called plainly, such a line ends the script non-zero, as it always did. The EXIT trap is what still prints the
# re-run command on that path and on every other failed gate; it is set here, just before the gate, so an exit that
# happens earlier (a usage error, a refusal) does not print it, and it does not change the exit status.
run_gate() {
    trap 'gate_rc=$?; [ "$gate_rc" -eq 0 ] || gate_failed' EXIT
    release_gate
}

# `--gate-only`: the release gate on the tree as it is. Reads the three declarations only to refuse a
# divergence; writes nothing in the working tree.
gate_only() {
    GATE_ONLY=1
    locate_all
    refuse_divergence \
        "Reconcile them by hand and commit that as its own fix, then run the gate." \
        "The gate was not run: it audits one release, and these files do not name one."
    printf 'gate only: version %s, nothing in the working tree is written\n' "${VERSIONS[0]}"
    run_gate
}

main() {
    case "${1:-}" in
        -h|--help) usage 0 ;;
    esac
    [ "$#" -eq 1 ] || usage
    case "$1" in
        --gate-only) gate_only; return ;;
        -*) usage ;;
    esac

    local new="$1" current i
    printf '%s\n' "$new" | grep -q "^${SEMVER_GREP}$" \
        || die "'$new' is not a bare MAJOR.MINOR.PATCH version (no leading 'v', no suffix)"

    locate_all

    # The whole point of the script: never bump over an existing divergence.
    refuse_divergence \
        "Reconcile them by hand and commit that as its own fix, then bump." \
        "Bumping now would erase which release each file was left at."

    current="${VERSIONS[0]}"
    version_gt "$new" "$current" \
        || die "$new is not greater than the current version $current"

    for i in 0 1 2; do
        write_version "${FILES[$i]}" "${LINES[$i]}" "$new"
    done

    printf '%s -> %s\n\n' "$current" "$new"
    for i in 0 1 2; do
        printf '  updated  %s  (%s, line %s)\n' "${FILES[$i]}" "${FIELDS[$i]}" "${LINES[$i]}"
    done
    printf '\n%s\n' "Review with 'git diff', then commit the bump with the release."

    run_gate
}

# ---------------------------------------------------------------------------
# The release gate.
#
# check-consistency.py shipped in 3.6.1 with ZERO callers: not in the
# installers' REQUIRED_SCRIPTS, not named in SKILL.md or any reference, and
# there is no CI in this repository to run it. It only ever ran because someone
# remembered to -- and unaided memory missing a drifted fact is the exact
# failure it exists to catch. A checker nobody invokes is worse than no checker,
# because it produces the belief in a net without the net.
#
# This is the one place a release cannot route around: you cannot cut one
# without bumping. It is deliberately NOT shipped to users -- it audits this
# repository's own internal agreement, which is a maintainer's concern and not
# a roadmap author's.
# ---------------------------------------------------------------------------
release_gate() {
    export SDR_RELEASE=1   # a case that cannot run (the real-git ones need root) is a failure here, a skip anywhere else
    local checker="$REPO_ROOT/scripts/check-consistency.py"
    if [[ ! -f "$checker" ]]; then
        printf '\n! %s\n' "$checker is missing — nothing audited this release, so the release is refused." >&2
        return 1
    fi
    if ! command -v python3 >/dev/null 2>&1; then
        printf '\n! %s\n' "python3 not found — consistency check cannot run, and a release that skips it is a release nothing audited, so the release is refused." >&2
        return 1
    fi
    printf '\n%s\n' "Running the consistency check before you release..."
    local ok=0
    # The self-tests' logs go to a run directory of this gate run under the git common directory (never the working tree): the coverage block
    # after the self-test loop reads them. One directory per run, so two gates in two worktrees never read each other's logs; removed at the end.
    local sdrcommon sdrlogs
    sdrcommon=$(env -u GIT_DIR -u GIT_INDEX_FILE -u GIT_OBJECT_DIRECTORY -u GIT_ALTERNATE_OBJECT_DIRECTORIES -u GIT_NAMESPACE -u GIT_WORK_TREE -u GIT_COMMON_DIR -u GIT_PREFIX git -C "$REPO_ROOT" rev-parse --path-format=absolute --git-common-dir) || { printf '\n! %s\n' "the git directory of $REPO_ROOT cannot be read: the self-tests' logs have nowhere to go, so the release is refused." >&2; return 1; }
    case "$sdrcommon" in /*) ;; *) printf '\n! %s\n' "the git directory of $REPO_ROOT is not an absolute path ($sdrcommon), so the release is refused." >&2; return 1 ;; esac
    mkdir -p -- "$sdrcommon/sdr/selftest-logs"
    sdrlogs=$(mktemp -d "$sdrcommon/sdr/selftest-logs/run.XXXXXX") || { printf '\n! %s\n' "no run directory could be made under $sdrcommon/sdr/selftest-logs, so the release is refused." >&2; return 1; }
    python3 "$checker" --root "$REPO_ROOT" || ok=1

    # Every suite that has a key in scripts/fixtures/pipeline/required-cases.json runs through require_cases.py by that key: a suite that
    # prints `0 failed` after silently losing a case is a pass only when the case names it must print are among its lines. No line of this
    # gate passes --output-file (the gate judges a run it made, never a captured output); check-consistency.py requires every key on a line.
    # The coverage block after the self-test loop reads the outputs the loop wrote in this same gate run, in its own run directory, never a
    # captured output from elsewhere.

    # The conversion's refusals, which nobody exercises by hand: the happy path
    # runs every time the script is used, and a guard that stopped working would
    # go unnoticed until the day it was needed. Skipped when the guards' state fixture
    # is absent, which is only true of a tree that has not been set up. What the guards read is the fixture's roadmap
    # (docs/ROADMAP.md of the state tree), so that file is what is checked, under EITHER path: the old one (benchmark/fixture/state)
    # and the new one (scripts/fixtures/conversion/state) that the fixture rewrite creates. To be tightened to the new path alone
    # once that rewrite has merged here.
    local guards="$REPO_ROOT/scripts/check-conversion-guards.py"
    if [[ -f "$guards" && ( -f "$REPO_ROOT/scripts/fixtures/conversion/state/docs/ROADMAP.md" || -f "$REPO_ROOT/benchmark/fixture/state/docs/ROADMAP.md" ) ]]; then
        printf '\n%s\n' "Running the conversion guards..."
        python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" conversion-guards || ok=1
    fi

    # When the pre-commit hook runs the conversion guards, and the release gate's own guards condition above (hook_guards.py reads it).
    printf '\n%s\n' "Running the hook's guard cases (hook_guards.py)..."
    python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" hook-guards || ok=1

    # Every script that carries a --selftest has it run by the release gate, and the list is read from disk:
    # a typed list is a fact with one reader that nobody updates, and ten names typed here once went on
    # for releases while a script with a self-test stood outside them. check-consistency.py reads THIS
    # block (the scan matches the argparse declaration, so a comment that mentions the flag does not count): between the two markers there may be no literal script name, and the scan below must be there.
    # selftest-loop:begin
    local scr stem selftests=()
    while IFS= read -r scr; do selftests+=("$scr"); done < <(grep -l -e 'add_argument("--selftest"' "$REPO_ROOT"/scripts/*.py | sort)
    if [[ ${#selftests[@]} -eq 0 ]]; then
        printf '\n! %s\n' "no script under scripts/ carries a --selftest - the self-tests did not run." >&2
        ok=1
    fi
    for scr in "${selftests[@]}"; do
        printf '\n%s\n' "Running the $(basename "$scr") self-test..."
        stem=${scr##*/}; stem=${stem%.py}
        python3 "$scr" --selftest 2>&1 | tee "$sdrlogs/$stem.log" || ok=1
    done
    # selftest-loop:end
    # The Windows case table covers every case a Linux run of a shipped self-test prints: each key that --coverage-keys names (one per shipped
    # self-test; none while the table holds only windows-kernel) is checked against the log the loop above just wrote. --coverage-keys, not
    # --script-keys: a self-test the Windows lane runs as N shard keys (#39) ran here whole, once, so its N keys are named once, by their
    # family (windows-speckit-gate), and judged together (the union of their sets) against that one log, whose name the family gives.
    # windows-coverage:begin
    local wkeys wkey
    wkeys=$(python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" --table "$REPO_ROOT/scripts/fixtures/pipeline/required-cases-windows.json" --coverage-keys) || ok=1
    for wkey in $wkeys; do
        python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" --table "$REPO_ROOT/scripts/fixtures/pipeline/required-cases-windows.json" --coverage "$wkey" --output-file "$sdrlogs/${wkey#windows-}.log" || ok=1
    done
    # windows-coverage:end
    # The scripts above whose self-test has required cases, again by key: the loop proves each exits 0, these that the named cases ran.
    # The loop names no script and stays read from disk; these lines are the keys' (each self-test runs twice, the price of the loop staying generic).
    printf '\n%s\n' "Running the required cases of the self-tests that have a key..."
    python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" plan-pipeline || ok=1
    python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" status-block || ok=1
    python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" write-agents || ok=1
    python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" check-roadmap || ok=1
    python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" config-guard || ok=1
    python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" record-barrier || ok=1

    # The full replays, which no --selftest above is: the kernel's own cases and mutants (check-kernel.py without --quick), the
    # pipeline's planted defects (plants.py) and the protected clauses against what 3.51.0 shipped (--final). A release that went out
    # without them would carry a kernel nobody replayed. The kernel runs ALONE (this function is serial) and isolated (-I, -B).
    printf '\n%s\n' "Running the kernel's full replay (check-kernel.py)..."
    python3 -B -I "$REPO_ROOT/scripts/check-kernel.py" || ok=1
    printf '\n%s\n' "Running the pipeline's planted defects (plants.py)..."
    python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/plants.py" || ok=1
    printf '\n%s\n' "Running the isolation cases (a script started inside another repository leaves it untouched)..."
    python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" git-isolation || ok=1
    python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" git-isolation-root || ok=1
    printf '\n%s\n' "Running the protected clauses check (protected_clauses.py --final)..."
    python3 -B "$REPO_ROOT/scripts/invariants/protected_clauses.py" --root "$REPO_ROOT" --final || ok=1
    # The scrub's own selftest (about 3 s of work): the plug-in runs it as a check of the consistency run too, and this line is the second caller,
    # so a release is refused when either is taken out. The scan itself (scrub.py --mode fail) is the plug-in's first check.
    printf '\n%s\n' "Running the scrub's own selftest (scrub.py --selftest)..."
    python3 -B "$REPO_ROOT/scripts/invariants/scrub.py" --selftest || ok=1

    # The entry being released must not carry a left placeholder for a measured figure: a draft says where a number goes until a run fills it, and a release
    # that kept one would publish a figure nobody measured. The check reads the CHANGELOG entry of the version SKILL.md declares (the bump above just wrote it);
    # the second line runs its own cases and requires each by name.
    printf '\n%s\n' "Running the release-entry check (no measured figure left unfilled in the entry being released)..."
    python3 -B "$REPO_ROOT/scripts/check-release-entry.py" --root "$REPO_ROOT" || ok=1
    python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" release-entry || ok=1

    # The pipeline's control flow, against stubbed agents: free to run, and the only way
    # to prove who runs after whom before a run spends the owner's quota for hours.
    if command -v node >/dev/null 2>&1; then
        printf '\n%s\n' "Running the pipeline control-flow check..."
        python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" check-pipeline || ok=1
    else
        printf '\n! %s\n' "node not found — the pipeline control-flow check did not run: this release is NOT fully audited (node is optional, so this is a warning, not a refusal)." >&2
    fi

    # The installers, against release archives built from this tree: the one place where a project's local change to its
    # copy of the skill is replaced for good. The suite runs once; where PowerShell exists both keys are judged on that run, and where it
    # does not, the install.ps1 cases did not run and the release is NOT fully audited (said, never skipped in silence).
    if [[ -f "$REPO_ROOT/scripts/check-installers.py" ]]; then
        printf '\n%s\n' "Running the installer check..."
        if command -v pwsh >/dev/null 2>&1 || command -v powershell >/dev/null 2>&1; then
            python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" installers installers-powershell || ok=1
        else
            python3 -B "$REPO_ROOT/scripts/fixtures/pipeline/require_cases.py" installers || ok=1
            printf '\n! %s\n' "PowerShell not found — the install.ps1 cases did not run: this release is NOT fully audited (PowerShell is optional, so this is a warning, not a refusal)." >&2
        fi
    else
        printf '\n! %s\n' "scripts/check-installers.py is missing - the installers were not exercised." >&2
        ok=1
    fi

    # The Windows lane, LAST (after every other step): check-windows.py's replay and the shipped self-tests run by the native Windows Python
    # (scripts/windows-lane.sh), when one answers within 60 s; its logs go under the git common directory. Without one the release is NOT fully audited.
    local winpy="${SDR_WIN_PY:-$(command -v py.exe 2>/dev/null)}"
    if [ -n "$winpy" ] && [ -x "$winpy" ] && timeout 60 "$winpy" -3 -c "import sys" >/dev/null 2>&1; then
        bash "$REPO_ROOT/scripts/windows-lane.sh" "$REPO_ROOT" "$(env -u GIT_DIR -u GIT_INDEX_FILE -u GIT_OBJECT_DIRECTORY -u GIT_ALTERNATE_OBJECT_DIRECTORIES -u GIT_NAMESPACE -u GIT_WORK_TREE -u GIT_COMMON_DIR -u GIT_PREFIX git -C "$REPO_ROOT" rev-parse --path-format=absolute --git-common-dir)/sdr/windows-lane" "$winpy" || ok=1
    else
        printf '\n! %s\n' "native Windows Python not reachable — the Windows cases did not run: this release is NOT fully audited (Windows is optional, so this is a warning, not a refusal)." >&2
    fi

    [[ "$sdrlogs" == "$sdrcommon/sdr/selftest-logs/run."* ]] && rm -rf -- "$sdrlogs"

    if [[ $ok -eq 0 ]]; then
        return 0
    fi
    if [[ $GATE_ONLY -eq 1 ]]; then
        printf '\n%s\n' "✗ A release check failed (gate only: nothing in the working tree was written)." >&2
    else
        printf '\n%s\n' "✗ The version was bumped, but a release check failed." >&2
    fi
    printf '%s\n' "  Do not tag on top of this. Fix what it reported, or satisfy yourself" >&2
    printf '%s\n' "  that the failure is acceptable and say why in the release notes." >&2
    return 1
}

main "$@"
