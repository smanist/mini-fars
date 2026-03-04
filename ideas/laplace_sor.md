Idea: Implement a simple numerical solver for the 1D Laplace equation u''(x)=0 on [0,1]
with Dirichlet boundary conditions u(0)=0, u(1)=1, using a finite-difference grid and SOR.

Requirements:
- Provide a reference closed-form solution u(x)=x to compute error.
- Report max error and L2 error vs the analytic solution.
- Make a simple plot of u(x) numerical vs analytic.
- Keep it CPU-only and fast (<= 10 seconds).
