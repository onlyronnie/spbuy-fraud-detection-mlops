from functools import partial
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import pandas as pd

from scripts.train_shajesh_v1 import build_request, load_partitions
from scripts.log_shajesh_v1 import validated_result


class InputIdentityTests(unittest.TestCase):
    def fixture(self, folder):
        root=Path(folder); sources={}; files={}
        for name in ('customers','orders','labels'):
            path=root/f'{name}_base.csv'; path.write_text('synthetic-source',encoding='utf-8')
            sources[name]=hashlib.sha256(path.read_bytes()).hexdigest()
        for ref,order,customer in [('base_train_v1','o1','c1'),('base_selection_val_v1','o2','c2')]:
            path=root/f'candidate_{ref}.csv'
            pd.DataFrame({'country_code':['MY'],'order_id':[order],
                          'customer_id':[customer],'split':[ref]}).to_csv(path,index=False)
            files[path.name]=hashlib.sha256(path.read_bytes()).hexdigest()
        config={'status':'approved','source_sha256':sources,'reference_files':files,
                'seed':42,'dataset_version':'synthetic-test'}
        joined=pd.DataFrame({'country_code':['MY','MY'],'order_id':['o1','o2'],
                              'customer_id':['c1','c2'],'is_fraud':[0,1]})
        cleaned=SimpleNamespace(customers=None,orders=None,labels=None)
        return root,config,joined,cleaned

    def test_training_loader_does_not_require_or_open_final_reference(self):
        with tempfile.TemporaryDirectory() as folder:
            root,config,joined,cleaned=self.fixture(folder)
            with patch('scripts.train_shajesh_v1.load_batch'), \
                 patch('scripts.train_shajesh_v1.clean_batch',return_value=cleaned), \
                 patch('scripts.train_shajesh_v1.join_labelled_orders',return_value=SimpleNamespace(data=joined)):
                request=build_request(root,root,config,root/'out')
            self.assertEqual(request.train.order_id.tolist(),['o1'])
            self.assertEqual(request.selection.order_id.tolist(),['o2'])
            self.assertFalse((root/'candidate_base_final_test_v1.csv').exists())

    def test_training_only_loads_without_selection_and_forbids_final_reference(self):
        with tempfile.TemporaryDirectory() as folder:
            root, config, joined, cleaned = self.fixture(folder)
            (root / 'candidate_base_selection_val_v1.csv').unlink()
            load = partial(load_partitions, root, root, config)
            with (patch('scripts.train_shajesh_v1.load_batch'),
                  patch('scripts.train_shajesh_v1.clean_batch', return_value=cleaned),
                  patch('scripts.train_shajesh_v1.join_labelled_orders', return_value=SimpleNamespace(data=joined))):
                training, = load(('base_train_v1',))
            self.assertEqual(training.order_id.tolist(), ['o1'])
            with self.assertRaisesRegex(ValueError, 'Only the approved'):
                load(('base_final_test_v1',))

    def test_tampered_source_rejected_before_cleaning(self):
        with tempfile.TemporaryDirectory() as folder:
            root,config,_,_=self.fixture(folder)
            (root/'orders_base.csv').write_text('changed',encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'orders_base.csv'), patch('scripts.train_shajesh_v1.load_batch') as load:
                build_request(root,root,config,root/'out')
            load.assert_not_called()

    def test_logging_rejects_failed_result_before_contacting_server(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'result.json'
            path.write_text(json.dumps({'contract_version':'training-contract-v1-proposal',
                'student_id':'shajesh','model_version':'v1','dataset_version':'fixture',
                'status':'failure','metrics':None,'artifact':None,'error':{'code':'TEST'},
                'demonstration':False}),encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'successful non-demo'):
                validated_result(path)
