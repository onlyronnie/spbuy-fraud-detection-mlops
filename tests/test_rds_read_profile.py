import unittest
from unittest.mock import MagicMock, patch

from src.config import ConfigError, Settings
from src.db.connection import get_engine, validate_read_profile

SETTINGS=Settings(rds_host='db.example.test',rds_port=3306,rds_user='test',
                  rds_password='private-fixture-password',rds_db='spbuy')


class ReadProfileTests(unittest.TestCase):
    def test_standard_profile_preserves_existing_helper_configuration(self):
        with patch('src.db.connection.create_engine') as create:
            get_engine(SETTINGS,timeout=7)
        self.assertEqual(create.call_args.args[0].drivername,'mysql+pymysql')
        self.assertEqual(create.call_args.kwargs['connect_args'],{'connect_timeout':7})

    def test_compressed_profile_uses_native_transport_and_does_not_connect(self):
        fake=MagicMock(HAVE_CEXT=True)
        with patch.dict('sys.modules',{'mysql':MagicMock(connector=fake),'mysql.connector':fake}), \
             patch('src.db.connection.create_engine') as create:
            get_engine(SETTINGS,timeout=7,read_profile='compressed')
        url=create.call_args.args[0]
        self.assertEqual(url.drivername,'mysql+mysqlconnector')
        self.assertNotIn(SETTINGS.rds_password,str(url))
        options=create.call_args.kwargs['connect_args']
        self.assertTrue(options['compress']);self.assertFalse(options['use_pure'])
        self.assertFalse(options['allow_local_infile'])
        self.assertEqual(options['connection_timeout'],7)
        self.assertEqual(options['read_timeout'],30)

    def test_invalid_or_unavailable_native_profile_fails_before_engine_creation(self):
        with patch('src.db.connection.create_engine') as create:
            with self.assertRaises(ConfigError):get_engine(SETTINGS,read_profile='unsafe')
            fake=MagicMock(HAVE_CEXT=False)
            with patch.dict('sys.modules',{'mysql':MagicMock(connector=fake),'mysql.connector':fake}):
                with self.assertRaisesRegex(ConfigError,'native connector'):
                    get_engine(SETTINGS,read_profile='compressed')
            create.assert_not_called()


if __name__=='__main__':
    unittest.main()
