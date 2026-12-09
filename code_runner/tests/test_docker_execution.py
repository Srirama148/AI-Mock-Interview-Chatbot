import unittest

from app.main import _run_case


class DockerExecutionIntegrationTests(unittest.TestCase):
	def test_python_executes_real_input(self):
		result = _run_case(
			'a = int(input())\nb = int(input())\nprint(a + b)',
			'Python', '5\n10\n', 5,
		)
		self.assertEqual(result['output'].strip(), '15')
		self.assertEqual(result['return_code'], 0)
		self.assertFalse(result['timed_out'])

	def test_java_compiles_and_executes(self):
		result = _run_case(
			'import java.util.*; public class Main { public static void main(String[] args) '
			'{ Scanner sc = new Scanner(System.in); System.out.println(sc.nextInt() + sc.nextInt()); } }',
			'Java', '5\n10\n', 5,
		)
		self.assertEqual(result['output'].strip(), '15')
		self.assertEqual(result['return_code'], 0)

	def test_c_compiles_and_executes(self):
		result = _run_case(
			'#include <stdio.h>\nint main(void) { int a, b; scanf("%d%d", &a, &b); '
			'printf("%d\\n", a + b); return 0; }',
			'C', '5\n10\n', 5,
		)
		self.assertEqual(result['output'].strip(), '15')
		self.assertEqual(result['return_code'], 0)

	def test_cpp_compiles_and_executes(self):
		result = _run_case(
			'#include <iostream>\nint main() { int a, b; std::cin >> a >> b; std::cout << a + b << "\\n"; }',
			'C++', '5\n10\n', 5,
		)
		self.assertEqual(result['output'].strip(), '15')
		self.assertEqual(result['return_code'], 0)

	def test_c_compilation_error_does_not_run_binary(self):
		result = _run_case('not valid C', 'C', '', 5)
		self.assertEqual(result['return_code'], 42)
		self.assertEqual(result['output'], '')
		self.assertTrue(result['compilation_error'])

	def test_python_runtime_error_is_reported_without_stderr(self):
		result = _run_case('raise RuntimeError("private detail")', 'Python', '', 5)
		self.assertNotEqual(result['return_code'], 0)
		self.assertNotIn('private detail', result['output'])

	def test_python_loop_is_terminated_at_timeout(self):
		result = _run_case('while True: pass', 'Python', '', 1)
		self.assertTrue(result['timed_out'])


if __name__ == '__main__':
	unittest.main()