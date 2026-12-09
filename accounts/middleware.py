from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.utils import timezone


class AccountLockMiddleware:
	def __init__(self, get_response):
		self.get_response = get_response

	def __call__(self, request):
		if request.user.is_authenticated:
			profile = getattr(request.user, 'profile', None)
			if profile and profile.unlock_at and profile.unlock_at > timezone.now():
				logout(request)
				messages.error(
					request,
					'Your account is temporarily locked because the maximum number of interview attempts has been used. Please try again after the 24-hour lock period.',
				)
				return redirect('login')
		return self.get_response(request)