import io
import json
import os
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from backend import main


class GeminiTests(unittest.TestCase):
    def test_generation_and_repair_messages(self):
        messages = [{'role': 'system', 'content': 'Use SQL'},
                    {'role': 'user', 'content': 'How many?'},
                    {'role': 'assistant', 'content': 'bad sql'},
                    {'role': 'user', 'content': 'Try again'}]
        response = {'candidates': [{'content': {'parts': [{'text': 'SELECT COUNT(*) FROM owner_seasons'}]}}]}
        with patch.dict(os.environ, {'GEMINI_API_KEY': 'test-key'}), \
             patch('backend.main.urllib.request.urlopen', return_value=io.BytesIO(json.dumps(response).encode())) as request:
            result = main.llm_chat(messages, temperature=0, max_tokens=400,
                                   deadline=time.monotonic() + 5, slot=0)
        sent = json.loads(request.call_args.args[0].data)
        self.assertEqual([m['role'] for m in sent['contents']], ['user', 'model', 'user'])
        self.assertEqual(sent['systemInstruction']['parts'][0]['text'], 'Use SQL')
        self.assertEqual(main.run_ask_madden_sql(result)[1][0]['COUNT(*)'], 66)

    def test_http_error_does_not_expose_server_response(self):
        error = HTTPError('https://example.com', 402, 'Payment required', {}, io.BytesIO(b'secret'))
        with patch.dict(os.environ, {'GEMINI_API_KEY': 'test-key'}), \
             patch('backend.main.urllib.request.urlopen', side_effect=error):
            with self.assertRaisesRegex(main.LLMUnavailable, 'HTTP 402') as caught:
                main.llm_chat([{'role': 'user', 'content': 'hello'}], temperature=0,
                              max_tokens=400, deadline=time.monotonic() + 5, slot=0)
        self.assertNotIn('secret', str(caught.exception))


if __name__ == '__main__':
    unittest.main()
