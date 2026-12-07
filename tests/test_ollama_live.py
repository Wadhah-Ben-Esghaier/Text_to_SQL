"""Opt-in real-model smoke test. Never enabled in the normal CI."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from db import DATABASE_PATH, read_schema, run_query, run_query_with_columns
from ollama_client import OllamaClient
from pipeline import ask


@unittest.skipUnless(os.environ.get('T2S_TEST_OLLAMA') == '1',
                     'Real Ollama test is opt-in: set T2S_TEST_OLLAMA=1')
class LiveOllamaTests(unittest.TestCase):
    def test_counts_customers_end_to_end(self):
        model = os.environ.get('T2S_OLLAMA_MODEL', 'qwen2.5:0.5b')
        result = ask(
            'How many customers are there? Return only the total number of customers.',
            OllamaClient(model=model), read_schema(DATABASE_PATH),
            run_query_with_columns,
        )
        self.assertEqual(result.rows, run_query('SELECT COUNT(*) FROM Customer'))


if __name__ == '__main__':
    unittest.main()
