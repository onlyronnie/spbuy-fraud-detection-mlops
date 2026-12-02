from copy import deepcopy
import hashlib
import importlib
import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd

from src.ml.splits import candidate_references, frozen_customer_membership


class CumulativePartitionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.module = importlib.import_module('src.ml.cumulative_partitions')

    def fixture(self, directory):
        frame = pd.DataFrame({'country_code': ['MY']*300,
            'order_id': [f'o{i:04}' for i in range(300)],
            'customer_id': [f'c{i//2:04}' for i in range(300)],
            'order_value': [10.]*300, 'num_items_ordered': [2]*300,
            'payment_method': ['cash']*300, 'collect_type': ['delivery']*300,
            'is_fraud': [i%2 for i in range(300)]})
        assignments = candidate_references(frame,42)
        config = {'status': 'approved','protocol_version':'synthetic-fixture','seed':42,'group_by_customer':True,
            'selection_reference':'base_selection_val_v1','minimum_recall':.6,
            'reference_sha256':'a'*64,'reference_files':{},
            'approval_links':{n:f'https://github.com/fixture/evidence/issues/1#{n}'
                              for n in ['shajesh','veron','elan','titus']}}
        for split in ['base_train_v1','base_selection_val_v1']:
            filename=f'candidate_{split}.csv'
            path=directory/filename
            assignments.loc[assignments.split.eq(split)].to_csv(path,index=False,lineterminator='\n')
            config['reference_files'][filename]=hashlib.sha256(path.read_bytes()).hexdigest()
        groups=frozen_customer_membership(assignments)
        group_path=directory/'frozen_base_customers_v1.csv'
        groups.to_csv(group_path,index=False,lineterminator='\n')
        config['frozen_customer_membership']={'filename':group_path.name,
            'sha256':hashlib.sha256(group_path.read_bytes()).hexdigest(),
            'customers':len(groups),'base_reference_sha256':config['reference_sha256']}
        # No final-test reference file exists: accessing it would fail the test.
        return frame,assignments,config

    def baseline(self, train, config):
        config['validation_reuse_state']={'reference_sha256':config['reference_sha256'],
            'selection_round':1,'baseline':{'feature_columns':list(self.module.FEATURE_COLUMNS),
            'training_fraud_rate':float(train.is_fraud.mean()),
            'categories':{c:train[c].astype('string').fillna('<missing>').unique().tolist()
                          for c in self.module.CATEGORICAL_FEATURE_COLUMNS}}}

    def test_new_orders_from_frozen_holdout_customers_never_enter_training(self):
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder); frame,assignments,config=self.fixture(folder)
            original_train,original_selection,_=self.module.partition_cumulative(frame,config,folder)
            extra=frame.copy(); extra['order_id']='new-'+extra.order_id
            cumulative=pd.concat([frame,extra],ignore_index=True)
            train,selection,report=self.module.partition_cumulative(cumulative,config,folder)
            self.assertEqual(len(train),len(original_train)*2)
            self.assertEqual(len(selection),len(original_selection))
            heldout=set(assignments.loc[assignments.split.ne('base_train_v1'),'customer_id'])
            self.assertFalse(set(train.customer_id)&heldout)
            self.assertFalse(report['final_test_reference_opened'])
            self.baseline(train,config)
            request=self.module.prepare_request((cumulative,'fixture-version',{}),config,folder,folder/'artifacts')
            self.assertEqual(request.dataset_version,'fixture-version')
            self.assertFalse(request.demonstration)

    def test_input_order_and_index_do_not_change_partition_frames(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            frame, references, config = self.fixture(folder)
            frame.loc[3, 'collect_type'] = None
            frame['order_value'] = frame.index.astype('float64')
            frame['num_items_ordered'] = pd.array(frame.index, dtype='Int64')
            frame.loc[5, 'num_items_ordered'] = pd.NA
            frame.index = [i // 2 for i in range(len(frame))]
            permuted = frame.sample(frac=1, random_state=7)
            train, selection, report = self.module.partition_cumulative(frame, config, folder)
            other_train, other_selection, other_report = self.module.partition_cumulative(
                permuted, config, folder)
            pd.testing.assert_frame_equal(train, other_train)
            pd.testing.assert_frame_equal(selection, other_selection)
            self.assertEqual(report, other_report)
            self.assertEqual(train.order_id.tolist(), sorted(train.order_id))
            frozen = references.loc[references.split.eq('base_selection_val_v1'), 'order_id']
            self.assertEqual(selection.order_id.tolist(), frozen.tolist())
            expected = frame.set_index('order_id').loc[frozen, ['order_value', 'num_items_ordered']]
            pd.testing.assert_frame_equal(selection[['order_value', 'num_items_ordered']],
                                          expected.reset_index(drop=True))

    def test_missing_frozen_identity_or_reference_tampering_stops_preparation(self):
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder); frame,assignments,config=self.fixture(folder)
            key=assignments.loc[assignments.split.eq('base_selection_val_v1'),'order_id'].iloc[0]
            with self.assertRaisesRegex(ValueError,'lost or changed'):
                self.module.partition_cumulative(frame.loc[frame.order_id.ne(key)],config,folder)
            path=folder/'candidate_base_train_v1.csv';path.write_text('tampered')
            with self.assertRaisesRegex(ValueError,'hash mismatch'):
                self.module.partition_cumulative(frame,config,folder)

    def test_review_triggers_block_promotion_without_blocking_retraining(self):
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);frame,_,config=self.fixture(folder)
            train,_,_=self.module.partition_cumulative(frame,config,folder)
            gate=self.module.check_reuse_state(train,config)
            self.assertFalse(gate['promotion_allowed'])
            self.assertEqual(gate['triggers'],['SELECTION_HISTORY_UNVERIFIED'])
            self.baseline(train,config)
            for change in ['reuse','fraud','category','schema']:
                state=deepcopy(config)
                if change=='reuse':state['validation_reuse_state']['selection_round']=5
                if change=='fraud':state['validation_reuse_state']['baseline']['training_fraud_rate']=.1
                if change=='category':state['validation_reuse_state']['baseline']['categories']['payment_method']=['other']
                if change=='schema':state['validation_reuse_state']['baseline']['feature_columns']=[]
                before=deepcopy(state)
                with self.subTest(trigger=change):
                    gate=self.module.check_reuse_state(train,state)
                    self.assertFalse(gate['promotion_allowed'])
                    self.assertTrue(gate['triggers'])
                    request=self.module.prepare_request((frame,'synthetic-version',{}),state,folder,folder/'artifacts')
                    self.assertFalse(request.evaluation_config['promotion_gate']['promotion_allowed'])
                    self.assertEqual(state,before)

    def test_invalid_frozen_membership_is_rejected_before_engine_creation(self):
        from src.etl.main import build_services
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);_,_,config=self.fixture(folder)
            config.pop('frozen_customer_membership')
            config_path=folder/'config.json';config_path.write_text(json.dumps(config))
            args=SimpleNamespace(prepare_only=False,timeout=5,evaluation_config=config_path,
                partition_entrypoint='src.ml.cumulative_partitions:prepare_request',
                logging_entrypoint='src.ml.tracking:log_model',manifest=folder/'manifest.yaml',reference_dir=folder)
            fake_loader=SimpleNamespace(**{k:MagicMock() for k in
                ['load_cleaned_batch','load_counts','batch_state','record_post_load']})
            modules={'src.etl.clean_incoming':SimpleNamespace(clean_incoming=MagicMock()),
                'src.etl.join_incoming':SimpleNamespace(join_incoming=MagicMock()),
                'src.db.load':fake_loader,
                'src.db.training_data':SimpleNamespace(load_training_data=MagicMock()),
                'src.ml.runner':SimpleNamespace(load_manifest=MagicMock(),run_manifest=MagicMock(),worker_count=lambda: 1,
                                                execution_policy=MagicMock())}
            with patch.dict('sys.modules',modules),patch('src.db.connection.get_engine') as engine, \
                 self.assertRaisesRegex(ValueError,'membership'):
                build_services(args,'synthetic-execution')
            engine.assert_not_called()

    def test_all_first_seen_customers_enter_training_and_keep_originals_frozen(self):
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);frame,_,config=self.fixture(folder)
            train0,selection0,_=self.module.partition_cumulative(frame,config,folder)
            new=frame.copy();new['customer_id']='first-seen-'+new.customer_id;new['order_id']='new-'+new.order_id
            cumulative=pd.concat([frame,new],ignore_index=True)
            train,selection,report=self.module.partition_cumulative(cumulative,config,folder)
            self.assertEqual(len(train),len(train0)+len(new))
            self.assertEqual(len(selection),len(selection0))
            self.assertEqual(report['first_seen_customer_orders_in_training'],len(new))
            self.assertEqual(set(new.order_id),set(train.loc[train.order_id.str.startswith('new-'),'order_id']))
            self.assertFalse(report['final_test_reference_opened'])

    def test_customer_membership_tampering_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);frame,_,config=self.fixture(folder)
            (folder/'frozen_base_customers_v1.csv').write_text('tampered')
            with self.assertRaisesRegex(ValueError,'hash mismatch'):
                self.module.partition_cumulative(frame,config,folder)

    def test_compressed_cumulative_transport_uses_a_separate_read_engine(self):
        from src.etl.main import build_services
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder);frame,_,config=self.fixture(folder)
            train,_,_=self.module.partition_cumulative(frame,config,folder)
            self.baseline(train,config)
            config_path=folder/'config.json';config_path.write_text(json.dumps(config))
            args=SimpleNamespace(prepare_only=False,timeout=5,evaluation_config=config_path,
                partition_entrypoint='src.ml.cumulative_partitions:prepare_request',
                logging_entrypoint='src.ml.tracking:log_model',manifest=folder/'manifest.yaml',
                reference_dir=folder,rds_read_profile='compressed')
            reader=MagicMock(return_value=(frame,'synthetic-version',{'rows':len(frame)}))
            modules={'src.etl.clean_incoming':SimpleNamespace(clean_incoming=MagicMock()),
                'src.etl.join_incoming':SimpleNamespace(join_incoming=MagicMock()),
                'src.db.load':SimpleNamespace(**{k:MagicMock() for k in
                    ['load_cleaned_batch','load_counts','batch_state','record_post_load']}),
                'src.db.training_data':SimpleNamespace(load_training_data=reader),
                'src.ml.runner':SimpleNamespace(load_manifest=lambda _: {'tasks': [{}]},run_manifest=MagicMock(),
                                                worker_count=lambda: 1,execution_policy=MagicMock())}
            with patch.dict('sys.modules',modules),patch('src.db.connection.get_engine') as engine, \
                 patch('src.etl.main._publisher_budget',return_value=0), \
                 patch('src.db.connection.validate_read_profile',create=True) as validate:
                services,_=build_services(args,'synthetic-execution')
                engine.assert_not_called();validate.assert_called_once_with('compressed')
                _,_,report=services.cumulative()
                engine.assert_called_once_with(read_profile='compressed')
                self.assertEqual(report['read_profile'],'compressed')
                reader.assert_called_once_with(engine.return_value, phases={})
                services.close();engine.return_value.dispose.assert_called_once()


if __name__ == '__main__':
    unittest.main()
