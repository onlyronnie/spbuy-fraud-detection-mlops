from pathlib import Path
import tempfile
import unittest

import joblib
import numpy as np
import pandas as pd
from pandas.testing import assert_frame_equal

from src.ml.features import build_features
from src.ml.models.shajesh_v1 import train
from src.ml.training_contract import TrainingRequest, validate_result


class V1Tests(unittest.TestCase):
    def request(self, folder):
        def frame(start, size):
            return pd.DataFrame({'country_code':['MY']*size,
                'order_id':[f'o{i}' for i in range(start,start+size)],
                'customer_id':[f'c{i//2}' for i in range(start,start+size)],
                'order_value':[None if i%13==0 else float((i%9)+1) for i in range(size)],
                'num_items_ordered':[2]*size,'payment_method':['cash']*size,
                'collect_type':['delivery']*size,'is_fraud':[int(i%5==0) for i in range(size)]})
        config={'status':'approved','selection_reference':'base_selection_val_v1',
            'minimum_recall':.6,'group_by_customer':True,'cv_folds':3,
            'approval_links':{n:f'https://github.com/example/fixture/issues/1#{n}'
                              for n in ['shajesh','veron','elan','titus']}}
        return TrainingRequest('shajesh','shajesh-tree-v1',frame(0,150),frame(1000,40),
                               config,42,'synthetic-test-only',Path(folder)/'run')

    def test_fitted_artifact_metrics_and_training_boundary(self):
        with tempfile.TemporaryDirectory() as folder:
            request=self.request(folder); before=request.train.copy(deep=True)
            request.selection['payment_method']='heldout_only'
            request.selection['order_value']=1000000.
            result=train(request); validate_result(result)
            self.assertEqual(result['status'],'success')
            model=joblib.load(result['artifact']['path'])
            self.assertEqual(result['parameters']['algorithm'],'DecisionTreeClassifier')
            self.assertLessEqual(model.pipeline['model'].get_depth(),6)
            self.assertLessEqual(model.pipeline['model'].get_n_leaves(),64)
            numeric=model.pipeline['preprocess'].named_transformers_['numeric']
            self.assertAlmostEqual(numeric['impute'].statistics_[0],build_features(request.train).log_order_value.median())
            categories=model.pipeline['preprocess'].named_transformers_['category']['encode'].categories_[0]
            self.assertNotIn('heldout_only',categories)
            predictions=model.predict(build_features(request.selection))
            private=pd.read_csv(Path(folder)/'run/selection_predictions.csv')
            np.testing.assert_array_equal(predictions,private.prediction)
            self.assertEqual(sum(result['metrics'][k] for k in ['true_positives','false_positives','true_negatives','false_negatives']),40)
            self.assertTrue(all(x['customer_overlap']==0 for x in result['folds']))
            self.assertEqual(result['parameters']['threshold_source'],'training_grouped_out_of_fold')
            assert_frame_equal(request.train,before)

    def test_reproducible_threshold_metrics_and_predictions(self):
        with tempfile.TemporaryDirectory() as folder:
            a=self.request(folder); first=train(a)
            a.artifact_dir=Path(folder)/'repeat'; second=train(a)
            self.assertEqual(first['metrics'],second['metrics'])
            self.assertEqual(first['parameters']['threshold'],second['parameters']['threshold'])
            self.assertEqual(first['training_oof_metrics'],second['training_oof_metrics'])

    def test_rejects_demo_unapproved_and_existing_output(self):
        with tempfile.TemporaryDirectory() as folder:
            request=self.request(folder); request.demonstration=True
            self.assertEqual(train(request)['error']['code'],'INVALID_REQUEST')
            request.demonstration=False; request.evaluation_config['status']='proposed'
            self.assertEqual(train(request)['error']['code'],'INVALID_REQUEST')
            request.evaluation_config['status']='approved'
            request.artifact_dir.mkdir()
            self.assertEqual(train(request)['error']['code'],'ARTIFACT_DIRECTORY_EXISTS')

    def test_selection_changes_cannot_change_training_threshold(self):
        with tempfile.TemporaryDirectory() as folder:
            request=self.request(folder); first=train(request)
            request.artifact_dir=Path(folder)/'different_selection'
            request.selection['is_fraud']=1-request.selection.is_fraud
            second=train(request)
            self.assertEqual(first['parameters']['threshold'],second['parameters']['threshold'])
            self.assertEqual(first['training_oof_metrics'],second['training_oof_metrics'])
