"""Behavioral tests for the one-shot metrics exercise; no application imports."""
import copy
import importlib.util
import json
import random
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("lesson13_detect", ROOT / "detect.py")
detector = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(detector)


class DetectorTests(unittest.TestCase):
    def setUp(self):
        self.policy = json.loads((ROOT / "policy.json").read_text())
        self.policy["baseline"]["min_samples"] = 3
        self.policy["baseline"]["sigma_floor_fraction_of_mean"] = 0
        self.data = {
            "schema_version": 1, "data_kind": "synthetic",
            "cohort": {"workflow": "fixture", "job": "python", "runner": "ubuntu-24.04",
                       "event": "pull_request", "runtime": "3.11"},
            "baseline": [self.row("b1", 9), self.row("b2", 10), self.row("b3", 11)],
            "observations": [],
        }

    @staticmethod
    def row(identity, value, **extra):
        return {"id": identity, "duration_seconds": value, "status": "completed",
                "conclusion": "success", **extra}

    def run_values(self, values, **kwargs):
        self.data["observations"] = [self.row("o" + str(i), v, **kwargs) for i, v in enumerate(values)]
        return detector.analyze(self.data, self.policy)

    def test_mean_and_sample_deviation_have_independent_expected_values(self):
        result = self.run_values([10])
        self.assertEqual(result["baseline"]["mean_seconds"], 10)
        self.assertEqual(result["baseline"]["sample_sigma_seconds"], 1)
        self.assertEqual(result["status"], "ANALYZED")

    def test_exact_one_two_three_sigma_boundaries_select_policy(self):
        result = self.run_values([10.99, 11, 12, 13])
        self.assertEqual([s["band"] for s in result["signals"]], [0, 1, 2, 3])
        self.assertEqual([s["action"] for s in result["signals"]],
                         ["none", "log", "read_only_diagnosis", "intent_draft_proposal"])

    def test_spike_proposes_only_a_draft_without_execution(self):
        result = self.run_values([25])
        signal = result["signals"][0]
        self.assertEqual(signal["band"], 3)
        self.assertEqual(signal["action"], "intent_draft_proposal")
        self.assertFalse(signal["execution_allowed"])
        self.assertTrue(signal["human_approval_required"])
        self.assertFalse(result["production_monitoring_ready"])

    def test_failed_fast_job_can_be_an_anomaly_too(self):
        result = self.run_values([1], conclusion="failure")
        self.assertEqual(result["signals"][0]["band"], 3)
        self.assertEqual(result["signals"][0]["direction"], "low")

    def test_gradual_drift_crosses_bands_against_frozen_baseline(self):
        result = self.run_values([10.5, 11.5, 12.5, 13.5])
        self.assertEqual([s["band"] for s in result["signals"]], [0, 1, 2, 3])
        self.assertEqual(result["baseline"]["mean_seconds"], 10)

    def test_no_baseline_does_not_invent_zero_variance_or_call_diagnosis(self):
        self.data["baseline"] = []
        result = self.run_values([25])
        self.assertEqual(result["status"], "INSUFFICIENT_BASELINE")
        self.assertEqual(result["signals"], [])
        self.assertEqual(result["action"], "log")

    def test_too_few_samples_remain_insufficient(self):
        self.data["baseline"] = self.data["baseline"][:2]
        self.assertEqual(self.run_values([25])["status"], "INSUFFICIENT_BASELINE")

    def test_cold_start_still_rejects_invalid_eligible_observations(self):
        self.data["baseline"] = []
        for value in [-1, float("nan"), float("inf"), True, "12"]:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self.run_values([value])

    def test_missing_measurement_is_logged_without_anomaly(self):
        signal = self.run_values([None])["signals"][0]
        self.assertEqual(signal["status"], "DATA_UNAVAILABLE")
        self.assertIsNone(signal["band"])
        self.assertEqual(signal["action"], "log")

    def test_skipped_and_incomplete_jobs_do_not_form_baseline(self):
        self.data["baseline"] = [
            self.row("b1", 9), self.row("b2", -1, conclusion="skipped"),
            self.row("b3", 11, status="in_progress"),
        ]
        self.assertEqual(self.run_values([25])["status"], "INSUFFICIENT_BASELINE")

    def test_skipped_observation_is_not_a_fast_job_alarm(self):
        signal = self.run_values([-1], conclusion="skipped")["signals"][0]
        self.assertEqual(signal["status"], "DATA_UNAVAILABLE")
        self.assertEqual(signal["action"], "log")

    def test_near_zero_mean_and_zero_variance_use_explicit_floor(self):
        self.data["baseline"] = [self.row("b"+str(i), 0.001) for i in range(3)]
        result = self.run_values([0.002])
        self.assertEqual(result["baseline"]["effective_sigma_seconds"], 1)
        self.assertEqual(result["signals"][0]["band"], 0)
        self.assertTrue(result["baseline"]["scale_is_floored"])

    def test_negative_nonfinite_boolean_and_text_measurements_rejected(self):
        for value in [-1, float("nan"), float("inf"), True, "12"]:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self.run_values([value])

    def test_nonfinite_negative_and_boolean_baseline_values_rejected(self):
        for value in [-1, float("nan"), float("inf"), True]:
            with self.subTest(value=value):
                self.data["baseline"][0]["duration_seconds"] = value
                with self.assertRaises(ValueError):
                    self.run_values([10])

    def test_different_cohort_is_not_pooled(self):
        self.data["baseline"][0]["cohort"] = {**self.data["cohort"], "runtime": "3.14"}
        with self.assertRaises(ValueError):
            self.run_values([25])

    def test_duplicate_observation_ids_are_not_double_counted(self):
        self.data["observations"] = [self.row("same", 13), self.row("same", 13)]
        with self.assertRaises(ValueError):
            detector.analyze(self.data, self.policy)

    def test_observation_cannot_leak_into_baseline(self):
        self.data["observations"] = [self.row("b1", 13)]
        with self.assertRaises(ValueError):
            detector.analyze(self.data, self.policy)

    def test_response_policy_is_consumed_from_config(self):
        self.policy["response_policy"]["3"] = "read_only_diagnosis"
        self.assertEqual(self.run_values([25])["signals"][0]["action"], "read_only_diagnosis")

    def test_threshold_change_affects_behavior(self):
        self.policy["thresholds"] = {
            "log": 2, "read_only_diagnosis": 4, "intent_draft": 6, "direction": "two_sided"}
        self.assertEqual([s["band"] for s in self.run_values([11, 12, 14, 16])["signals"]],
                         [0, 1, 2, 3])

    def test_malformed_policy_or_execution_permission_rejected(self):
        changes = [
            ("safety", "automatic_execution", True),
            ("thresholds", "log", 5),
            ("baseline", "sigma_floor_seconds", 0),
            ("response_policy", "3", "deploy"),
        ]
        for section, key, value in changes:
            with self.subTest(section=section, key=key):
                p = copy.deepcopy(self.policy)
                p[section][key] = value
                with self.assertRaises(ValueError):
                    detector.analyze(self.data, p)

    def test_ordinary_variation_does_not_create_diagnosis(self):
        result = self.run_values([9.1, 9.8, 10, 10.7, 10.99])
        self.assertTrue(all(s["action"] == "none" for s in result["signals"]))

    def test_healthy_speedup_still_requires_human_diagnosis_not_bug_claim(self):
        signal = self.run_values([1], conclusion="success")["signals"][0]
        self.assertEqual(signal["band"], 3)
        self.assertNotIn("root_cause", signal)
        self.assertFalse(signal["execution_allowed"])

    def test_normal_fixture_can_have_false_alarms_without_authorizing_a_fix(self):
        self.data["baseline"] = [self.row("b1", 99), self.row("b2", 100), self.row("b3", 101)]
        rng = random.Random(42)
        result = self.run_values([rng.gauss(100, 1) for _ in range(1000)])
        alarms = [s for s in result["signals"] if s["band"] == 3]
        self.assertGreater(len(alarms), 0)
        self.assertLess(len(alarms), 20)
        self.assertTrue(all(s["human_approval_required"] and not s["execution_allowed"] for s in alarms))

    def test_inputs_are_not_mutated_and_results_are_repeatable(self):
        self.data["observations"] = [self.row("o1", 13)]
        before = copy.deepcopy((self.data, self.policy))
        first = detector.analyze(self.data, self.policy)
        self.assertEqual(first, detector.analyze(self.data, self.policy))
        self.assertEqual((self.data, self.policy), before)

    def test_no_observations_is_explicit(self):
        result = detector.analyze(self.data, self.policy)
        self.assertEqual(result["status"], "NO_OBSERVATIONS")
        self.assertEqual(result["signals"], [])

    def test_summary_action_keeps_the_most_urgent_recommendation(self):
        self.assertEqual(self.run_values([13, 10])["action"], "intent_draft_proposal")

    def test_actual_job_cannot_be_counted_twice_with_different_labels(self):
        provenance = {"run_id": 123, "run_attempt": 1, "job_id": 456}
        self.data["observations"] = [self.row("a", 13, **provenance), self.row("b", 13, **provenance)]
        with self.assertRaises(ValueError):
            detector.analyze(self.data, self.policy)

    def test_unbounded_config_cannot_produce_infinite_control_limits(self):
        self.policy["thresholds"]["intent_draft"] = 1e308
        with self.assertRaises(ValueError):
            self.run_values([25])

    def test_boolean_schema_version_is_not_integer_version_one(self):
        self.data["schema_version"] = True
        with self.assertRaises(ValueError):
            self.run_values([25])

    def test_unlabelled_data_rejected(self):
        self.data.pop("data_kind")
        with self.assertRaises(ValueError):
            self.run_values([25])

    def test_synthetic_records_cannot_be_reported_as_real_github_data(self):
        self.data["data_kind"] = "real_github"
        with self.assertRaises(ValueError):
            self.run_values([25])

    def test_cli_reports_anomaly_and_invalid_json_with_real_exit_codes(self):
        self.data["observations"] = [self.row("o1", 1000)]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data, config = root / "data.json", root / "config.json"
            data.write_text(json.dumps(self.data))
            config.write_text(json.dumps(self.policy))
            command = [sys.executable, "-B", str(ROOT / "detect.py"),
                       "--dataset", str(data), "--policy", str(config)]
            run = subprocess.run(command, capture_output=True, text=True, timeout=10)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(json.loads(run.stdout)["signals"][0]["band"], 3)
            data.write_text("{")
            run = subprocess.run(command, capture_output=True, text=True, timeout=10)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(json.loads(run.stdout)["status"], "ERROR")


if __name__ == "__main__":
    unittest.main()
