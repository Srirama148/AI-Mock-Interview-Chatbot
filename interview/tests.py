from io import StringIO
from datetime import timedelta
from decimal import Decimal
import json
import os
from types import SimpleNamespace
from unittest.mock import patch

import httpx
from openai import AuthenticationError

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import UserProfile
from interview.ai_service import _validate_evaluation_response, evaluate_interview_answer, generate_interview_question
from interview.models import (
	Answer,
	CodingAssessmentConfig,
	CodingQuestion,
	CodingSubmission,
	Evaluation,
	Interview,
	InterviewQuestion,
	Question,
)
from interview.services import (
	assign_questions_to_interview,
	generate_question_for_assignment,
	get_fallback_question,
	select_questions,
)

User = get_user_model()


@override_settings(LLM_PROVIDER='openai', LLM_API_KEY='')
class InterviewSetupTests(TestCase):
	@classmethod
	def setUpTestData(cls):
		call_command('seed_questions', stdout=StringIO())

	def setUp(self):
		self.owner = User.objects.create_user(username='owner', password='Safe-password-95!')
		self.other_user = User.objects.create_user(username='other', password='Safe-password-95!')

	def valid_setup_data(self):
		return {
			'job_role': Interview.JobRole.PYTHON_DEVELOPER,
			'domain': Interview.Domain.PYTHON,
			'difficulty': Interview.Difficulty.MEDIUM,
			'interview_type': Interview.InterviewType.TECHNICAL,
			'number_of_questions': '5',
		}

	def test_setup_requires_login(self):
		response = self.client.get(reverse('interview_setup'))

		self.assertEqual(response.status_code, 302)
		self.assertIn('/login/', response.url)

	def test_setup_page_shows_all_configuration_fields(self):
		self.client.force_login(self.owner)

		response = self.client.get(reverse('interview_setup'))

		self.assertEqual(response.status_code, 200)
		self.assertTemplateUsed(response, 'interview/setup.html')
		for label in ('Job Role', 'Domain', 'Difficulty', 'Interview Type', 'Number of Questions'):
			self.assertContains(response, label)
		self.assertContains(response, 'Python Developer')

	def test_valid_setup_creates_owned_in_progress_interview(self):
		self.client.force_login(self.owner)

		response = self.client.post(reverse('interview_setup'), self.valid_setup_data())

		interview = Interview.objects.get()
		self.assertEqual(response.status_code, 302)
		self.assertRedirects(
			response,
			reverse('interview_detail', kwargs={'interview_id': interview.pk}),
		)
		self.assertEqual(interview.user, self.owner)
		self.assertEqual(interview.status, Interview.Status.IN_PROGRESS)
		self.assertEqual(interview.total_score, 0)
		self.assertIsNone(interview.completed_at)
		self.assertEqual(interview.number_of_questions, 5)
		assignments = list(interview.assigned_questions.order_by('question_order'))
		self.assertEqual(len(assignments), 5)
		self.assertEqual([item.question_order for item in assignments], [1, 2, 3, 4, 5])
		self.assertEqual({item.question.category for item in assignments}, {Question.Category.TECHNICAL})
		self.assertEqual(
			len({item.question_id for item in assignments}),
			len(assignments),
		)

	@override_settings(LLM_PROVIDER='openai', LLM_API_KEY='')
	def test_python_technical_setup_displays_saved_bank_fallback(self):
		self.client.force_login(self.owner)
		setup_response = self.client.post(reverse('interview_setup'), self.valid_setup_data())
		interview = Interview.objects.latest('pk')

		response = self.client.get(setup_response.url)
		first_assignment = interview.assigned_questions.get(question_order=1)

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'Question 1 of 5')
		self.assertContains(response, first_assignment.question.question_text)
		self.assertEqual(first_assignment.question.category, Question.Category.TECHNICAL)
		self.assertEqual(first_assignment.question.domain, Question.Domain.PYTHON)
		self.assertEqual(first_assignment.question.difficulty, Question.Difficulty.MEDIUM)
		self.assertEqual(first_assignment.question.source, Question.Source.QUESTION_BANK)

	def test_invalid_configuration_does_not_create_interview(self):
		self.client.force_login(self.owner)
		data = self.valid_setup_data()
		data['difficulty'] = 'Impossible'

		response = self.client.post(reverse('interview_setup'), data)

		self.assertEqual(response.status_code, 200)
		self.assertEqual(Interview.objects.count(), 0)
		self.assertContains(response, 'Select a valid choice')

	def test_model_defaults_status_score_and_timestamps(self):
		interview = Interview.objects.create(user=self.owner, **self.valid_setup_data())

		self.assertEqual(interview.status, Interview.Status.NOT_STARTED)
		self.assertEqual(interview.total_score, 0)
		self.assertIsNotNone(interview.created_at)
		self.assertIsNone(interview.completed_at)

	@override_settings(LLM_PROVIDER='openai', LLM_API_KEY='')
	@patch('interview.views.evaluate_interview_answer', return_value={
		'relevance_score': 8,
		'clarity_score': 7,
		'completeness_score': 6,
		'communication_score': 8,
		'overall_score': 7,
		'strengths': ['Relevant.'],
		'weaknesses': [],
		'suggestions': [],
		'improved_answer': 'A complete answer.',
	})
	def test_detail_displays_setup_and_only_owner_can_view(self, evaluate):
		interview = Interview.objects.create(
			user=self.owner,
			status=Interview.Status.IN_PROGRESS,
			**self.valid_setup_data(),
		)
		assign_questions_to_interview(interview)
		self.client.force_login(self.owner)

		response = self.client.get(
			reverse('interview_detail', kwargs={'interview_id': interview.pk}),
		)
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'AI Mock Interview')
		self.assertContains(response, 'Python Developer')
		self.assertContains(response, 'Medium')
		self.assertContains(response, 'Question 1 of 5')
		self.assertContains(response, 'What is the difference between a list and a tuple in Python?')
		self.assertContains(response, 'Answer clearly and honestly.')
		self.client.post(
			reverse('submit_answer_placeholder', kwargs={'interview_id': interview.pk}),
			{'answer': 'A list is mutable; a tuple is immutable.', 'question_number': '1'},
		)
		next_response = self.client.get(
			reverse('interview_detail', kwargs={'interview_id': interview.pk}),
			{'question': 2},
		)
		self.assertContains(next_response, 'Question 2 of 5')
		self.assertContains(next_response, 'What are Python decorators')

		self.client.force_login(self.other_user)
		other_response = self.client.get(
			reverse('interview_detail', kwargs={'interview_id': interview.pk}),
		)
		self.assertEqual(other_response.status_code, 404)
		self.assertNotIn(b'Python Developer', other_response.content)

	def test_dashboard_shows_only_current_users_interviews(self):
		owned_interview = Interview.objects.create(
			user=self.owner,
			status=Interview.Status.IN_PROGRESS,
			**self.valid_setup_data(),
		)
		Interview.objects.create(
			user=self.other_user,
			status=Interview.Status.IN_PROGRESS,
			job_role=Interview.JobRole.JAVA_DEVELOPER,
			domain=Interview.Domain.JAVA,
			difficulty=Interview.Difficulty.HARD,
			interview_type=Interview.InterviewType.HR,
			number_of_questions=10,
		)
		self.client.force_login(self.owner)

		response = self.client.get(reverse('dashboard'))

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'My Interviews')
		self.assertContains(response, 'Python Developer')
		self.assertNotContains(response, 'Java Developer')
		self.assertEqual(list(response.context['interviews']), [owned_interview])

		
	def test_dashboard_shows_empty_state_without_interviews(self):
		self.client.force_login(self.owner)

		response = self.client.get(reverse('dashboard'))

		self.assertContains(response, 'You have not completed any interviews yet.')

	def test_category_selection_and_mixed_distribution(self):
		for interview_type, expected_category in (
			(Interview.InterviewType.HR, Question.Category.HR),
			(Interview.InterviewType.BEHAVIORAL, Question.Category.BEHAVIORAL),
			(Interview.InterviewType.SITUATIONAL, Question.Category.SITUATIONAL),
		):
			with self.subTest(interview_type=interview_type):
				interview = Interview(
					user=self.owner,
					job_role=Interview.JobRole.PYTHON_DEVELOPER,
					domain=Interview.Domain.PYTHON,
					difficulty=Interview.Difficulty.MEDIUM,
					interview_type=interview_type,
					number_of_questions=5,
				)
				selected = select_questions(interview)
				self.assertEqual(len(selected), 5)
				self.assertEqual({question.category for question in selected}, {expected_category})

		mixed_interview = Interview(
			user=self.owner,
			job_role=Interview.JobRole.PYTHON_DEVELOPER,
			domain=Interview.Domain.PYTHON,
			difficulty=Interview.Difficulty.MEDIUM,
			interview_type=Interview.InterviewType.MIXED,
			number_of_questions=5,
		)
		mixed_categories = {question.category for question in select_questions(mixed_interview)}
		self.assertEqual(len(mixed_categories), 4)

		full_length_hr_interview = Interview(
			user=self.owner,
			job_role=Interview.JobRole.PYTHON_DEVELOPER,
			domain=Interview.Domain.PYTHON,
			difficulty=Interview.Difficulty.MEDIUM,
			interview_type=Interview.InterviewType.HR,
			number_of_questions=15,
		)
		self.assertEqual(len(select_questions(full_length_hr_interview)), 15)

	@override_settings(LLM_PROVIDER='openai', LLM_API_KEY='')
	def test_setup_and_question_display_for_hr_behavioral_situational_and_mixed(self):
		self.client.force_login(self.owner)
		cases = (
			(Interview.InterviewType.HR, {Question.Category.HR}),
			(Interview.InterviewType.BEHAVIORAL, {Question.Category.BEHAVIORAL}),
			(Interview.InterviewType.SITUATIONAL, {Question.Category.SITUATIONAL}),
			(
				Interview.InterviewType.MIXED,
				{
					Question.Category.TECHNICAL,
					Question.Category.HR,
					Question.Category.BEHAVIORAL,
					Question.Category.SITUATIONAL,
				},
			),
		)

		for interview_type, expected_categories in cases:
			with self.subTest(interview_type=interview_type):
				profile, _ = UserProfile.objects.get_or_create(
					user=self.owner,
					defaults={'full_name': self.owner.username},
				)
				profile.attempt_count = 0
				profile.locked_at = None
				profile.unlock_at = None
				profile.save(update_fields=('attempt_count', 'locked_at', 'unlock_at', 'updated_at'))
				data = self.valid_setup_data()
				data['interview_type'] = interview_type
				setup_response = self.client.post(reverse('interview_setup'), data)
				self.assertEqual(setup_response.status_code, 302)
				interview = Interview.objects.latest('pk')
				detail_response = self.client.get(setup_response.url)
				assignments = list(interview.assigned_questions.select_related('question'))
				self.assertEqual(detail_response.status_code, 200)
				self.assertContains(detail_response, 'Question 1 of 5')
				self.assertTrue({item.question.category for item in assignments}.issubset(expected_categories))
				if interview_type == Interview.InterviewType.MIXED:
					self.assertEqual({item.question.category for item in assignments}, expected_categories)

	def test_selection_falls_back_to_general_and_handles_small_bank(self):
		Question.objects.all().delete()
		general_question = Question.objects.create(
			question_text='What are the main stages in a typical software development life cycle?',
			category=Question.Category.TECHNICAL,
			domain=Question.Domain.GENERAL,
			difficulty=Question.Difficulty.EASY,
			job_role=Question.JobRole.GENERAL,
		)
		interview = Interview(
			user=self.owner,
			job_role=Interview.JobRole.JAVA_DEVELOPER,
			domain=Interview.Domain.CPP,
			difficulty=Interview.Difficulty.HARD,
			interview_type=Interview.InterviewType.TECHNICAL,
			number_of_questions=5,
		)

		self.assertEqual(select_questions(interview), [general_question])

	def test_fallback_priority_and_exclusion(self):
		Question.objects.all().delete()
		question_data = [
			('Exact role, domain, and difficulty', 'Python', 'Medium', 'Python Developer'),
			('Same domain and difficulty', 'Python', 'Medium', 'Software Engineer'),
			('Same difficulty', 'Database', 'Medium', 'Data Analyst'),
			('Same category only', 'Java', 'Easy', 'Java Developer'),
			('General fallback', 'General', 'Easy', 'General'),
		]
		questions = [
			Question.objects.create(
				question_text=text,
				category=Question.Category.TECHNICAL,
				domain=domain,
				difficulty=difficulty,
				job_role=job_role,
			)
			for text, domain, difficulty, job_role in question_data
		]
		interview = Interview(
			user=self.owner,
			job_role=Interview.JobRole.PYTHON_DEVELOPER,
			domain=Interview.Domain.PYTHON,
			difficulty=Interview.Difficulty.MEDIUM,
			interview_type=Interview.InterviewType.TECHNICAL,
			number_of_questions=5,
		)

		selected = []
		for _ in questions:
			question = get_fallback_question(
				interview,
				Question.Category.TECHNICAL,
				excluded_question_ids=[item.pk for item in selected],
			)
			selected.append(question)

		self.assertEqual(selected, questions)

	def test_seed_command_is_idempotent(self):
		first_output = StringIO()
		call_command('seed_questions', stdout=first_output)
		count_after_first_run = Question.objects.count()

		second_output = StringIO()
		call_command('seed_questions', stdout=second_output)

		self.assertGreaterEqual(count_after_first_run, 40)
		self.assertEqual(Question.objects.count(), count_after_first_run)
		self.assertIn('Questions added: 0', second_output.getvalue())
		self.assertIn('No duplicate questions created.', second_output.getvalue())

	@override_settings(LLM_PROVIDER='openai', LLM_API_KEY='')
	def test_diagnostic_command_reports_missing_key_and_fallback(self):
		output = StringIO()
		with patch('openai.OpenAI') as openai_client:
			call_command('diagnose_llm', stdout=output)

		self.assertIn('[OK] Django configuration loaded', output.getvalue())
		self.assertIn('[ERROR] LLM_API_KEY is missing', output.getvalue())
		self.assertIn('[OK] Question-bank fallback is available', output.getvalue())
		openai_client.assert_not_called()

	@override_settings(LLM_PROVIDER='openai', LLM_API_KEY='diagnostic-test-key', LLM_MODEL='gpt-4o-mini')
	def test_diagnostic_command_validates_mocked_structured_response(self):
		mock_response = SimpleNamespace(
			choices=[SimpleNamespace(message=SimpleNamespace(content=(
				'{"question":"What does a software test verify?",'
				'"category":"Technical","domain":"General","difficulty":"Easy"}'
			)))]
		)
		output = StringIO()

		with patch.dict(os.environ, {'LLM_PROVIDER': 'openai', 'LLM_API_KEY': 'diagnostic-test-key', 'LLM_MODEL': 'gpt-4o-mini'}):
			with patch('dotenv.dotenv_values', return_value={
				'LLM_PROVIDER': 'openai',
				'LLM_API_KEY': 'diagnostic-test-key',
				'LLM_MODEL': 'gpt-4o-mini',
			}):
				with patch('openai.OpenAI') as openai_client:
					openai_client.return_value.chat.completions.create.return_value = mock_response
					call_command('diagnose_llm', stdout=output)

		self.assertIn('[OK] LLM test request successful', output.getvalue())
		self.assertIn('[OK] Structured response validated', output.getvalue())
		self.assertNotIn('diagnostic-test-key', output.getvalue())

	@override_settings(LLM_PROVIDER='openai', LLM_API_KEY='diagnostic-invalid-key', LLM_MODEL='gpt-4o-mini')
	def test_diagnostic_command_handles_invalid_key_without_leaking_it(self):
		provider_response = httpx.Response(
			401,
			request=httpx.Request('POST', 'https://api.openai.com/v1/chat/completions'),
		)
		output = StringIO()

		with patch.dict(os.environ, {'LLM_PROVIDER': 'openai', 'LLM_API_KEY': 'diagnostic-invalid-key', 'LLM_MODEL': 'gpt-4o-mini'}):
			with patch('dotenv.dotenv_values', return_value={
				'LLM_PROVIDER': 'openai',
				'LLM_API_KEY': 'diagnostic-invalid-key',
				'LLM_MODEL': 'gpt-4o-mini',
			}):
				with patch('openai.OpenAI') as openai_client:
					openai_client.return_value.chat.completions.create.side_effect = AuthenticationError(
						'Invalid API key',
						response=provider_response,
						body={'error': {'message': 'invalid_api_key'}},
					)
					call_command('diagnose_llm', stdout=output)

		self.assertIn('[ERROR] LLM authentication failed; check the API key', output.getvalue())
		self.assertIn('[WARNING] LLM generation unavailable; interview questions will use the question bank', output.getvalue())
		self.assertNotIn('diagnostic-invalid-key', output.getvalue())
		self.assertNotIn('invalid_api_key', output.getvalue())

	@patch('interview.views.evaluate_interview_answer')
	def test_answer_submission_saves_answer_and_evaluation(self, evaluate):
		evaluate.return_value = {
			'relevance_score': 8,
			'clarity_score': 7,
			'completeness_score': 6,
			'communication_score': 8,
			'overall_score': 7,
			'strengths': ['Relevant.'],
			'weaknesses': [],
			'suggestions': ['Add an example.'],
			'improved_answer': 'A more complete response.',
		}
		interview = Interview.objects.create(
			user=self.owner,
			status=Interview.Status.IN_PROGRESS,
			**self.valid_setup_data(),
		)
		assign_questions_to_interview(interview)
		self.client.force_login(self.owner)

		expected_url = (
			f"{reverse('interview_detail', kwargs={'interview_id': interview.pk})}?question=2"
		)
		response = self.client.post(
			reverse('submit_answer_placeholder', kwargs={'interview_id': interview.pk}),
			{'answer': 'My sample answer', 'question_number': '1'},
			follow=True,
		)

		self.assertEqual(response.redirect_chain, [(expected_url, 302)])
		self.assertEqual(InterviewQuestion.objects.filter(interview=interview).count(), 5)
		answer = Answer.objects.get(interview_question__interview=interview, user=self.owner)
		self.assertEqual(answer.answer_text, 'My sample answer')
		self.assertEqual(answer.evaluation.overall_score, 7)

	def test_answer_submission_rejects_get(self):
		interview = Interview.objects.create(user=self.owner, **self.valid_setup_data())
		self.client.force_login(self.owner)
		response = self.client.get(
			reverse('submit_answer_placeholder', kwargs={'interview_id': interview.pk}),
		)
		self.assertEqual(response.status_code, 405)
		self.assertEqual(Answer.objects.count(), 0)

	@patch('interview.services.generate_interview_question', return_value=None)
	def test_ai_failure_keeps_bank_question_and_is_not_retried_on_refresh(self, generate):
		interview = Interview.objects.create(
			user=self.owner,
			status=Interview.Status.IN_PROGRESS,
			**self.valid_setup_data(),
		)
		assignment = assign_questions_to_interview(interview)[0]

		self.assertTrue(generate_question_for_assignment(assignment.pk))
		self.assertFalse(generate_question_for_assignment(assignment.pk))
		assignment.refresh_from_db()
		self.assertTrue(assignment.generation_attempted)
		self.assertEqual(assignment.question.source, Question.Source.QUESTION_BANK)


