from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from interview.models import Answer, Evaluation, Interview, InterviewQuestion, Question

User = get_user_model()


class InterviewResultsDashboardTests(TestCase):
	def setUp(self):
		self.owner = User.objects.create_user(username='results-owner', password='Safe-password-95!')
		self.other_user = User.objects.create_user(username='results-other', password='Safe-password-95!')

	def create_interview(self, user=None, *, status=Interview.Status.COMPLETED, days_ago=0, suffix='one'):
		interview = Interview.objects.create(
			user=user or self.owner,
			job_role=Interview.JobRole.PYTHON_DEVELOPER,
			domain=Interview.Domain.PYTHON,
			difficulty=Interview.Difficulty.MEDIUM,
			interview_type=Interview.InterviewType.TECHNICAL,
			number_of_questions=5,
			status=status,
		)
		created_at = timezone.now() - timedelta(days=days_ago)
		Interview.objects.filter(pk=interview.pk).update(created_at=created_at)
		interview.refresh_from_db()
		if status == Interview.Status.COMPLETED:
			Interview.objects.filter(pk=interview.pk).update(completed_at=created_at)
			interview.refresh_from_db()
		question = Question.objects.create(
			question_text=f'How would you solve a practical problem in Python ({suffix})?',
			category=Question.Category.TECHNICAL,
			domain=Question.Domain.PYTHON,
			difficulty=Question.Difficulty.MEDIUM,
		)
		assignment = InterviewQuestion.objects.create(
			interview=interview,
			question=question,
			question_order=1,
		)
		return interview, assignment

	def add_evaluation(self, assignment, scores=None, *, answer_text='A considered answer.'):
		answer = Answer.objects.create(
			interview_question=assignment,
			user=assignment.interview.user,
			answer_text=answer_text,
		)
		values = {
			'relevance_score': 8,
			'clarity_score': 7,
			'completeness_score': 6,
			'communication_score': 9,
			'overall_score': 8,
			'strengths': ['Clear structure.'],
			'weaknesses': ['Add a concrete example.'],
			'suggestions': ['Use a short example.'],
			'improved_answer': 'A clear answer with a relevant example.',
		}
		values.update(scores or {})
		return Evaluation.objects.create(answer=answer, **values)

	def test_result_requires_login_and_hides_other_users_interviews(self):
		interview, assignment = self.create_interview()
		self.add_evaluation(assignment)
		url = reverse('interview_result', kwargs={'interview_id': interview.pk})
		self.assertRedirects(self.client.get(url), f'/login/?next={url}')
		self.client.force_login(self.other_user)
		response = self.client.get(url)
		self.assertEqual(response.status_code, 404)
		self.assertNotContains(response, 'A considered answer.', status_code=404)

	def test_completed_result_uses_saved_averages_and_feedback(self):
		interview, first = self.create_interview(suffix='first')
		self.add_evaluation(first, {
			'relevance_score': 8,
			'clarity_score': 6,
			'completeness_score': 7,
			'communication_score': 8,
			'overall_score': 8,
		})
		second_question = Question.objects.create(
			question_text='How do you test a Python module?',
			category=Question.Category.TECHNICAL,
			domain=Question.Domain.PYTHON,
			difficulty=Question.Difficulty.MEDIUM,
		)
		second = InterviewQuestion.objects.create(interview=interview, question=second_question, question_order=2)
		self.add_evaluation(second, {
			'relevance_score': 6,
			'clarity_score': 8,
			'completeness_score': 9,
			'communication_score': 10,
			'overall_score': 7,
		}, answer_text='I would test behavior and edge cases.')
		self.client.force_login(self.owner)

		response = self.client.get(reverse('interview_result', kwargs={'interview_id': interview.pk}))

		self.assertEqual(response.status_code, 200)
		self.assertTemplateUsed(response, 'interview/result.html')
		self.assertEqual(response.context['score_summary']['overall_score'], 7.5)
		self.assertEqual(response.context['score_summary']['overall_percentage'], 75)
		self.assertEqual(response.context['score_summary']['relevance_score'], 7)
		self.assertEqual(response.context['score_summary']['clarity_score'], 7)
		self.assertEqual(response.context['score_summary']['completeness_score'], 8)
		self.assertEqual(response.context['score_summary']['communication_score'], 9)
		self.assertContains(response, '75%')
		self.assertContains(response, 'Clear structure.')
		self.assertContains(response, 'Add a concrete example.')
		self.assertContains(response, 'Use a short example.')
		self.assertContains(response, 'A clear answer with a relevant example.')
		self.assertContains(response, 'I would test behavior and edge cases.')

	def test_incomplete_interview_has_continue_action_and_no_final_score(self):
		interview, assignment = self.create_interview(status=Interview.Status.IN_PROGRESS)
		self.add_evaluation(assignment, {'overall_score': 9})
		self.client.force_login(self.owner)

		response = self.client.get(reverse('interview_result', kwargs={'interview_id': interview.pk}))

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'This interview is not complete yet')
		self.assertContains(response, 'Continue interview')
		self.assertNotContains(response, 'Overall Score')
		self.assertNotIn('score_summary', response.context)

	def test_missing_evaluations_are_not_counted_as_zero(self):
		interview, assignment = self.create_interview()
		self.add_evaluation(assignment, {'overall_score': 8})
		question = Question.objects.create(
			question_text='Describe a Python testing strategy.',
			category=Question.Category.TECHNICAL,
			domain=Question.Domain.PYTHON,
			difficulty=Question.Difficulty.MEDIUM,
		)
		InterviewQuestion.objects.create(interview=interview, question=question, question_order=2)
		self.client.force_login(self.owner)

		response = self.client.get(reverse('interview_result', kwargs={'interview_id': interview.pk}))

		self.assertEqual(response.context['score_summary']['overall_score'], 8)
		self.assertEqual(response.context['score_summary']['evaluated_count'], 1)
		self.assertTrue(response.context['score_summary']['missing_evaluations'])
		self.assertContains(response, 'Some answers have not yet been evaluated.')

	def test_history_is_owner_scoped_and_chronological_newest_first(self):
		older, older_assignment = self.create_interview(days_ago=4, suffix='older')
		newer, newer_assignment = self.create_interview(days_ago=1, suffix='newer')
		self.add_evaluation(older_assignment)
		self.add_evaluation(newer_assignment, {'overall_score': 9})
		self.create_interview(user=self.other_user, suffix='private')
		self.client.force_login(self.owner)

		response = self.client.get(reverse('interview_history'))

		self.assertEqual(response.status_code, 200)
		self.assertEqual(list(response.context['interviews']), [newer, older])
		self.assertContains(response, 'View result')
		self.assertNotContains(response, 'private')

	def test_dashboard_stats_charts_and_recent_interviews_use_saved_data(self):
		older, older_assignment = self.create_interview(days_ago=3, suffix='dashboard-older')
		newer, newer_assignment = self.create_interview(days_ago=1, suffix='dashboard-newer')
		self.add_evaluation(older_assignment, {
			'relevance_score': 6,
			'clarity_score': 6,
			'completeness_score': 6,
			'communication_score': 6,
			'overall_score': 6,
		})
		self.add_evaluation(newer_assignment, {
			'relevance_score': 8,
			'clarity_score': 8,
			'completeness_score': 8,
			'communication_score': 8,
			'overall_score': 10,
		})
		Interview.objects.filter(pk=older.pk).update(completed_at=timezone.now())
		self.create_interview(status=Interview.Status.IN_PROGRESS, days_ago=10, suffix='active')
		self.client.force_login(self.owner)

		response = self.client.get(reverse('dashboard'))

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.context['total_interviews'], 3)
		self.assertEqual(response.context['completed_interviews_count'], 2)
		self.assertEqual(response.context['in_progress_interviews_count'], 1)
		self.assertEqual(response.context['average_score'], 8)
		self.assertEqual(response.context['best_score'], 10)
		self.assertEqual(response.context['latest_score'], 6)
		self.assertEqual(response.context['performance_chart_data'][0]['score'], 10)
		self.assertEqual(response.context['performance_chart_data'][1]['score'], 6)
		self.assertEqual([item['score'] for item in response.context['category_chart_data']], [7, 7, 7, 7])
		self.assertEqual(response.context['interviews'][0].pk, newer.pk)
		self.assertContains(response, 'Interview performance')
		self.assertContains(response, 'Category averages')

	def test_zero_interview_dashboard_has_no_fake_score_values(self):
		self.client.force_login(self.owner)

		response = self.client.get(reverse('dashboard'))

		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.context['total_interviews'], 0)
		self.assertIsNone(response.context['average_score'])
		self.assertIsNone(response.context['best_score'])
		self.assertIsNone(response.context['latest_score'])
		self.assertEqual(response.context['performance_chart_data'], [])
		self.assertContains(response, 'Scores will appear here after you complete an interview.')
