#!/usr/bin/env python3
"""Blind validation quiz for a tone-of-voice profile.

Mixes real fragments by the author with generated imitations, shuffles them
deterministically, and produces a quiz for a human (or a fresh model) to grade.
If the grader reliably tells them apart, the profile is missing something.

Input format: one fragment per block, blocks separated by a line containing
only `---`. Same format for both files.

Usage:
    python3 blind_test.py --real real.txt --generated fake.txt \
        [--seed 7] [--out quiz.md] [--key key.json]
    python3 blind_test.py --key key.json --grade r,g,r,g,g,r,r,g,r,g

Scoring guide (10 samples): 5/10 is coin-flip — the imitation is
indistinguishable; 8+/10 means the voice profile leaks — ask the grader what
gave it away and update the profile.
"""

import argparse
import json
import random
import re
import sys
from pathlib import Path


def load_fragments(path):
    if not Path(path).is_file():
        sys.exit(f"error: {path} not found")
    text = Path(path).read_text(encoding="utf-8")
    frags = [f.strip() for f in re.split(r"(?m)^---\s*$", text) if f.strip()]
    if not frags:
        sys.exit(f"error: no fragments found in {path} (separate blocks with a `---` line)")
    return frags


def grade(key_path, answers):
    if not Path(key_path).is_file():
        sys.exit(f"error: key file {key_path} not found (pass it with --key)")
    key = json.loads(Path(key_path).read_text(encoding="utf-8"))
    guesses = [a.strip().lower()[0] for a in answers.split(",") if a.strip()]
    if any(g not in "rg" for g in guesses):
        sys.exit("error: answers must be r (real) or g (generated), comma-separated")
    if len(guesses) != len(key["order"]):
        sys.exit(f"error: {len(key['order'])} samples in key, {len(guesses)} answers given")
    hits = sum(
        1 for guess, truth in zip(guesses, key["order"])
        if (guess == "r") == (truth == "real")
    )
    n = len(guesses)
    print(f"Grader accuracy: {hits}/{n} ({hits * 100 // n}%)")
    # Distinguishability is distance from chance in either direction:
    # 0/10 means the grader separated the sets perfectly with flipped labels.
    separation = max(hits, n - hits)
    if separation >= 0.8 * n:
        note = " (labels inverted, separation is what counts)" if hits < n / 2 else ""
        print("Verdict: DISTINGUISHABLE — the profile leaks." + note + " "
              "Ask what gave the fakes away, update the profile, regenerate.")
    elif separation <= 0.6 * n:
        print("Verdict: PASSED — near coin-flip, the imitation holds.")
    else:
        print("Verdict: BORDERLINE — acceptable, but worth one more iteration.")
    misses = [i + 1 for i, (g, t) in enumerate(zip(guesses, key["order"]))
              if (g == "r") != (t == "real")]
    if misses:
        print(f"Samples the grader got wrong: {misses}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--real", help="file with real fragments (--- separated)")
    ap.add_argument("--generated", help="file with generated fragments (--- separated)")
    ap.add_argument("--seed", type=int, default=7, help="shuffle seed (default 7)")
    ap.add_argument("--out", default="quiz.md")
    ap.add_argument("--key", default="key.json")
    ap.add_argument("--grade", metavar="R,G,...",
                    help="grade answers against --key: comma list of r/g per sample")
    args = ap.parse_args()

    if args.grade:
        grade(args.key, args.grade)
        return

    if not (args.real and args.generated):
        ap.error("--real and --generated are required (or use --grade)")

    real = [("real", f) for f in load_fragments(args.real)]
    fake = [("generated", f) for f in load_fragments(args.generated)]
    if abs(len(real) - len(fake)) > 1:
        print(f"warning: unbalanced quiz ({len(real)} real vs {len(fake)} generated); "
              "equal counts make the test fair", file=sys.stderr)

    samples = real + fake
    random.Random(args.seed).shuffle(samples)

    lines = [
        "# Blind test: which fragments are real?",
        "",
        f"Below are {len(samples)} fragments. {len(real)} were written by the author, "
        f"{len(fake)} are imitations. For each, answer **real** or **generated**.",
        "",
    ]
    for i, (_, frag) in enumerate(samples, 1):
        lines.append(f"## Sample {i}\n\n> " + frag.replace("\n", "\n> ") + "\n")
    lines.append("---")
    lines.append("Answer with a comma list (r = real, g = generated), e.g. `r,g,g,r,...`, then run:")
    lines.append(f"`python3 {sys.argv[0]} --key {args.key} --grade <your answers>`")

    Path(args.out).write_text("\n".join(lines), encoding="utf-8")
    Path(args.key).write_text(
        json.dumps({"seed": args.seed, "order": [kind for kind, _ in samples]},
                   ensure_ascii=False, indent=2),
        encoding="utf-8")
    print(f"Quiz written to {args.out}; answer key in {args.key} — "
          "do NOT open the key before answering.")


if __name__ == "__main__":
    main()
