import tempfile
import unittest
from pathlib import Path
import storage

class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        storage.DATA_DIR = Path(self.tmp.name)
        storage.PORTFOLIO_FILE = storage.DATA_DIR / 'portfolios.json'
        storage.CACHE_FILE = storage.DATA_DIR / 'cache.json'

    def tearDown(self):
        self.tmp.cleanup()

    def test_portfolio_add_remove(self):
        self.assertEqual(storage.add_symbol('فولاد'), ['فولاد'])
        self.assertEqual(storage.add_symbol('فولاد'), ['فولاد'])
        self.assertEqual(storage.remove_symbol('فولاد'), [])

    def test_cache_round_trip(self):
        data = {'price': 123, 'fetched_at': '2026-01-01T00:00:00+00:00'}
        storage.save_cached('فولاد', data)
        self.assertEqual(storage.get_cached('فولاد'), data)

if __name__ == '__main__':
    unittest.main()
