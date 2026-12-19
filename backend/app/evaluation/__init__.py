"""Performance evaluation (Phase 4).

This package is the only code outside the generator that reads the hidden ground truth
(app/evaluation/ground_truth.py). It compares stored detection predictions with the
synthetic labels. It never writes detection results, never calls the detection engines
and never feeds labels back into scoring.
"""
