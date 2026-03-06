# Title: Spline fit 1D

## Constraints
- walltime_minutes: 0.5
- device: cpu
- deps: stdlib + numpy + matplotlib

## Support Resources
- data/data_train.csv
- data/data_test.csv

## Milestones
### M1: Spline fit
**Goal:** Use `data/data_train.csv` to fit a linear spline curve, predict on `data/data_test.csv`, and record the error.
**Deliverables:** [metrics_m1.json, prediction_error.json, report_m1.md, figures/prediction.png]
**Verify:**
- train_error <= 1e-12
- test_error <= 1e-1

## Notes
- Include prediction of training data in the plot.
- Save prediction errors.
