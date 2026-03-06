# mini-fars Idea Markdown Schema

Use this schema to write `idea.md` files that are format-consistent for `mini-fars`.

## Required structure

1. A title heading:
   - `# Title: <short human-readable title>`
2. A milestones section:
   - `## Milestones`
3. One or more milestone blocks:
   - `### <milestone id and name>`
   - Optional fields recognized by parser:
     - `**Goal:** <text>`
     - `**Depends on:** <text>`
     - `**Deliverables:** <text>`
     - `**Verify:**` followed by one or more `- <condition>` lines

## Optional sections

- `## Constraints`
- `## Notes`
- `## Support Resources` (recommended when using extra files)

### Support resources rules

- Each entry must be a bullet path line: `- path/to/file_or_dir`
- Backtick wrapping is allowed: ``- `path/to/file` ``
- Paths may be files or directories.
- Relative paths are resolved against the idea file directory.
- If `## Support Resources` exists but has no valid bullet paths, bundle creation fails.

## Canonical template

```markdown
# Title: <project title>

## Constraints
- walltime_minutes: <number>
- device: cpu
- deps: stdlib + numpy + matplotlib

## Support Resources
- data/train.csv
- data/test.csv
- ../shared/math_derivation.md

## Milestones
### M1: <name>
**Goal:** <what must be achieved>
**Deliverables:** [metrics_m1.json, report_m1.md]
**Verify:**
- <assertion 1>
- <assertion 2>

### M2: <name>
**Depends on:** M1
**Goal:** <next objective>
**Deliverables:** [metrics_m2.json, report_m2.md, figures/result.png]
**Verify:**
- <assertion 1>

## Notes
- <extra implementation guidance>
```

## Minimal valid example

```markdown
# Title: Example

## Milestones
### M1: Smoke test
**Goal:** Run end-to-end and produce metrics/report.
**Verify:**
- check passes
```