@override_settings(LLM_PROVIDER='openai', LLM_API_KEY='')
class AnswerEvaluationTests(TestCase):
	@classmethod
	def setUpTestData(cls):
		call_command('seed_questions', stdout=StringIO())

	def setUp(self):
		self.owner = User.objects.create_user(username='answer-owner', password='Safe-password-95!')
		self.other_user = User.objects.create_user(username='answer-other', password='Safe-password-95!')
		self.interview = Interview.objects.create(
			user=self.owner,
			job_role=Interview.JobRole.PYTHON_DEVELOPER,
			domain=Interview.Domain.PYTHON,
			difficulty=Interview.Difficulty.MEDIUM,
			interview_type=Interview.InterviewType.TECHNICAL,
			number_of_questions=5,
			status=Interview.Status.IN_PROGRESS,
		)
		self.assignments = assign_questions_to_interview(self.interview)

	def valid_setup_data(self):
		return {
			'job_role': Interview.JobRole.PYTHON_DEVELOPER,
			'domain': Interview.Domain.PYTHON,
			'difficulty': Interview.Difficulty.MEDIUM,
			'interview_type': Interview.InterviewType.TECHNICAL,
			'number_of_questions': '5',
		}

	@staticmethod
	def valid_evaluation():
		return {
			'relevance_score': 8,
			'clarity_score': 7,
			'completeness_score': 6,
			'communication_score': 8,
			'overall_score': 7,
			'strengths': ['Directly addresses the question.'],
			'weaknesses': ['Could explain trade-offs.'],
			'suggestions': ['Add a concise example.'],
			'improved_answer': 'A focused, accurate answer with a relevant example.',
		}

	def submit_url(self):
		return reverse('submit_answer_placeholder', kwargs={'interview_id': self.interview.pk})

	@override_settings(
		LLM_PROVIDER='lm_studio',
		LLM_BASE_URL='http://localhost:1234/v1',
		LLM_MODEL='qwen/qwen3-4b-2507',
		LLM_API_KEY='',
	)
	@patch('openai.OpenAI')
	def test_valid_lm_studio_evaluation_json_is_accepted(self, openai_client):
		import json

		openai_client.return_value.chat.completions.create.return_value = SimpleNamespace(
			choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(self.valid_evaluation())))],
		)
		result = evaluate_interview_answer(
			job_role='Python Developer',
			domain='Python',
			interview_type='Technical',
			difficulty='Medium',
			question_category='Technical',
			question_text='How do Python generators work?',
			answer_text='They yield values lazily from an iterator.',
		)

		self.assertEqual(result['overall_score'], 7)
		openai_client.assert_called_once_with(
			api_key='lm-studio',
			base_url='http://localhost:1234/v1',
			timeout=120.0,
			max_retries=0,
		)
		call = openai_client.return_value.chat.completions.create.call_args.kwargs
		self.assertEqual(call['model'], 'qwen/qwen3-4b-2507')
		self.assertEqual(call['response_format'], {'type': 'text'})
		self.assertIn('How do Python generators work?', call['messages'][1]['content'])

	@override_settings(LLM_PROVIDER='lm_studio', LLM_MODEL='qwen/qwen3-4b-2507', LLM_API_KEY='')
	@patch('interview.ai_service._create_llm_client')
	def test_malformed_llm_json_returns_no_evaluation(self, create_client):
		create_client.return_value.chat.completions.create.return_value = SimpleNamespace(
			choices=[SimpleNamespace(message=SimpleNamespace(content='not valid JSON'))],
		)
		result = evaluate_interview_answer(
			job_role='Python Developer',
			domain='Python',
			interview_type='Technical',
			difficulty='Medium',
			question_category='Technical',
			question_text='How do Python generators work?',
			answer_text='They yield values.',
		)
		self.assertIsNone(result)

	def test_invalid_json_and_out_of_range_scores_are_rejected(self):
		self.assertIsNone(_validate_evaluation_response('{not json'))
		invalid = self.valid_evaluation()
		invalid['overall_score'] = 10.1
		self.assertIsNone(_validate_evaluation_response(invalid))
		invalid = self.valid_evaluation()
		invalid['relevance_score'] = -1
		self.assertIsNone(_validate_evaluation_response(invalid))

	def test_missing_fields_and_wrong_feedback_types_are_rejected(self):
		invalid = self.valid_evaluation()
		del invalid['communication_score']
		self.assertIsNone(_validate_evaluation_response(invalid))
		invalid = self.valid_evaluation()
		invalid['strengths'] = 'not an array'
		self.assertIsNone(_validate_evaluation_response(invalid))
		invalid = self.valid_evaluation()
		invalid['improved_answer'] = ['not a string']
		self.assertIsNone(_validate_evaluation_response(invalid))

	def test_score_model_rejects_values_outside_zero_to_ten(self):
		answer = Answer.objects.create(
			interview_question=self.assignments[0],
			user=self.owner,
			answer_text='A submitted response.',
		)
		values = self.valid_evaluation()
		values['overall_score'] = 11
		evaluation = Evaluation(answer=answer, **values)
		with self.assertRaises(ValidationError):
			evaluation.full_clean()

	@patch('interview.views.evaluate_interview_answer')
	def test_authenticated_user_submits_and_saves_answer_and_evaluation(self, evaluate):
		evaluate.return_value = self.valid_evaluation()
		self.client.force_login(self.owner)

		response = self.client.post(self.submit_url(), {'question_number': '1', 'answer': 'A clear answer.'})

		self.assertEqual(response.status_code, 302)
		answer = Answer.objects.get(interview_question=self.assignments[0], user=self.owner)
		self.assertEqual(answer.answer_text, 'A clear answer.')
		self.assertEqual(answer.evaluation.overall_score, 7)
		evaluate.assert_called_once()
		self.assertEqual(evaluate.call_args.kwargs['question_text'], self.assignments[0].question.question_text)

	def test_unauthenticated_user_cannot_submit_answer(self):
		response = self.client.post(self.submit_url(), {'question_number': '1', 'answer': 'Answer'})
		self.assertEqual(response.status_code, 302)
		self.assertIn('/login/', response.url)
		self.assertEqual(Answer.objects.count(), 0)

	def test_empty_answer_is_rejected(self):
		self.client.force_login(self.owner)
		response = self.client.post(self.submit_url(), {'question_number': '1', 'answer': '   '})
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'Enter an answer before submitting.')
		self.assertEqual(Answer.objects.count(), 0)

	@patch('interview.views.evaluate_interview_answer')
	def test_user_cannot_submit_to_another_users_interview(self, evaluate):
		self.client.force_login(self.other_user)
		response = self.client.post(self.submit_url(), {'question_number': '1', 'answer': 'Answer'})
		self.assertEqual(response.status_code, 404)
		self.assertEqual(Answer.objects.count(), 0)
		evaluate.assert_not_called()

	def test_user_cannot_view_another_users_evaluation(self):
		answer = Answer.objects.create(
			interview_question=self.assignments[0],
			user=self.owner,
			answer_text='Private candidate answer.',
		)
		Evaluation.objects.create(answer=answer, **self.valid_evaluation())
		self.client.force_login(self.other_user)
		response = self.client.get(
			reverse('interview_detail', kwargs={'interview_id': self.interview.pk}),
		)
		self.assertEqual(response.status_code, 404)
		self.assertNotIn(b'Private candidate answer.', response.content)

	def test_interview_resumes_at_first_unevaluated_question_with_saved_transcript(self):
		first_answer = Answer.objects.create(
			interview_question=self.assignments[0],
			user=self.owner,
			answer_text='My first saved answer.',
		)
		Evaluation.objects.create(answer=first_answer, **self.valid_evaluation())
		Answer.objects.create(
			interview_question=self.assignments[1],
			user=self.owner,
			answer_text='My saved answer awaiting evaluation.',
		)
		self.client.force_login(self.owner)

		response = self.client.get(
			reverse('interview_detail', kwargs={'interview_id': self.interview.pk}),
		)

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.context['question_number'], 2)
		self.assertEqual(response.context['completed_questions'], 2)
		self.assertEqual(response.context['progress_percent'], 40)
		self.assertEqual(response.context['remaining_questions'], 3)
		self.assertContains(response, 'My first saved answer.')
		self.assertContains(response, 'My saved answer awaiting evaluation.')
		self.assertContains(response, 'Question 2 of 5')

	def test_completed_interview_redirects_to_existing_result_page(self):
		self.interview.status = Interview.Status.COMPLETED
		self.interview.save(update_fields=['status'])
		self.client.force_login(self.owner)

		response = self.client.get(reverse('interview_detail', kwargs={'interview_id': self.interview.pk}))

		self.assertRedirects(
			response,
			reverse('interview_result', kwargs={'interview_id': self.interview.pk}),
		)

	def test_completed_interview_does_not_accept_another_answer(self):
		self.interview.status = Interview.Status.COMPLETED
		self.interview.save(update_fields=['status'])
		self.client.force_login(self.owner)

		response = self.client.post(
			self.submit_url(),
			{'question_number': '1', 'answer': 'This must not be saved.'},
		)

		self.assertRedirects(response, reverse('interview_result', kwargs={'interview_id': self.interview.pk}))
		self.assertFalse(Answer.objects.exists())

	def test_answer_submission_keeps_csrf_protection(self):
		client = Client(enforce_csrf_checks=True)
		client.force_login(self.owner)
		client.get(reverse('interview_detail', kwargs={'interview_id': self.interview.pk}))

		response = client.post(
			self.submit_url(),
			{'question_number': '1', 'answer': 'A CSRF-protected answer.'},
		)

		self.assertEqual(response.status_code, 403)
		self.assertFalse(Answer.objects.exists())

	@patch('interview.views.evaluate_interview_answer', return_value=None)
	def test_saved_answer_cannot_be_edited_when_retrying_evaluation(self, evaluate):
		answer = Answer.objects.create(
			interview_question=self.assignments[0],
			user=self.owner,
			answer_text='Original answer.',
		)
		self.client.force_login(self.owner)
		self.client.post(
			self.submit_url(),
			{'question_number': '1', 'answer': 'Replacement answer.'},
		)
		answer.refresh_from_db()
		self.assertEqual(answer.answer_text, 'Original answer.')
		self.assertFalse(Evaluation.objects.filter(answer=answer).exists())
		evaluate.assert_not_called()

	@patch('interview.views.evaluate_interview_answer', return_value=None)
	def test_answer_remains_saved_when_evaluation_fails_and_can_retry(self, evaluate):
		self.client.force_login(self.owner)
		self.client.post(self.submit_url(), {'question_number': '1', 'answer': 'Keep this answer.'})
		answer = Answer.objects.get(interview_question=self.assignments[0], user=self.owner)
		self.assertEqual(answer.answer_text, 'Keep this answer.')
		self.assertFalse(Evaluation.objects.filter(answer=answer).exists())

		evaluate.return_value = self.valid_evaluation()
		self.client.post(self.submit_url(), {'question_number': '1', 'action': 'retry_evaluation'})
		answer.refresh_from_db()
		self.assertEqual(answer.answer_text, 'Keep this answer.')
		self.assertTrue(Evaluation.objects.filter(answer=answer).exists())
		self.assertEqual(evaluate.call_count, 2)

	@patch('interview.views.evaluate_interview_answer', side_effect=RuntimeError('private evaluator detail'))
	def test_unexpected_evaluation_error_is_safe_and_saved_answer_remains_visible(self, evaluate):
		self.client.force_login(self.owner)

		response = self.client.post(
			self.submit_url(),
			{'question_number': '1', 'answer': 'Keep this answer when evaluation fails.'},
			follow=True,
		)

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'Your answer was saved, but AI evaluation is temporarily unavailable.')
		self.assertContains(response, 'Keep this answer when evaluation fails.')
		self.assertNotContains(response, 'private evaluator detail')
		self.assertEqual(Answer.objects.get().answer_text, 'Keep this answer when evaluation fails.')

	@patch('interview.views.evaluate_interview_answer', return_value=None)
	def test_candidate_cannot_skip_an_unanswered_question(self, evaluate):
		self.client.force_login(self.owner)
		response = self.client.post(self.submit_url(), {'question_number': '2', 'answer': 'Out of order.'})
		self.assertEqual(response.status_code, 302)
		self.assertIn('?question=1', response.url)
		self.assertEqual(Answer.objects.count(), 0)
		evaluate.assert_not_called()

	@patch('interview.views.generate_question_for_assignment', return_value=False)
	@patch('interview.views.evaluate_interview_answer', return_value=None)
	def test_next_question_is_available_after_evaluation(self, evaluate, generate):
		self.client.force_login(self.owner)
		with patch('interview.views.evaluate_interview_answer', return_value=self.valid_evaluation()):
			self.client.post(self.submit_url(), {'question_number': '1', 'answer': 'First answer.'})

		response = self.client.get(
			reverse('interview_detail', kwargs={'interview_id': self.interview.pk}),
			{'question': '2'},
		)
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'Question 2 of 5')
		generate.assert_called_once()

	@patch('interview.views.evaluate_interview_answer')
	def test_final_evaluation_completes_interview_and_saves_total_score(self, evaluate):
		for assignment in self.assignments[:-1]:
			answer = Answer.objects.create(
				interview_question=assignment,
				user=self.owner,
				answer_text='A previous answer.',
			)
			Evaluation.objects.create(answer=answer, **self.valid_evaluation())
		evaluate.return_value = {**self.valid_evaluation(), 'overall_score': 8}
		self.client.force_login(self.owner)

		response = self.client.post(
			self.submit_url(),
			{'question_number': str(len(self.assignments)), 'answer': 'Final answer.'},
		)
		self.assertRedirects(response, reverse('interview_result', kwargs={'interview_id': self.interview.pk}))
		self.interview.refresh_from_db()
		self.assertEqual(self.interview.status, Interview.Status.COMPLETED)
		self.assertIsNotNone(self.interview.completed_at)
		self.assertEqual(self.interview.total_score, 36)

	@patch('interview.views.evaluate_interview_answer')
	def test_repeated_submission_does_not_create_duplicate_answer_or_evaluation(self, evaluate):
		evaluate.return_value = self.valid_evaluation()
		self.client.force_login(self.owner)
		payload = {'question_number': '1', 'answer': 'One saved answer.'}
		self.client.post(self.submit_url(), payload)
		self.client.post(self.submit_url(), payload)
		self.assertEqual(Answer.objects.filter(interview_question=self.assignments[0]).count(), 1)
		self.assertEqual(Evaluation.objects.count(), 1)
		evaluate.assert_called_once()

	@patch(
		'interview.services.generate_interview_question',
		side_effect=[
			{
				'question': 'How do Python lists support dynamic collections?',
				'category': Question.Category.TECHNICAL,
				'domain': Question.Domain.PYTHON,
				'difficulty': Question.Difficulty.MEDIUM,
			},
			{
				'question': 'How would you handle errors from a Python service dependency?',
				'category': Question.Category.TECHNICAL,
				'domain': Question.Domain.PYTHON,
				'difficulty': Question.Difficulty.MEDIUM,
			},
		],
	)
	def test_separate_python_interviews_can_receive_different_questions(self, generate):
		self.client.force_login(self.owner)
		shown_questions = []

		for _ in range(2):
			setup_response = self.client.post(reverse('interview_setup'), self.valid_setup_data())
			detail_response = self.client.get(setup_response.url)
			self.assertEqual(detail_response.status_code, 200)
			assignment = Interview.objects.latest('pk').assigned_questions.get(question_order=1)
			shown_questions.append(assignment.question.question_text)

		self.assertNotEqual(shown_questions[0], shown_questions[1])
		self.assertEqual(generate.call_count, 2)

	@override_settings(LLM_PROVIDER='openai', LLM_API_KEY='')
	def test_missing_key_shows_safe_fallback_message(self):
		interview = Interview.objects.create(
			user=self.owner,
			status=Interview.Status.IN_PROGRESS,
			**self.valid_setup_data(),
		)
		assignment = assign_questions_to_interview(interview)[0]
		self.client.force_login(self.owner)

		response = self.client.get(
			reverse('interview_detail', kwargs={'interview_id': interview.pk}),
		)

		self.assertContains(response, 'AI question generation is temporarily unavailable.')
		self.assertContains(response, assignment.question.question_text)
		self.assertEqual(InterviewQuestion.objects.filter(interview=interview).count(), 5)

	@patch('openai.OpenAI')
	@override_settings(LLM_PROVIDER='openai', LLM_API_KEY='test-key-only', LLM_MODEL='test-model')
	def test_provider_error_falls_back_without_exposing_exception(self, openai_client):
		openai_client.return_value.chat.completions.create.side_effect = RuntimeError('private-provider-detail')
		interview = Interview.objects.create(
			user=self.owner,
			status=Interview.Status.IN_PROGRESS,
			**self.valid_setup_data(),
		)
		assignment = assign_questions_to_interview(interview)[0]
		self.client.force_login(self.owner)

		response = self.client.get(
			reverse('interview_detail', kwargs={'interview_id': interview.pk}),
		)

		self.assertContains(response, 'AI question generation is temporarily unavailable.')
		self.assertNotContains(response, 'private-provider-detail')
		assignment.refresh_from_db()
		self.assertEqual(assignment.question.source, Question.Source.QUESTION_BANK)

	@patch('openai.OpenAI')
	@override_settings(LLM_PROVIDER='openai', LLM_API_KEY='invalid-test-key', LLM_MODEL='test-model')
	def test_invalid_api_key_falls_back_without_crashing_or_leaking(self, openai_client):
		provider_response = httpx.Response(
			401,
			request=httpx.Request('POST', 'https://api.openai.com/v1/chat/completions'),
		)
		openai_client.return_value.chat.completions.create.side_effect = AuthenticationError(
			'Invalid API key',
			response=provider_response,
			body={'error': {'message': 'invalid_api_key'}},
		)
		interview = Interview.objects.create(
			user=self.owner,
			status=Interview.Status.IN_PROGRESS,
			**self.valid_setup_data(),
		)
		assignment = assign_questions_to_interview(interview)[0]
		self.client.force_login(self.owner)

		response = self.client.get(
			reverse('interview_detail', kwargs={'interview_id': interview.pk}),
		)

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'AI question generation is temporarily unavailable.')
		self.assertNotContains(response, 'invalid-test-key')
		self.assertNotContains(response, 'invalid_api_key')
		self.assertNotIn('invalid-test-key', response.wsgi_request.get_full_path())
		assignment.refresh_from_db()
		self.assertEqual(assignment.question.source, Question.Source.QUESTION_BANK)

	@override_settings(LLM_API_KEY='browser-source-test-secret')
	@patch('interview.services.generate_interview_question', return_value=None)
	def test_api_key_never_appears_in_interview_html_or_url(self, generate):
		interview = Interview.objects.create(
			user=self.owner,
			status=Interview.Status.IN_PROGRESS,
			**self.valid_setup_data(),
		)
		assign_questions_to_interview(interview)
		self.client.force_login(self.owner)

		url = reverse('interview_detail', kwargs={'interview_id': interview.pk})
		response = self.client.get(url)

		self.assertEqual(response.status_code, 200)
		self.assertNotIn(b'browser-source-test-secret', response.content)


