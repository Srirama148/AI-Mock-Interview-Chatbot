import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app


class RunnerApiTests(unittest.TestCase):
	def setUp(self):
		self.token_patch = patch('app.main.TOKEN', 'runner-test-token')
		self.token_patch.start()
		self.addCleanup(self.token_patch.stop)
		self.client = TestClient(app)
		self.headers = {'Authorization': 'Bearer runner-test-token'}

	def test_endpoints_require_token(self):
		self.assertEqual(self.client.get('/v1/capabilities').status_code, 401)
		response = self.client.post('/v1/execute', json={
			'programming_language': 'Python', 'source_code': 'print(1)', 'stdin': '',
		})
		self.assertEqual(response.status_code, 401)

	@patch('app.main._available_languages', return_value=['Python', 'Java'])
	def test_capabilities_only_reports_detected_runtimes(self, available_languages):
		response = self.client.get('/v1/capabilities', headers=self.headers)
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.json(), {
			'isolated': True,
			'languages': ['Python', 'Java'],
			'timeout_seconds': 5,
		})

	@patch('app.main._run_case', return_value={'return_code': 0, 'output': '15\n', 'timed_out': False})
	def test_python_execution_reports_actual_output_and_score(self, run_case):
		response = self.client.post('/v1/execute', headers=self.headers, json={
			'programming_language': 'Python',
			'source_code': 'a = int(input())\nb = int(input())\nprint(a + b)',
			'test_cases': [{'input': '5\n10\n', 'expected_output': '15', 'visible': True}],
			'timeout_seconds': 5,
		})
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.json()['output'], '15\n')
		self.assertEqual(response.json()['score'], 100.0)
		run_case.assert_called_once()

	@patch('app.main._run_case', return_value={'return_code': 0, 'output': 'not the answer', 'timed_out': False})
	def test_wrong_output_is_failed(self, run_case):
		response = self.client.post('/v1/execute', headers=self.headers, json={
			'programming_language': 'Python', 'source_code': 'print("wrong")',
			'test_cases': [{'input': '', 'expected_output': 'right', 'visible': True}],
		})
		self.assertFalse(response.json()['test_results'][0]['passed'])
		self.assertEqual(response.json()['score'], 0.0)

	@patch('app.main._run_case', return_value={'return_code': 1, 'output': '', 'timed_out': False})
	def test_runtime_error_is_reported_without_details(self, run_case):
		response = self.client.post('/v1/execute', headers=self.headers, json={
			'programming_language': 'Python', 'source_code': 'raise RuntimeError("secret path")',
			'test_cases': [{'input': '', 'expected_output': '', 'visible': True}],
		})
		self.assertEqual(response.json()['runtime_status'], 'error')
		self.assertNotIn('secret path', response.text)

	def test_unknown_language_is_rejected(self):
		response = self.client.post('/v1/execute', headers=self.headers, json={
			'programming_language': 'Ruby', 'source_code': 'puts 1', 'stdin': '',
		})
		self.assertEqual(response.status_code, 400)

	@patch('app.main._run_case', return_value={
		'return_code': 42, 'output': '', 'timed_out': False, 'compilation_error': True,
	})
	def test_compilation_error_is_reported(self, run_case):
		response = self.client.post('/v1/execute', headers=self.headers, json={
			'programming_language': 'C', 'source_code': 'invalid',
			'test_cases': [{'input': '', 'expected_output': '', 'visible': True}],
		})
		self.assertEqual(response.json()['compilation_status'], 'error')
		self.assertEqual(response.json()['error_type'], 'compilation')

	@patch('app.main._run_case', return_value={
		'return_code': 42, 'output': '', 'timed_out': False, 'compilation_error': False,
	})
	def test_runtime_exit_42_is_not_a_compilation_error(self, run_case):
		response = self.client.post('/v1/execute', headers=self.headers, json={
			'programming_language': 'Python', 'source_code': 'raise SystemExit(42)',
			'test_cases': [{'input': '', 'expected_output': '', 'visible': True}],
		})
		self.assertEqual(response.json()['compilation_status'], 'not_required')
		self.assertEqual(response.json()['runtime_status'], 'error')
		self.assertEqual(response.json()['error_type'], 'runtime')

	@patch('app.main._run_case', return_value={'return_code': 124, 'output': '', 'timed_out': True})
	def test_execution_timeout_is_reported(self, run_case):
		response = self.client.post('/v1/execute', headers=self.headers, json={
			'programming_language': 'Python', 'source_code': 'while True: pass',
			'test_cases': [{'input': '', 'expected_output': '', 'visible': True}],
		})
		self.assertTrue(response.json()['timeout_status'])
		self.assertEqual(response.json()['return_code'], 124)

	@patch('app.main._run_case', side_effect=[
		{'return_code': 0, 'output': 'a', 'timed_out': False},
		{'return_code': 0, 'output': 'secret-output', 'timed_out': False},
	])
	def test_hidden_case_output_is_not_returned_and_score_is_server_calculated(self, run_case):
		response = self.client.post('/v1/execute', headers=self.headers, json={
			'programming_language': 'Python', 'source_code': 'print(input())',
			'test_cases': [
				{'input': 'a', 'expected_output': 'a', 'visible': True},
				{'input': 'secret-input', 'expected_output': 'secret-output', 'visible': False},
			],
		})
		data = response.json()
		self.assertEqual(data['tests_passed'], 2)
		self.assertEqual(data['score'], 100.0)
		self.assertNotIn('secret-input', response.text)
		self.assertNotIn('secret-output', response.text)
		self.assertNotIn('output', data['test_results'][1])
		self.assertEqual(run_case.call_count, 2)


if __name__ == '__main__':
	unittest.main()