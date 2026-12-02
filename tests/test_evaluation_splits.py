import unittest
import pandas as pd
from pandas.testing import assert_frame_equal

from src.ml.splits import candidate_references, reference_digest, frozen_customer_membership


class SplitTests(unittest.TestCase):
    def test_frozen_group_export_contains_only_unique_label_free_base_membership(self):
        refs = candidate_references(self.fixture())
        refs['is_fraud'] = 1
        groups = frozen_customer_membership(refs)
        self.assertEqual(list(groups), ['country_code', 'customer_id', 'split'])
        self.assertEqual(len(groups), 400)
        assert_frame_equal(groups, frozen_customer_membership(refs.iloc[::-1]))
        changed = refs.iloc[:1].copy()
        changed['split'] = 'base_final_test_v1' if changed.split.iloc[0] != 'base_final_test_v1' else 'base_train_v1'
        with self.assertRaises(ValueError):
            frozen_customer_membership(pd.concat([refs, changed]))

    def test_canonical_reference_names_match_training_contract(self):
        refs = candidate_references(self.fixture())
        self.assertEqual(set(refs.split),
                         {'base_train_v1', 'base_selection_val_v1', 'base_final_test_v1'})

    def fixture(self):
        return pd.DataFrame({'country_code': ['MY'] * 800,
                             'customer_id': [f'c{i // 2}' for i in range(800)],
                             'order_id': [f'o{i}' for i in range(800)]})

    def test_customer_disjoint_full_coverage_no_mutation(self):
        data = self.fixture(); before = data.copy(deep=True)
        refs = candidate_references(data)
        self.assertEqual(len(refs), len(data))
        self.assertFalse(refs.duplicated(['country_code', 'order_id']).any())
        self.assertEqual(refs.groupby(['country_code', 'customer_id']).split.nunique().max(), 1)
        assert_frame_equal(data, before)

    def test_input_order_labels_and_index_do_not_affect_assignment(self):
        data = self.fixture(); expected = candidate_references(data)
        changed = data.sample(frac=1, random_state=3).reset_index(drop=True)
        changed['is_fraud'] = 1
        assert_frame_equal(candidate_references(changed), expected)
        self.assertEqual(reference_digest(expected), reference_digest(expected.iloc[::-1]))

    def test_group_membership_is_stable_for_later_orders(self):
        data = self.fixture(); old = candidate_references(data)
        new = pd.DataFrame({'country_code':['MY'], 'order_id':['new'], 'customer_id':['c1']})
        refs = candidate_references(pd.concat([data, new], ignore_index=True))
        self.assertEqual(refs.loc[refs.order_id.eq('new'), 'split'].iloc[0],
                         old.loc[old.customer_id.eq('c1'), 'split'].iloc[0])

    def test_invalid_identity_and_tiny_population_fail(self):
        bad = self.fixture(); bad.loc[0, 'customer_id'] = None
        for data in (bad, pd.concat([self.fixture(), self.fixture().iloc[:1]]),
                     self.fixture().iloc[:2], self.fixture().iloc[:0]):
            with self.assertRaises(ValueError): candidate_references(data)

    def test_country_is_part_of_customer_identity(self):
        refs = candidate_references(self.fixture())
        other = self.fixture(); other['country_code'] = 'PH'
        both = candidate_references(pd.concat([self.fixture(), other]))
        self.assertEqual(len(both), 2 * len(refs))
        self.assertEqual(both[['country_code','customer_id']].drop_duplicates().shape[0], 800)