class Prompt10LifecycleTests(TestCase):
	def setUp(self):
		self.user = User.objects.create_user(username='prompt10-user', password='Safe-password-95!')
		self.profile = UserProfile.objects.create(user=self.user, full_name='Prompt Ten User')
		self.question = Question.objects.create(
			question_text='Explain a stable hash function.',
			category=Question.Category.TECHNICAL,
			domain=Question.Domain.PYTHON,
			difficulty=Question.Difficulty.MEDIUM,
			job_role=Question.JobRole.PYTHON_DEVELOPER,
		)
		self.interview = self.create_interview()
		self.assignment = InterviewQuestion.objects.create(
			interview=self.interview,
			question=self.question,
			question_order=1,
		)

	def create_interview(self, **overrides):
		values = {
			'user': self.user,
			'job_role': Interview.JobRole.PYTHON_DEVELOPER,
			'domain': Interview.Domain.PYTHON,
			'difficulty': Interview.Difficulty.MEDIUM,
			'interview_type': Interview.InterviewType.TECHNICAL,
			'number_of_questions': 5,
			'status': Interview.Status.IN_PROGRESS,
			'attempt_number': 1,
			'attempt_cycle_id': self.profile.attempt_cycle_id,
			'started_at': timezone.now(),
			'ends_at': timezone.now() + timedelta(minutes=30),
		}
		values.update(overrides)
		return Interview.objects.create(**values)

	@staticmethod
	def evaluation_values(score='8.50'):
		return {
			'relevance_score': '8.50',
			'clarity_score': '8.50',
			'completeness_score': '8.50',
			'communication_score': '8.50',
			'overall_score': score,
			'strengths': [],
			'weaknesses': [],
			'suggestions': [],
			'improved_answer': 'A clear response.',
		}

	def test_fourth_interview_is_rejected_server_side(self):
		self.profile.attempt_count = 3
		self.profile.save(update_fields=['attempt_count'])
		self.client.force_login(self.user)
		response = self.client.post(reverse('interview_setup'), {
			'job_role': Interview.JobRole.PYTHON_DEVELOPER,
			'domain': Interview.Domain.PYTHON,
			'difficulty': Interview.Difficulty.MEDIUM,
			'interview_type': Interview.InterviewType.TECHNICAL,
			'number_of_questions': '5',
			'coding_enabled': 'on',
		})
		self.assertRedirects(response, reverse('dashboard'))
		self.assertEqual(Interview.objects.count(), 1)
		self.assertEqual(self.profile.attempt_count, 3)

	@patch('interview.views.evaluate_interview_answer', return_value={
		'relevance_score': 8, 'clarity_score': 8, 'completeness_score': 8,
		'communication_score': 8, 'overall_score': 8,
		'strengths': [], 'weaknesses': [], 'suggestions': [], 'improved_answer': 'Evaluated.',
	})
	def test_expired_interview_is_finalized_and_late_answer_is_rejected(self, evaluate):
		self.interview.ends_at = timezone.now() - timedelta(seconds=1)
		self.interview.save(update_fields=['ends_at'])
		self.client.force_login(self.user)
		response = self.client.post(
			reverse('submit_answer_placeholder', kwargs={'interview_id': self.interview.pk}),
			{'question_number': '1', 'answer': 'Too late.'},
		)
		self.assertRedirects(response, reverse('interview_result', kwargs={'interview_id': self.interview.pk}))
		self.interview.refresh_from_db()
		self.assertEqual(self.interview.status, Interview.Status.COMPLETED)
		self.assertTrue(self.interview.auto_submitted)
		self.assertFalse(Answer.objects.filter(interview_question=self.assignment).exists())
		evaluate.assert_not_called()

	@patch('interview.views.evaluate_interview_answer', return_value={
		'relevance_score': 8, 'clarity_score': 8, 'completeness_score': 8,
		'communication_score': 8, 'overall_score': 8,
		'strengths': [], 'weaknesses': [], 'suggestions': [], 'improved_answer': 'Evaluated.',
	})
	def test_expiry_evaluates_previously_saved_answer(self, evaluate):
		Answer.objects.create(
			interview_question=self.assignment,
			user=self.user,
			answer_text='Already saved.',
		)
		self.interview.ends_at = timezone.now() - timedelta(seconds=1)
		self.interview.save(update_fields=['ends_at'])
		self.client.force_login(self.user)
		response = self.client.get(reverse('interview_detail', kwargs={'interview_id': self.interview.pk}))
		self.assertRedirects(response, reverse('interview_result', kwargs={'interview_id': self.interview.pk}))
		self.assertTrue(Evaluation.objects.filter(answer__interview_question=self.assignment).exists())
		self.interview.refresh_from_db()
		self.assertTrue(self.interview.auto_submitted)
		evaluate.assert_called_once()

	@patch('interview.views.evaluate_interview_answer', return_value={
		'relevance_score': 8, 'clarity_score': 8, 'completeness_score': 8,
		'communication_score': 8, 'overall_score': 8.5,
		'strengths': [], 'weaknesses': [], 'suggestions': [], 'improved_answer': 'Evaluated.',
	})
	def test_third_completed_attempt_locks_account_and_logs_out(self, evaluate):
		self.profile.attempt_count = 3
		self.profile.save(update_fields=['attempt_count'])
		self.interview.attempt_number = 3
		self.interview.save(update_fields=['attempt_number'])
		self.client.force_login(self.user)
		response = self.client.post(
			reverse('submit_answer_placeholder', kwargs={'interview_id': self.interview.pk}),
			{'question_number': '1', 'answer': 'Final attempt answer.'},
		)
		self.assertRedirects(response, reverse('login'))
		self.assertNotIn('_auth_user_id', self.client.session)
		self.profile.refresh_from_db()
		self.interview.refresh_from_db()
		self.assertEqual(self.interview.result_status, Interview.ResultStatus.PASSED)
		self.assertIsNotNone(self.profile.locked_at)
		self.assertEqual(self.profile.unlock_at - self.profile.locked_at, timedelta(hours=24))
		evaluate.assert_called_once()

	def test_exactly_85_percent_passes(self):
		answer = Answer.objects.create(interview_question=self.assignment, user=self.user, answer_text='Answer.')
		Evaluation.objects.create(answer=answer, **self.evaluation_values('8.50'))
		from interview.views import _complete_interview_if_ready

		_complete_interview_if_ready(self.interview)
		self.interview.refresh_from_db()
		self.assertEqual(self.interview.overall_score, Decimal('85.00'))
		self.assertEqual(self.interview.result_status, Interview.ResultStatus.PASSED)

	def test_84_99_percent_fails_without_rounding_up(self):
		answer = Answer.objects.create(interview_question=self.assignment, user=self.user, answer_text='Answer.')
		Evaluation.objects.create(answer=answer, **self.evaluation_values('8.50'))
		coding_question = CodingQuestion.objects.create(
			title='Add values', problem_statement='Add two numbers.', explanation='Use addition.',
			input_format='Two values.', output_format='Their sum.', sample_input='1 2', sample_output='3',
			difficulty=CodingQuestion.Difficulty.EASY, allowed_languages=['Python'],
			test_cases=[{'input': str(index), 'output': str(index), 'visible': True} for index in range(4)],
		)
		self.interview.coding_enabled = True
		self.interview.save(update_fields=['coding_enabled'])
		for score in ('84.97', '84.98'):
			CodingSubmission.objects.create(
				interview=self.interview, coding_question=coding_question, user=self.user,
				programming_language='Python', source_code='source', tests_total=4,
				tests_passed=3, tests_failed=1, coding_score=score,
				execution_status=CodingSubmission.ExecutionStatus.COMPLETED,
			)
		from interview.views import _complete_interview_if_ready

		_complete_interview_if_ready(self.interview)
		self.interview.refresh_from_db()
		self.assertEqual(self.interview.overall_score, Decimal('84.99'))
		self.assertEqual(self.interview.result_status, Interview.ResultStatus.FAILED)

	def test_candidate_cannot_access_admin_coding_question_pages(self):
		self.client.force_login(self.user)
		self.assertEqual(self.client.get(reverse('adminpanel:coding_questions')).status_code, 403)
		self.assertEqual(self.client.get(reverse('adminpanel:coding_question_add')).status_code, 403)

	def test_staff_can_open_coding_question_management(self):
		staff = User.objects.create_user(username='prompt10-staff', password='Safe-password-95!', is_staff=True)
		self.client.force_login(staff)
		self.assertEqual(self.client.get(reverse('adminpanel:coding_questions')).status_code, 200)
		self.assertEqual(self.client.get(reverse('adminpanel:coding_question_add')).status_code, 200)

	def test_only_staff_can_configure_coding_and_candidate_post_is_ignored(self):
		staff = User.objects.create_user(username='prompt10-config-admin', password='Safe-password-95!', is_staff=True)
		self.client.force_login(staff)
		response = self.client.post(reverse('adminpanel:coding_questions'), {
			'coding_enabled': 'on', 'duration_minutes': '45',
		})
		self.assertRedirects(response, reverse('adminpanel:coding_questions'))
		config = CodingAssessmentConfig.objects.get(pk=1)
		self.assertTrue(config.coding_enabled)
		self.assertEqual(config.duration_minutes, 45)

		self.client.force_login(self.user)
		self.client.post(reverse('interview_setup'), {
			'job_role': Interview.JobRole.PYTHON_DEVELOPER,
			'domain': Interview.Domain.PYTHON,
			'difficulty': Interview.Difficulty.MEDIUM,
			'interview_type': Interview.InterviewType.TECHNICAL,
			'number_of_questions': '5',
			'coding_enabled': 'on',
		})
		started = Interview.objects.exclude(pk=self.interview.pk).get()
		self.assertFalse(started.coding_enabled)
		self.assertEqual(started.ends_at - started.started_at, timedelta(minutes=45))

	@patch('interview.views.CODE_EXECUTION_AVAILABLE', False)
	def test_admin_mode_and_duration_are_authoritative_and_snapshotted(self):
		coding_question = self.create_coding_question()
		CodingAssessmentConfig.objects.update_or_create(
			pk=1,
			defaults={
				'coding_enabled': True,
				'assessment_mode': CodingAssessmentConfig.AssessmentMode.BOTH,
				'duration_minutes': 45,
			},
		)
		self.client.force_login(self.user)

		response = self.client.post(reverse('interview_setup'), {
			'job_role': Interview.JobRole.PYTHON_DEVELOPER,
			'domain': Interview.Domain.PYTHON,
			'difficulty': Interview.Difficulty.MEDIUM,
			'interview_type': Interview.InterviewType.TECHNICAL,
			'number_of_questions': '5',
			'assessment_mode': Interview.AssessmentMode.ASSESSMENT_ONLY,
			'time_limit_minutes': '1',
		})

		started = Interview.objects.exclude(pk=self.interview.pk).get()
		self.assertEqual(response.status_code, 302)
		self.assertEqual(started.assessment_mode, Interview.AssessmentMode.BOTH)
		self.assertTrue(started.coding_enabled)
		self.assertEqual(started.coding_question, coding_question)
		self.assertEqual(started.time_limit_minutes, 45)
		self.assertEqual(started.ends_at - started.started_at, timedelta(minutes=45))

		config = CodingAssessmentConfig.objects.get(pk=1)
		config.duration_minutes = 60
		config.save(update_fields=('duration_minutes', 'updated_at'))
		started.refresh_from_db()
		self.assertEqual(started.time_limit_minutes, 45)
		self.assertEqual(started.ends_at - started.started_at, timedelta(minutes=45))

	def create_coding_question(self, test_cases=None):
		return CodingQuestion.objects.create(
			title='Largest number',
			job_role=Interview.JobRole.PYTHON_DEVELOPER,
			domain=Interview.Domain.PYTHON,
			problem_statement='Print the largest input number.',
			explanation='Compare each number.',
			input_format='N followed by N integers.',
			output_format='The largest integer.',
			constraints='1 <= N <= 1000',
			sample_input='3\\n1 5 2',
			sample_output='5',
			difficulty=CodingQuestion.Difficulty.MEDIUM,
			allowed_languages=['Python'],
			test_cases=test_cases or [
				{'input': '3\\n1 5 2', 'output': '5', 'visible': True},
				{'input': '4\\n10 20 5 8', 'output': '20', 'visible': True},
				{'input': '3\\n-5 -2 -10', 'output': '-2', 'visible': True},
				{'input': '1\\nsecret-input', 'output': 'secret-output', 'visible': False},
			],
		)

	def test_assessment_only_renders_coding_page_without_execution_service(self):
		coding_question = self.create_coding_question()
		self.interview.coding_enabled = True
		self.interview.assessment_mode = Interview.AssessmentMode.ASSESSMENT_ONLY
		self.interview.coding_question = coding_question
		self.interview.save(update_fields=('coding_enabled', 'assessment_mode', 'coding_question'))
		self.client.force_login(self.user)

		response = self.client.get(reverse('interview_detail', kwargs={'interview_id': self.interview.pk}))

		self.assertEqual(response.status_code, 200)
		self.assertTemplateUsed(response, 'interview/coding_assessment.html')
		self.assertContains(response, 'PART 2')
		self.assertContains(response, 'Largest number')
		self.assertContains(response, 'Compile / Run')
		self.assertContains(response, 'Submit Code')
		self.assertContains(response, 'Code execution service unavailable')
		self.assertNotContains(response, 'secret-input')
		self.assertNotContains(response, 'secret-output')

	def test_both_mode_routes_to_coding_after_asked_evaluation(self):
		coding_question = self.create_coding_question()
		self.interview.coding_enabled = True
		self.interview.assessment_mode = Interview.AssessmentMode.BOTH
		self.interview.coding_question = coding_question
		self.interview.save(update_fields=('coding_enabled', 'assessment_mode', 'coding_question'))
		answer = Answer.objects.create(
			interview_question=self.assignment,
			user=self.user,
			answer_text='Compare each value to the current maximum.',
		)
		Evaluation.objects.create(answer=answer, **self.evaluation_values())
		self.client.force_login(self.user)

		response = self.client.get(reverse('interview_detail', kwargs={'interview_id': self.interview.pk}))

		self.assertEqual(response.status_code, 200)
		self.assertTemplateUsed(response, 'interview/coding_assessment.html')

	def test_asked_only_keeps_existing_interview_page(self):
		self.client.force_login(self.user)
		response = self.client.get(reverse('interview_detail', kwargs={'interview_id': self.interview.pk}))

		self.assertEqual(response.status_code, 200)
		self.assertTemplateUsed(response, 'interview/interview.html')
		self.assertNotContains(response, 'Coding Assessment')

	def test_coding_endpoints_enforce_owner_and_execution_unavailable(self):
		coding_question = self.create_coding_question()
		self.interview.coding_enabled = True
		self.interview.assessment_mode = Interview.AssessmentMode.ASSESSMENT_ONLY
		self.interview.coding_question = coding_question
		self.interview.save(update_fields=('coding_enabled', 'assessment_mode', 'coding_question'))
		url = reverse('coding_run', kwargs={'interview_id': self.interview.pk})
		payload = json.dumps({'source_code': 'print(1)', 'programming_language': 'Python'})
		self.client.force_login(self.user)

		response = self.client.post(url, payload, content_type='application/json')
		self.assertEqual(response.status_code, 503)
		self.assertIn('Execution Service Unavailable', response.json()['error'])
		self.assertFalse(CodingSubmission.objects.filter(interview=self.interview).exists())

		self.client.force_login(User.objects.create_user(username='prompt10-other', password='Safe-password-95!'))
		self.assertEqual(self.client.post(url, payload, content_type='application/json').status_code, 404)

	@patch('interview.views.CODE_EXECUTION_AVAILABLE', True)
	@patch('interview.views.SUPPORTED_CODE_LANGUAGES', ('Python',))
	@patch('interview.views.execute_coding_test_cases')
	def test_compile_run_does_not_submit_and_final_submit_uses_actual_test_results(self, execute):
		coding_question = self.create_coding_question()
		self.interview.coding_enabled = True
		self.interview.assessment_mode = Interview.AssessmentMode.ASSESSMENT_ONLY
		self.interview.coding_question = coding_question
		self.interview.save(update_fields=('coding_enabled', 'assessment_mode', 'coding_question'))
		execute.return_value = {
			'available': True,
			'results': [
				{'case': index, 'passed': index <= 3, 'visible': index < 4}
				for index in range(1, 5)
			],
			'tests_total': 4,
			'tests_passed': 3,
		}
		payload = json.dumps({'source_code': 'candidate source', 'programming_language': 'Python'})
		self.client.force_login(self.user)

		run_response = self.client.post(
			reverse('coding_run', kwargs={'interview_id': self.interview.pk}),
			payload,
			content_type='application/json',
		)
		self.assertEqual(run_response.status_code, 200)
		self.assertFalse(run_response.json()['completed'])
		self.assertFalse(CodingSubmission.objects.filter(interview=self.interview).exists())

		submit_response = self.client.post(
			reverse('coding_submit', kwargs={'interview_id': self.interview.pk}),
			payload,
			content_type='application/json',
		)
		self.assertEqual(submit_response.status_code, 200)
		submission = CodingSubmission.objects.get(interview=self.interview)
		self.assertEqual(submission.tests_total, 4)
		self.assertEqual(submission.tests_passed, 3)
		self.assertEqual(submission.coding_score, Decimal('75.00'))
		self.interview.refresh_from_db()
		self.assertEqual(self.interview.status, Interview.Status.COMPLETED)
		self.assertEqual(self.interview.overall_score, Decimal('75.00'))
		self.assertEqual(self.interview.result_status, Interview.ResultStatus.FAILED)

	def test_expired_interview_blocks_code_execution(self):
		coding_question = self.create_coding_question()
		self.interview.coding_enabled = True
		self.interview.assessment_mode = Interview.AssessmentMode.ASSESSMENT_ONLY
		self.interview.coding_question = coding_question
		self.interview.ends_at = timezone.now() - timedelta(seconds=1)
		self.interview.save(update_fields=('coding_enabled', 'assessment_mode', 'coding_question', 'ends_at'))
		self.client.force_login(self.user)

		response = self.client.post(
			reverse('coding_run', kwargs={'interview_id': self.interview.pk}),
			json.dumps({'source_code': 'print(1)', 'programming_language': 'Python'}),
			content_type='application/json',
		)

		self.assertEqual(response.status_code, 410)
		self.assertFalse(CodingSubmission.objects.filter(interview=self.interview).exists())

	@patch('interview.services.CODE_EXECUTION_AVAILABLE', True)
	@patch('interview.services.get_execution_capabilities', return_value={'available': True, 'languages': ['Python']})
	@patch('interview.services.execute_candidate_code')
	def test_test_case_runner_redacts_hidden_case_data(self, execute, get_capabilities):
		from interview.services import execute_coding_test_cases

		execute.side_effect = [
			{'available': True, 'return_code': 0, 'stdout': '5'},
			{'available': True, 'return_code': 0, 'stdout': '20'},
			{'available': True, 'return_code': 0, 'stdout': '-2'},
			{'available': True, 'return_code': 0, 'stdout': 'secret-output'},
		]
		question = self.create_coding_question()

		result = execute_coding_test_cases(
			source_code='candidate code',
			programming_language='Python',
			test_cases=question.test_cases,
		)

		self.assertTrue(result['available'])
		self.assertEqual(result['tests_passed'], 4)
		self.assertNotIn('input', result['results'][3])
		self.assertNotIn('expected_output', result['results'][3])
		self.assertTrue(all(
			call.kwargs['timeout_seconds'] == 5 for call in execute.call_args_list
		))

	def test_python_execution_integration_when_isolated_runner_available(self):
		from interview.services import execute_candidate_code, get_execution_capabilities

		capabilities = get_execution_capabilities()
		self.assertTrue(capabilities['available'], 'The isolated execution runner must be configured and available.')
		self.assertIn('Python', capabilities['languages'])

		result = execute_candidate_code(
			source_code='a = int(input())\nb = int(input())\nprint(a + b)',
			programming_language='Python',
			stdin='5\n10\n',
		)

		self.assertTrue(result['available'])
		self.assertEqual(result['stdout'].strip(), '15')
		self.assertEqual(result['return_code'], 0)
		self.assertFalse(result['timed_out'])

	def test_four_database_cases_execute_with_real_runner(self):
		from interview.services import execute_coding_test_cases, get_execution_capabilities

		capabilities = get_execution_capabilities()
		self.assertTrue(capabilities['available'], 'The isolated execution runner must be configured and available.')
		self.assertIn('Python', capabilities['languages'])
		question = self.create_coding_question(test_cases=[
			{'input': '5\n1 2 3 4 5', 'output': '5', 'visible': True},
			{'input': '4\n10 20 5 8', 'output': '20', 'visible': True},
			{'input': '3\n-5 -2 -10', 'output': '-2', 'visible': True},
			{'input': '6\n100 20 300 40 50 60', 'output': '300', 'visible': False},
		])

		result = execute_coding_test_cases(
			source_code='count = int(input())\nvalues = list(map(int, input().split()))\nprint(max(values))',
			programming_language='Python',
			test_cases=question.test_cases,
		)

		self.assertTrue(result['available'])
		self.assertEqual(result['tests_total'], 4)
		self.assertEqual(result['tests_passed'], 4)
		self.assertEqual([item['passed'] for item in result['results']], [True] * 4)
		self.assertNotIn('input', result['results'][3])
		self.assertNotIn('expected_output', result['results'][3])

	def test_real_runner_submit_saves_coding_submission(self):
		from interview.services import get_execution_capabilities

		capabilities = get_execution_capabilities()
		self.assertTrue(capabilities['available'], 'The isolated execution runner must be configured and available.')
		self.assertIn('Python', capabilities['languages'])
		question = self.create_coding_question(test_cases=[
			{'input': '5\n1 2 3 4 5', 'output': '5', 'visible': True},
			{'input': '4\n10 20 5 8', 'output': '20', 'visible': True},
			{'input': '3\n-5 -2 -10', 'output': '-2', 'visible': True},
			{'input': '6\n100 20 300 40 50 60', 'output': '300', 'visible': False},
		])
		self.interview.coding_enabled = True
		self.interview.assessment_mode = Interview.AssessmentMode.ASSESSMENT_ONLY
		self.interview.coding_question = question
		self.interview.save(update_fields=('coding_enabled', 'assessment_mode', 'coding_question'))
		self.client.force_login(self.user)

		response = self.client.post(
			reverse('coding_submit', kwargs={'interview_id': self.interview.pk}),
			json.dumps({
				'source_code': 'count = int(input())\nvalues = list(map(int, input().split()))\nprint(max(values))',
				'programming_language': 'Python',
			}),
			content_type='application/json',
		)

		self.assertEqual(response.status_code, 200)
		submission = CodingSubmission.objects.get(interview=self.interview, user=self.user)
		self.assertEqual(submission.tests_total, 4)
		self.assertEqual(submission.tests_passed, 4)
		self.assertEqual(submission.coding_score, Decimal('100.00'))
		self.assertEqual(submission.execution_status, CodingSubmission.ExecutionStatus.COMPLETED)

	def test_coding_question_requires_at_least_four_test_cases(self):
		question = CodingQuestion(
			title='Insufficient cases', problem_statement='Statement.', explanation='Theory.',
			input_format='Input.', output_format='Output.', sample_input='1', sample_output='1',
			difficulty=CodingQuestion.Difficulty.EASY, allowed_languages=['Python'],
			test_cases=[
				{'input': '1', 'output': '1', 'visible': True},
				{'input': '2', 'output': '2', 'visible': True},
				{'input': '3', 'output': '3', 'visible': False},
			],
		)
		with self.assertRaises(ValidationError):
			question.full_clean()

	def test_code_execution_fails_closed_when_sandbox_is_unavailable(self):
		from interview.services import execute_candidate_code

		result = execute_candidate_code(source_code='raise SystemExit()', programming_language='Python', stdin='')
		self.assertFalse(result['available'])
		self.assertEqual(result['message'], 'Code execution environment is not available.')



