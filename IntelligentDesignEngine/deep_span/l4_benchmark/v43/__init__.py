"""Offline qualification and blinded, bridge-paired V4.3 repair trials."""

SEED = 20261231
EVAL_BUDGET = 4
MAX_CALLS = 100
ARMS = ("Strong_Rule", "NSGA_II", "SingleShot_LLM", "M_None", "M_Shuffled", "M_Causal")
TEST_IDS = tuple(f"C{i:02}" for i in range(1, 11))
DEV_IDS = tuple(f"DEV{i:02}" for i in range(1, 7))
