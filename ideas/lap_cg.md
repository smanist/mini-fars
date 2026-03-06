# Title: Laplace 1D + CG (two milestones)

## Constraints
- walltime_minutes: 2
- device: cpu
- deps: stdlib + numpy + matplotlib

## Milestones
### M1: Solver correctness
**Goal:** Solve u''=0 on [0,1] with Dirichlet u(0)=0,u(1)=1 using 2nd-order FD + Conjugate gradient; compare to u(x)=x.
**Deliverables:** [metrics_m1.json, report_m1.md, figures/m1_solution.png]
**Verify:**
- residual_inf <= 1e-10
- max_error <= 1e-4
- l2_error <= 5e-5
- monotone_u == true

### M2: Convergence + comparison against SOR
**Depends on:** M1
**Goal:** Verify 2nd-order convergence and compare the convergence rate against SOR, which has been done in previous runs.
**Deliverables:** [metrics_m2.json, report_m2.md, figures/m2_convergence.png, figures/m2_omega_iters.png]
**Verify:**
- l2_error_N401 < l2_error_N201 < l2_error_N101

## Notes
- Default grid for M1: N=201. For convergence: N in {51,101,201,401}.
- Use semilogy in convergence plots.