@override_settings(LLM_PROVIDER='openai', LLM_API_KEY='')
class AnswerEvaluationContinuationTests(TestCase):
	@classmethod
	def setUpTestData(cls):
		call_command('seed_questions', stdout=StringIO())

	def setUp(self):
		self.owner = User.objects.create_user(username='answer-cont-owner', password='Safe-password-95!')
		self.other_user = User.objects.create_user(username='answer-cont-other', password='Safe-password-95!')
		self.interview = Interview.objects.create(
			user=self.owner,
			job_role=Interview.JobRole.PYTHON_DEVELOPER,
			domain=Interview.Domain.PYTHON,
			difficulty=Interview.Difficulty.MEDIUM,
			interview_type=Interview.InterviewType.TECHNICAL,
			number_of_questions=5,
			status=Interview.Status.IN_PROGRESS,
		)
		self.assignments = assign_questions_to_interview(self.interview)

	def valid_setup_data(self):
		return {
			'job_role': Interview.JobRole.PYTHON_DEVELOPER,
			'domain': Interview.Domain.PYTHON,
			'difficulty': Interview.Difficulty.MEDIUM,
			'interview_type': Interview.InterviewType.TECHNICAL,
			'number_of_questions': '5',
		}

	@patch(
		'interview.services.generate_interview_question',
		return_value={
			'question': 'How would you design a reliable Python task queue?',
			'category': Question.Category.TECHNICAL,
			'domain': Question.Domain.PYTHON,
			'difficulty': Question.Difficulty.MEDIUM,
		},
	)
	def test_valid_ai_question_is_saved_once_and_reused_on_refresh(self, generate):
		interview = Interview.objects.create(
			user=self.owner,
			status=Interview.Status.IN_PROGRESS,
			**self.valid_setup_data(),
		)
		assignment = assign_questions_to_interview(interview)[0]
		self.client.force_login(self.owner)

		url = reverse('interview_detail', kwargs={'interview_id': interview.pk})
		question_count_before_view = Question.objects.count()
		first_response = self.client.get(url)
		assignment_count_after_first_view = interview.assigned_questions.count()
		second_response = self.client.get(url)
		assignment.refresh_from_db()

		self.assertContains(first_response, 'How would you design a reliable Python task queue?')
		self.assertContains(second_response, 'How would you design a reliable Python task queue?')
		self.assertEqual(assignment.question.source, Question.Source.AI_GENERATED)
		self.assertEqual(assignment.question.job_role, interview.job_role)
		self.assertEqual(generate.call_count, 1)
		self.assertEqual(assignment_count_after_first_view, 5)
		self.assertEqual(interview.assigned_questions.count(), assignment_count_after_first_view)
		self.assertEqual(Question.objects.count(), question_count_before_view + 1)

	@patch('openai.OpenAI')
	@override_settings(LLM_PROVIDER='openai', LLM_API_KEY='test-key-only', LLM_MODEL='test-model')
	def test_ai_service_validates_structured_response(self, openai_client):
		openai_client.return_value.chat.completions.create.return_value = SimpleNamespace(
			choices=[SimpleNamespace(message=SimpleNamespace(content=(
				'{"question":"How do Python generators manage iteration?",'
				'"category":"Technical","domain":"Python","difficulty":"Medium"}'
			)))]
		)

		result = generate_interview_question(
			job_role='Python Developer',
			domain='Python',
			difficulty='Medium',
			interview_type='Technical',
		)

		self.assertEqual(result['category'], Question.Category.TECHNICAL)
		self.assertEqual(result['domain'], Question.Domain.PYTHON)
		self.assertEqual(result['difficulty'], Question.Difficulty.MEDIUM)
		self.assertEqual(openai_client.return_value.chat.completions.create.call_count, 1)

	@patch('openai.OpenAI')
	@override_settings(LLM_PROVIDER='openai', LLM_API_KEY='test-key-only', LLM_MODEL='test-model')
	def test_ai_service_rejects_invalid_or_duplicate_output_after_three_attempts(self, openai_client):
		openai_client.return_value.chat.completions.create.return_value = SimpleNamespace(
			choices=[SimpleNamespace(message=SimpleNamespace(content=(
				'{"question":"What is the difference between a list and a tuple in Python?",'
				'"category":"Technical","domain":"Python","difficulty":"Medium"}'
			)))]
		)

		result = generate_interview_question(
			job_role='Python Developer',
			domain='Python',
			difficulty='Medium',
			interview_type='Technical',
		)

		self.assertIsNone(result)
		self.assertEqual(openai_client.return_value.chat.completions.create.call_count, 3)

	@patch('openai.OpenAI')
	@override_settings(LLM_PROVIDER='openai', LLM_API_KEY='test-key-only', LLM_MODEL='test-model')
	def test_mixed_ai_question_must_match_assigned_category(self, openai_client):
		openai_client.return_value.chat.completions.create.return_value = SimpleNamespace(
			choices=[SimpleNamespace(message=SimpleNamespace(content=(
				'{"question":"Tell me about yourself.","category":"HR",'
				'"domain":"Python","difficulty":"Medium"}'
			)))]
		)

		result = generate_interview_question(
			job_role='Python Developer',
			domain='Python',
			difficulty='Medium',
			interview_type='Mixed',
			expected_category=Question.Category.TECHNICAL,
		)

		self.assertIsNone(result)
		self.assertEqual(openai_client.return_value.chat.completions.create.call_count, 3)

	@override_settings(LLM_PROVIDER='openai', LLM_API_KEY='')
	def test_missing_api_key_uses_fallback_without_calling_provider(self):
		interview = Interview.objects.create(
			user=self.owner,
			status=Interview.Status.IN_PROGRESS,
			**self.valid_setup_data(),
		)
		assignment = assign_questions_to_interview(interview)[0]

		with patch('openai.OpenAI') as openai_client:
			self.assertIsNone(generate_interview_question(
				job_role=interview.job_role,
				domain=interview.domain,
				difficulty=interview.difficulty,
				interview_type=interview.interview_type,
			))
			openai_client.assert_not_called()
		self.assertEqual(assignment.question.source, Question.Source.QUESTION_BANK)
