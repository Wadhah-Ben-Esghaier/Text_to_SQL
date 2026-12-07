"""HTTP adapter contract tests: every transport call is replaced, no server needed."""

import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from llm import LLMError
from ollama_client import OllamaClient, build_prompt


class OllamaClientTests(unittest.TestCase):
    def test_sends_non_streaming_request_and_reads_text(self):
        answer = 'SELECT Name FROM Artist'
        response = io.BytesIO(json.dumps({'done': True, 'response': answer}).encode())
        with patch('ollama_client.urlopen', return_value=response) as http:
            result = OllamaClient(model='test-model', timeout=17).to_sql(
                'Quels artistes ?', 'Artist(ArtistId, Name)')
        self.assertEqual(result, answer)
        request = http.call_args.args[0]
        self.assertEqual(request.full_url, 'http://localhost:11434/api/generate')
        self.assertEqual(request.get_method(), 'POST')
        self.assertEqual(request.get_header('Content-type'), 'application/json')
        self.assertEqual(http.call_args.kwargs['timeout'], 17)
        payload = json.loads(request.data)
        self.assertEqual(payload['model'], 'test-model')
        self.assertIs(payload['stream'], False)
        self.assertEqual(payload['options'], {'temperature': 0})
        self.assertIn('Quels artistes ?', payload['prompt'])
        self.assertIn('Artist(ArtistId, Name)', payload['prompt'])
        self.assertTrue(response.closed)

    def test_prompt_describes_actual_subset(self):
        prompt = build_prompt('QUESTION', 'SCHEMA')
        for fragment in ['at most one INNER JOIN', 'COUNT(*)', 'SUM(column)', 'AVG(column)',
                         'Do not use SELECT *', 'multiple statements', 'Schema:\nSCHEMA',
                         'Question:\nQUESTION']:
            with self.subTest(fragment=fragment):
                self.assertIn(fragment, prompt)

    def test_connection_and_timeout_errors_are_actionable(self):
        for failure in [URLError('connection refused'), TimeoutError('too slow')]:
            with self.subTest(failure=failure):
                with patch('ollama_client.urlopen', side_effect=failure):
                    with self.assertRaisesRegex(LLMError, 'Open Ollama'):
                        OllamaClient().to_sql('question', 'schema')

    def test_missing_model_suggests_pull(self):
        failure = HTTPError('http://localhost', 404, 'missing', {}, io.BytesIO(b'{}'))
        with patch('ollama_client.urlopen', side_effect=failure):
            with self.assertRaisesRegex(LLMError, 'ollama pull test-model'):
                OllamaClient(model='test-model').to_sql('question', 'schema')

    def test_other_http_errors_are_reported(self):
        failure = HTTPError('http://localhost', 500, 'failure', {}, io.BytesIO(b'{}'))
        with patch('ollama_client.urlopen', side_effect=failure):
            with self.assertRaisesRegex(LLMError, 'HTTP 500'):
                OllamaClient().to_sql('question', 'schema')

    def test_malformed_empty_or_incomplete_responses_are_refused(self):
        cases = [
            (b'not json', 'invalid JSON'),
            (b'\xff', 'invalid JSON'),
            (b'[]', 'instead of an object'),
            (b'{"error": "out of memory"}', 'out of memory'),
            (b'{"done": false, "response": "SELECT Name"}', 'incomplete'),
            (b'{"done": true}', 'empty or non-text'),
            (b'{"done": true, "response": 42}', 'empty or non-text'),
            (b'{"done": true, "response": "  "}', 'empty or non-text'),
        ]
        for body, message in cases:
            with self.subTest(body=body):
                with patch('ollama_client.urlopen', return_value=io.BytesIO(body)):
                    with self.assertRaisesRegex(LLMError, message):
                        OllamaClient().to_sql('question', 'schema')

    def test_configuration_is_validated(self):
        for timeout in [0, -1, float('nan'), float('inf')]:
            with self.subTest(timeout=timeout):
                with self.assertRaises(ValueError):
                    OllamaClient(timeout=timeout)
        with self.assertRaises(ValueError):
            OllamaClient(model=' ')


if __name__ == '__main__':
    unittest.main()
