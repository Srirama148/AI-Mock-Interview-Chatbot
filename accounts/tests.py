from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, TestCase
from django.urls import reverse
from django.test.utils import override_settings
from datetime import timedelta
from django.utils import timezone
import re

from accounts.models import UserProfile

User = get_user_model()


class AuthenticationFlowTests(TestCase):
	password = 'Lantern-Window-78!'

	def create_user(self, username='candidate'):
		user = User.objects.create_user(
			username=username,
			email=f'{username}@example.com',
			password=self.password,
		)
		UserProfile.objects.create(user=user, full_name='Taylor Candidate')
		return user

	def test_registration_saves_hashed_password_and_profile(self):
		response = self.client.post(
			reverse('register'),
			{
				'full_name': 'Taylor Candidate',
				'username': 'taylor',
				'email': 'taylor@example.com',
				'password1': self.password,
				'password2': self.password,
			},
		)

		self.assertRedirects(response, reverse('login'))
		user = User.objects.get(username='taylor')
		self.assertNotEqual(user.password, self.password)
		self.assertTrue(user.check_password(self.password))
		self.assertEqual(user.first_name, 'Taylor')
		self.assertEqual(user.last_name, 'Candidate')
		self.assertEqual(user.profile.full_name, 'Taylor Candidate')

	def test_registration_rejects_duplicate_username(self):
		self.create_user('existing')
		response = self.client.post(
			reverse('register'),
			{
				'full_name': 'Another Candidate',
				'username': 'existing',
				'email': 'another@example.com',
				'password1': self.password,
				'password2': self.password,
			},
		)

		self.assertEqual(response.status_code, 200)
		self.assertEqual(User.objects.filter(username='existing').count(), 1)
		self.assertContains(response, 'A user with that username already exists.')

	def test_registration_rejects_duplicate_email(self):
		self.create_user('existing')
		response = self.client.post(
			reverse('register'),
			{
				'full_name': 'Another Candidate',
				'username': 'another',
				'email': 'EXISTING@example.com',
				'password1': self.password,
				'password2': self.password,
			},
		)

		self.assertEqual(response.status_code, 200)
		self.assertFalse(User.objects.filter(username='another').exists())
		self.assertContains(response, 'An account with this email address already exists.')

	def test_registration_rejects_password_mismatch(self):
		response = self.client.post(
			reverse('register'),
			{
				'full_name': 'Taylor Candidate',
				'username': 'taylor',
				'email': 'taylor@example.com',
				'password1': self.password,
				'password2': 'Different-Password-92!',
			},
		)

		self.assertEqual(response.status_code, 200)
		self.assertFalse(User.objects.filter(username='taylor').exists())
		self.assertIn('password2', response.context['form'].errors)

	def test_registration_rejects_invalid_email(self):
		response = self.client.post(
			reverse('register'),
			{
				'full_name': 'Taylor Candidate',
				'username': 'taylor',
				'email': 'not-an-email',
				'password1': self.password,
				'password2': self.password,
			},
		)

		self.assertEqual(response.status_code, 200)
		self.assertFalse(User.objects.filter(username='taylor').exists())

	def test_login_success_and_invalid_credentials(self):
		self.create_user()
		response = self.client.post(
			reverse('login'),
			{'username': 'candidate', 'password': self.password},
		)
		self.assertRedirects(response, reverse('home'))
		self.assertContains(self.client.get(reverse('home')), 'Welcome, candidate')

		self.client.post(reverse('logout'))
		response = self.client.post(
			reverse('login'),
			{'username': 'candidate', 'password': 'incorrect-password'},
		)
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'The username/email or password you entered is incorrect.')

	def test_login_accepts_email_and_remember_me_sets_two_week_session(self):
		self.create_user()
		response = self.client.post(
			reverse('login'),
			{
				'username': 'candidate@example.com',
				'password': self.password,
				'remember_me': '1',
			},
		)

		self.assertRedirects(response, reverse('home'))
		self.assertEqual(self.client.session.get_expiry_age(), 60 * 60 * 24 * 14)

	@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
	def test_password_reset_email_and_new_password(self):
		user = self.create_user()
		response = self.client.post(
			reverse('forgot_password'),
			{'email': user.email},
		)

		self.assertRedirects(response, reverse('password_reset_done'))
		self.assertEqual(len(mail.outbox), 1)
		reset_link = re.search(r'http://testserver(/reset/[^\s]+)', mail.outbox[0].body)
		self.assertIsNotNone(reset_link)
		uidb64, token = reset_link.group(1).strip('/').split('/')[1:]
		reset_path = reverse(
			'password_reset_confirm',
			kwargs={'uidb64': uidb64, 'token': token},
		)
		confirm_response = self.client.get(reset_path, follow=True)
		self.assertEqual(confirm_response.status_code, 200)
		self.assertContains(confirm_response, 'Choose a new password')

		response = self.client.post(
			reverse(
				'password_reset_confirm',
				kwargs={'uidb64': uidb64, 'token': 'set-password'},
			),
			{
				'new_password1': 'Morning-Cedar-53!',
				'new_password2': 'Morning-Cedar-53!',
			},
		)
		self.assertRedirects(response, reverse('password_reset_complete'))
		user.refresh_from_db()
		self.assertTrue(user.check_password('Morning-Cedar-53!'))

	def test_profile_requires_login_and_updates_name_and_email(self):
		response = self.client.get(reverse('profile'))
		self.assertRedirects(response, f"{reverse('login')}?next={reverse('profile')}")

		user = self.create_user()
		self.client.force_login(user)
		response = self.client.post(
			reverse('profile'),
			{'full_name': 'Taylor Updated', 'email': 'updated@example.com'},
		)
		self.assertRedirects(response, reverse('profile'))
		user.refresh_from_db()
		user.profile.refresh_from_db()
		self.assertEqual(user.email, 'updated@example.com')
		self.assertEqual(user.profile.full_name, 'Taylor Updated')

	def test_password_change_and_logout(self):
		user = self.create_user()
		self.client.force_login(user)
		response = self.client.post(
			reverse('password_change'),
			{
				'old_password': self.password,
				'new_password1': 'Copper-River-84!',
				'new_password2': 'Copper-River-84!',
			},
		)
		self.assertRedirects(response, reverse('password_change_done'))
		user.refresh_from_db()
		self.assertTrue(user.check_password('Copper-River-84!'))

		response = self.client.post(reverse('logout'))
		self.assertRedirects(response, reverse('login'))
		self.assertNotIn('_auth_user_id', self.client.session)
		self.assertRedirects(
			self.client.get(reverse('profile')),
			f"{reverse('login')}?next={reverse('profile')}",
		)

	def test_logout_rejects_get_requests(self):
		user = self.create_user()
		self.client.force_login(user)

		response = self.client.get(reverse('logout'))

		self.assertEqual(response.status_code, 405)
		self.assertIn('_auth_user_id', self.client.session)

	def test_profile_and_password_pages_require_login(self):
		for page_name in ('profile', 'password_change', 'password_change_done'):
			with self.subTest(page=page_name):
				response = self.client.get(reverse(page_name))
				self.assertRedirects(
					response,
					f"{reverse('login')}?next={reverse(page_name)}",
				)

	def test_registration_requires_csrf_token(self):
		csrf_client = Client(enforce_csrf_checks=True)

		response = csrf_client.post(
			reverse('register'),
			{
				'full_name': 'Taylor Candidate',
				'username': 'taylor',
				'email': 'taylor@example.com',
				'password1': self.password,
				'password2': self.password,
			},
		)

		self.assertEqual(response.status_code, 403)

	def test_locked_login_uses_server_expiry_and_resets_cycle_after_24_hours(self):
		user = self.create_user()
		profile = user.profile
		locked_at = timezone.now()
		old_cycle = profile.attempt_cycle_id
		profile.attempt_count = 3
		profile.locked_at = locked_at
		profile.unlock_at = locked_at + timedelta(hours=24)
		profile.save(update_fields=['attempt_count', 'locked_at', 'unlock_at'])
		response = self.client.post(
			reverse('login'),
			{'username': 'candidate', 'password': self.password, 'browser_time': '2099-01-01'},
		)
		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'temporarily locked')
		self.assertNotIn('_auth_user_id', self.client.session)

		profile.unlock_at = timezone.now() - timedelta(seconds=1)
		profile.save(update_fields=['unlock_at'])
		response = self.client.post(
			reverse('login'),
			{'username': 'candidate', 'password': self.password},
		)
		self.assertRedirects(response, reverse('home'))
		profile.refresh_from_db()
		self.assertEqual(profile.attempt_count, 0)
		self.assertNotEqual(profile.attempt_cycle_id, old_cycle)
		self.assertIsNone(profile.locked_at)
		self.assertIsNone(profile.unlock_at)

	def test_existing_session_is_invalidated_when_account_is_locked(self):
		user = self.create_user()
		self.client.force_login(user)
		profile = user.profile
		profile.attempt_count = 3
		profile.locked_at = timezone.now()
		profile.unlock_at = timezone.now() + timedelta(hours=24)
		profile.save(update_fields=['attempt_count', 'locked_at', 'unlock_at'])

		response = self.client.get(reverse('dashboard'))

		self.assertRedirects(response, reverse('login'))
		self.assertNotIn('_auth_user_id', self.client.session)
from django.test import TestCase

# Create your tests here.
