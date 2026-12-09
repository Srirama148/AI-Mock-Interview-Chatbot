from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from interview.models import Answer, Evaluation, Interview, InterviewQuestion, Question

User = get_user_model()


class AdminPanelTests(TestCase):
	def setUp(self):
		self.staff = User.objects.create_user(
			username='panel-staff',
			password='Safe-password-95!',
			is_staff=True,
	)
		self.candidate = User.objects.create_user(username='panel-candidate', password='Safe-password-95!')
		self.urls = (
			reverse('adminpanel:dashboard'),
			reverse('adminpanel:users'),
			reverse('adminpanel:interviews'),
			reverse('adminpanel:questions'),
			reverse('adminpanel:evaluations'),
			reverse('adminpanel:analytics'),
		)

	def create_interview_data(self):
		interview = Interview.objects.create(
			user=self.candidate,
			job_role=Interview.JobRole.PYTHON_DEVELOPER,
			domain=Interview.Domain.PYTHON,
			difficulty=Interview.Difficulty.MEDIUM,
			interview_type=Interview.InterviewType.TECHNICAL,
			number_of_questions=5,
			status=Interview.Status.COMPLETED,
		)
		question = Question.objects.create(
			question_text='How should a Python API handle invalid input?',
			category=Question.Category.TECHNICAL,
			domain=Question.Domain.PYTHON,
			difficulty=Question.Difficulty.MEDIUM,
			job_role=Question.JobRole.PYTHON_DEVELOPER,
		)
		assignment = InterviewQuestion.objects.create(
			interview=interview,
			question=question,
			question_order=1,
		)
		answer = Answer.objects.create(
			interview_question=assignment,
			user=self.candidate,
			answer_text='Validate the input and return a useful error.',
		)
		evaluation = Evaluation.objects.create(
			answer=answer,
			relevance_score=8,
			clarity_score=6,
			completeness_score=7,
			communication_score=9,
			overall_score=8,
			strengths=['Direct and clear.'],
			weaknesses=['Add an example.'],
			suggestions=['Mention edge cases.'],
			improved_answer='Validate input and report actionable errors.',
		)
		return interview, question, answer, evaluation

	def test_admin_pages_redirect_anonymous_users_to_login(self):
		for url in self.urls:
			with self.subTest(url=url):
				response = self.client.get(url)
				self.assertEqual(response.status_code, 302)
				self.assertIn('/login/', response.url)

	def test_admin_pages_deny_normal_users(self):
		self.client.force_login(self.candidate)
		for url in self.urls:
			with self.subTest(url=url):
				self.assertEqual(self.client.get(url).status_code, 403)

	def test_staff_can_access_all_admin_lists_and_empty_dashboards(self):
		self.client.force_login(self.staff)
		for url in self.urls:
			with self.subTest(url=url):
				response = self.client.get(url)
				self.assertEqual(response.status_code, 200)
		dashboard_response = self.client.get(reverse('adminpanel:dashboard'))
		self.assertEqual(dashboard_response.context['total_interviews'], 0)
		self.assertIsNone(dashboard_response.context['average_score'])
		analytics_response = self.client.get(reverse('adminpanel:analytics'))
		self.assertEqual(analytics_response.context['status_data'], [
			{'label': label, 'value': 0} for _, label in Interview.Status.choices
		])
		self.assertEqual(analytics_response.context['category_score_data'][0]['value'], None)

	def test_dashboard_statistics_are_database_backed_and_correct(self):
		interview, question, answer, evaluation = self.create_interview_data()
		Interview.objects.create(
			user=self.candidate,
			job_role=Interview.JobRole.JAVA_DEVELOPER,
			domain=Interview.Domain.JAVA,
			difficulty=Interview.Difficulty.HARD,
			interview_type=Interview.InterviewType.HR,
			number_of_questions=10,
			status=Interview.Status.IN_PROGRESS,
		)
		inactive = Question.objects.create(
			question_text='How can you test inactive question behavior safely?',
			category=Question.Category.BEHAVIORAL,
			domain=Question.Domain.GENERAL,
			difficulty=Question.Difficulty.EASY,
			is_active=False,
		)
		self.client.force_login(self.staff)

		response = self.client.get(reverse('adminpanel:dashboard'))

		self.assertEqual(response.context['total_users'], 2)
		self.assertEqual(response.context['total_interviews'], 2)
		self.assertEqual(response.context['completed_interviews'], 1)
		self.assertEqual(response.context['in_progress_interviews'], 1)
		self.assertEqual(response.context['total_questions'], 2)
		self.assertEqual(response.context['active_questions'], 1)
		self.assertEqual(response.context['total_answers'], 1)
		self.assertEqual(response.context['total_evaluations'], 1)
		self.assertEqual(response.context['average_score'], Decimal('8'))
		self.assertEqual(inactive.is_active, False)

	def test_question_create_edit_and_toggle_use_existing_question_model(self):
		self.client.force_login(self.staff)
		create_data = {
			'question_text': 'How do you safely validate a Django form?',
			'category': Question.Category.TECHNICAL,
			'domain': Question.Domain.PYTHON,
			'difficulty': Question.Difficulty.MEDIUM,
			'job_role': Question.JobRole.PYTHON_DEVELOPER,
			'is_active': 'on',
		}
		response = self.client.post(reverse('adminpanel:question_add'), create_data)
		self.assertRedirects(response, reverse('adminpanel:questions'))
		question = Question.objects.get(question_text=create_data['question_text'])
		self.assertTrue(question.is_active)

		edit_data = {**create_data, 'question_text': 'How do you validate a Django form securely?'}
		response = self.client.post(
				reverse('adminpanel:question_edit', kwargs={'question_id': question.pk}),
			edit_data,
		)
		self.assertRedirects(response, reverse('adminpanel:questions'))
		question.refresh_from_db()
		self.assertEqual(question.question_text, edit_data['question_text'])

		toggle_url = reverse('adminpanel:toggle_question_active', kwargs={'question_id': question.pk})
		self.assertEqual(self.client.get(toggle_url).status_code, 405)
		self.client.post(toggle_url)
		question.refresh_from_db()
		self.assertFalse(question.is_active)
		self.client.post(toggle_url)
		question.refresh_from_db()
		self.assertTrue(question.is_active)

	def test_question_filters_and_question_charts_have_database_values(self):
		_, question, _, _ = self.create_interview_data()
		self.client.force_login(self.staff)

		response = self.client.get(reverse('adminpanel:questions'), {'category': Question.Category.TECHNICAL})

		self.assertEqual(response.status_code, 200)
		self.assertEqual(list(response.context['page_obj']), [question])
		self.assertEqual(response.context['question_category_data'], [{'label': 'Technical', 'value': 1}])
		self.assertEqual(response.context['question_difficulty_data'], [{'label': 'Medium', 'value': 1}])
		self.assertEqual(response.context['question_domain_data'], [{'label': 'Python', 'value': 1}])
		self.assertContains(response, 'question-category-chart-data')

	def test_management_details_are_staff_only(self):
		interview, question, answer, evaluation = self.create_interview_data()
		self.client.force_login(self.candidate)
		urls = (
			reverse('adminpanel:user_detail', kwargs={'user_id': self.candidate.pk}),
			reverse('adminpanel:interview_detail', kwargs={'interview_id': interview.pk}),
			reverse('adminpanel:question_edit', kwargs={'question_id': question.pk}),
			reverse('adminpanel:evaluation_detail', kwargs={'evaluation_id': evaluation.pk}),
		)
		for url in urls:
			with self.subTest(url=url):
				self.assertEqual(self.client.get(url).status_code, 403)
		self.assertEqual(
			self.client.post(reverse('adminpanel:toggle_user_active', kwargs={'user_id': self.candidate.pk})).status_code,
			403,
		)
		self.assertEqual(
			self.client.post(reverse('adminpanel:toggle_question_active', kwargs={'question_id': question.pk})).status_code,
			403,
		)
		self.candidate.refresh_from_db()
		question.refresh_from_db()
		self.assertTrue(self.candidate.is_active)
		self.assertTrue(question.is_active)
		self.client.force_login(self.staff)
		for url in urls:
			with self.subTest(staff_url=url):
				self.assertEqual(self.client.get(url).status_code, 200)

	def test_analytics_uses_saved_evaluation_averages_and_chart_values(self):
		interview, question, answer, evaluation = self.create_interview_data()
		second_answer = Answer.objects.create(
			interview_question=interview.assigned_questions.create(
				question=Question.objects.create(
					question_text='How do you test a Python service boundary?',
					category=Question.Category.TECHNICAL,
					domain=Question.Domain.PYTHON,
					difficulty=Question.Difficulty.MEDIUM,
				),
				question_order=2,
			),
			user=self.candidate,
			answer_text='Use focused tests around the contract.',
		)
		Evaluation.objects.create(
			answer=second_answer,
			relevance_score=6,
			clarity_score=8,
			completeness_score=9,
			communication_score=7,
			overall_score=6,
			improved_answer='Test the service contract and its edge cases.',
		)
		self.client.force_login(self.staff)

		response = self.client.get(reverse('adminpanel:analytics'))

		self.assertEqual(response.context['interview_counts']['total'], 1)
		self.assertEqual(response.context['score_averages']['overall'], Decimal('7'))
		self.assertEqual(response.context['score_averages']['relevance'], Decimal('7'))
		self.assertEqual(response.context['score_averages']['clarity'], Decimal('7'))
		self.assertEqual(response.context['score_averages']['completeness'], Decimal('8'))
		self.assertEqual(response.context['score_averages']['communication'], Decimal('8'))
		self.assertEqual(response.context['category_score_data'], [
			{'label': 'Relevance', 'value': 7.0},
			{'label': 'Clarity', 'value': 7.0},
			{'label': 'Completeness', 'value': 8.0},
			{'label': 'Communication', 'value': 8.0},
		])
		self.assertContains(response, 'analytics-status-data')
		self.assertContains(response, 'analytics-activity-data')

	def test_user_activation_refuses_staff_accounts_and_redirects(self):
		self.client.force_login(self.staff)
		self.assertRedirects(
			self.client.post(reverse('adminpanel:toggle_user_active', kwargs={'user_id': self.staff.pk})),
			reverse('adminpanel:user_detail', kwargs={'user_id': self.staff.pk}),
		)
		self.staff.refresh_from_db()
		self.assertTrue(self.staff.is_active)
		self.client.post(reverse('adminpanel:toggle_user_active', kwargs={'user_id': self.candidate.pk}))
		self.candidate.refresh_from_db()
		self.assertFalse(self.candidate.is_active)

	def test_state_changing_actions_require_post_and_csrf(self):
		_, question, _, _ = self.create_interview_data()
		client = Client(enforce_csrf_checks=True)
		client.force_login(self.staff)
		question_toggle = reverse('adminpanel:toggle_question_active', kwargs={'question_id': question.pk})
		self.assertEqual(client.get(question_toggle).status_code, 405)
		self.assertEqual(client.post(question_toggle).status_code, 403)
		self.assertEqual(client.post(reverse('adminpanel:question_add'), {}).status_code, 403)
