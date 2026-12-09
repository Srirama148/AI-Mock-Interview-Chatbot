from django.contrib import messages
from django.contrib.auth import login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import (
	PasswordChangeDoneView,
	PasswordChangeView,
	PasswordResetCompleteView,
	PasswordResetConfirmView,
	PasswordResetDoneView,
	PasswordResetView,
)
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts.forms import LoginForm, ProfileForm, RegistrationForm, StyledPasswordChangeForm
from accounts.models import UserProfile


def register_view(request):
	if request.user.is_authenticated:
		return redirect('home')

	form = RegistrationForm(request.POST or None)
	if request.method == 'POST' and form.is_valid():
		with transaction.atomic():
			user = form.save()
			UserProfile.objects.create(
				user=user,
				full_name=form.cleaned_data['full_name'],
			)
		messages.success(request, 'Your account was created. You can log in now.')
		return redirect('login')

	return render(request, 'accounts/register.html', {'form': form})


def login_view(request):
	if request.user.is_authenticated:
		return redirect('home')

	form = LoginForm(request, data=request.POST or None)
	if request.method == 'POST' and form.is_valid():
		login(request, form.get_user())
		if request.POST.get('remember_me'):
			request.session.set_expiry(60 * 60 * 24 * 14)
		else:
			request.session.set_expiry(0)
		next_url = request.POST.get('next') or request.GET.get('next', '')
		if next_url and url_has_allowed_host_and_scheme(
			next_url,
			allowed_hosts={request.get_host()},
			require_https=request.is_secure(),
		):
			return redirect(next_url)
		return redirect('home')

	return render(request, 'accounts/login.html', {'form': form})


@require_POST
def logout_view(request):
	logout(request)
	messages.info(request, 'You have been logged out.')
	return redirect('login')


@login_required
def profile_view(request):
	profile, _ = UserProfile.objects.get_or_create(
		user=request.user,
		defaults={'full_name': request.user.get_full_name() or request.user.username},
	)
	form = ProfileForm(
		request.POST or None,
		initial={'full_name': profile.full_name, 'email': request.user.email},
	)

	if request.method == 'POST' and form.is_valid():
		with transaction.atomic():
			form.save(request.user, profile)
		messages.success(request, 'Your profile was updated.')
		return redirect('profile')

	return render(
		request,
		'accounts/profile.html',
		{'form': form, 'profile': profile},
	)


class AccountPasswordChangeView(LoginRequiredMixin, PasswordChangeView):
	form_class = StyledPasswordChangeForm
	template_name = 'accounts/password_change.html'
	success_url = reverse_lazy('password_change_done')
	login_url = 'login'


class AccountPasswordChangeDoneView(LoginRequiredMixin, PasswordChangeDoneView):
	template_name = 'accounts/password_change_done.html'
	login_url = 'login'


class AccountPasswordResetView(PasswordResetView):
	template_name = 'accounts/forgot_password.html'
	email_template_name = 'accounts/password_reset_email.html'
	subject_template_name = 'accounts/password_reset_subject.txt'
	success_url = reverse_lazy('password_reset_done')


class AccountPasswordResetDoneView(PasswordResetDoneView):
	template_name = 'accounts/password_reset_done.html'


class AccountPasswordResetConfirmView(PasswordResetConfirmView):
	template_name = 'accounts/password_reset_confirm.html'
	success_url = reverse_lazy('password_reset_complete')


class AccountPasswordResetCompleteView(PasswordResetCompleteView):
	template_name = 'accounts/password_reset_complete.html'
from django.shortcuts import render

# Create your views here.
