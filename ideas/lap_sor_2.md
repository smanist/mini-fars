# Title: Laplace 1D + SOR (two milestones)

## Constraints
- walltime_minutes: 2
- device: cpu
- deps: stdlib + numpy + matplotlib

## Milestones
### M1: Solver correctness
**Goal:** Solve u''=0 on [0,1] with Dirichlet u(0)=0,u(1)=1 using 2nd-order FD + SOR; compare to u(x)=x.
**Deliverables:** [metrics_m1.json, report_m1.md, figures/m1_solution.png]
**Verify:**
- residual_inf <= 1e-10
- max_error <= 1e-4
- l2_error <= 5e-5
- monotone_u == true

### M2: Convergence + ω study
**Depends on:** M1
**Goal:** Verify 2nd-order convergence and that SOR improves iterations vs ω=1.
**Deliverables:** [metrics_m2.json, report_m2.md, figures/m2_convergence.png, figures/m2_omega_iters.png]
**Verify:**
- p_est >= 1.8
- l2_error_N401 < l2_error_N201 < l2_error_N101
- iters_w1p8 < iters_w1p0

## Notes
- Default grid for M1: N=201. For convergence: N in {51,101,201,401}.
- ω sweep for M2: {1.0,1.3,1.6,1.8,1.9}.
- Use semilogy in convergence plots.