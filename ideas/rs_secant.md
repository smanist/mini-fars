# Title: Root solve 1D - secant (two milestones)

## Constraints
- walltime_minutes: 0.5
- device: cpu
- deps: stdlib + numpy + matplotlib

## Milestones
### M1: Solver correctness
**Goal:** Solve for the root of f(x)=x^3-0.5 on [0,1] using the secant method; compare to truth 0.5^{1/3}.
**Deliverables:** [metrics_m1.json, report_m1.md, figures/m1_convergence.png]
**Verify:**
- l2_error <= 1e-8
- monotone_x == true

### M2: Convergence study
**Depends on:** M1
**Goal:** Verify convergence over a range of initial guesses on [0,1], and compare with the Newton's method, which has been done in a previous run.
**Deliverables:** [metrics_m2.json, m2_convergence_history.json, report_m2.md, figures/m2_convergence.png]
**Verify:**
- l2_error <= 1e-8
- monotone_x == true

## Notes
- Initial guess sweep for M2: {0.2, 0.4, 0.6, 0.8}.
- Use log scales appropriately in convergence plots.
- Save convergence histories of the trials.