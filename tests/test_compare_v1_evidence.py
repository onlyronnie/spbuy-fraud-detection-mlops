from copy import deepcopy
from fractions import Fraction
import unittest

from scripts.compare_v1_evidence import ROOT, eligible_ranking, read_json, render, validation_metrics


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.config = read_json(ROOT / 'config/model_evaluation.json')
        self.reference = read_json(ROOT / 'docs/evaluation_reference_manifest.json')
        self.evidence = read_json(ROOT / 'docs/evidence/v1_comparison.json')

    def test_counts_determine_eligibility_and_conditional_ranking(self):
        results = {row['model_version']: validation_metrics(row, self.config, self.reference)
                   for row in self.evidence}
        floor = Fraction(str(self.config['minimum_recall']))
        self.assertEqual(eligible_ranking(results, 'shajesh-logreg-v1', floor),
                         ['elan-hgb-v1', 'shajesh-tree-v1'])
        self.assertEqual(eligible_ranking(results, 'shajesh-tree-v1', floor), ['elan-hgb-v1'])
        self.assertGreater(results['titus-mlp-v1'][0], results['elan-hgb-v1'][0])

    def test_exact_recall_floor_and_precision_order(self):
        floor = Fraction(3, 5)
        rows = {
            'below_but_rounds_up': (Fraction(9, 10), Fraction(5999999, 10000000), None, ()),
            'exactly_at_floor': (Fraction(2900001, 10000000), floor, None, ()),
            'eligible_lower_precision': (Fraction(29, 100), Fraction(7, 10), None, ()),
        }
        self.assertEqual(eligible_ranking(rows, None, floor),
                         ['exactly_at_floor', 'eligible_lower_precision'])

    def test_reject_confusion_totals_and_mismatched_metrics(self):
        for field in ('true_positives', 'precision', 'recall', 'f1'):
            with self.subTest(field=field):
                row = deepcopy(self.evidence[0])
                row['metrics'][field] += 1
                with self.assertRaisesRegex(ValueError, 'disagree'):
                    validation_metrics(row, self.config, self.reference)

    def test_missing_incompatible_and_duplicate_candidate_withhold_ranking(self):
        rows = deepcopy(self.evidence[1:])
        rows[0]['reference_sha256'] = 'wrong reference'
        rows[1]['run_id'] = None
        rows.append(deepcopy(rows[-1]))
        report, errors = render(self.config, self.reference, rows)
        self.assertEqual(errors, {
            'elan-hgb-v1': 'Missing candidate evidence',
            'veron-v1-logreg': 'Missing or incompatible reference_sha256',
            'titus-mlp-v1': 'Missing or invalid run_id',
            'shajesh-tree-v1': 'Duplicate candidate evidence',
        })
        self.assertIn('ranking withheld', report)
        self.assertNotIn('If the team uses', report)

    def test_reference_manifest_must_match_approved_identity(self):
        self.reference['dataset_version'] = 'wrong dataset'
        with self.assertRaisesRegex(ValueError, 'configuration and reference manifest disagree'):
            render(self.config, self.reference, self.evidence)

    def test_current_veron_run_and_reproducible_report(self):
        report, errors = render(self.config, self.reference, self.evidence)
        self.assertFalse(errors)
        self.assertIn('5f6b1a962147409087f7752e4a80bc8a', report)
        self.assertNotIn('dd2f827e54ea4a5aa0744e007ac7efb3', report)
        self.assertEqual(report, (ROOT / 'docs/v1_comparison.md').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
