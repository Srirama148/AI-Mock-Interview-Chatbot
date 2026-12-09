from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm, UserCreationForm
from django.core.exceptions import ValidationError
from django.utils import timezone
import uuid

from accounts.models import UserProfile

User = get_user_model()


def add_bootstrap_classes(form):
    for field in form.fields.values():
        field.widget.attrs['class'] = 'form-control'
    return form


class RegistrationForm(UserCreationForm):
    full_name = forms.CharField(max_length=150, strip=True, label='Full Name')
    email = forms.EmailField()

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ('full_name', 'username', 'email')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        add_bootstrap_classes(self)
        self.fields['full_name'].widget.attrs.update({
            'placeholder': 'Full Name',
            'autocomplete': 'name',
        })
        self.fields['username'].widget.attrs.update({
            'placeholder': 'Username',
            'autocomplete': 'username',
        })
        self.fields['email'].widget.attrs.update({
            'placeholder': 'Email Address',
            'autocomplete': 'email',
        })
        self.fields['password1'].widget.attrs['autocomplete'] = 'new-password'
        self.fields['password2'].widget.attrs['autocomplete'] = 'new-password'
        self.fields['password1'].widget.attrs['placeholder'] = 'Password'
        self.fields['password2'].widget.attrs['placeholder'] = 'Confirm Password'

    def clean_email(self):
        email = self.cleaned_data['email'].strip()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('An account with this email address already exists.')
        return email

    def save(self, commit=True):
        user = super().save(commit=False)
        name_parts = self.cleaned_data['full_name'].split(maxsplit=1)
        user.first_name = name_parts[0]
        user.last_name = name_parts[1] if len(name_parts) > 1 else ''
        if commit:
            user.save()
            self.save_m2m()
        return user


class LoginForm(AuthenticationForm):
    error_messages = {
        'invalid_login': 'The username/email or password you entered is incorrect.',
        'inactive': 'This account is inactive. Contact support for help.',
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        add_bootstrap_classes(self)
        self.fields['username'].label = 'Username or email'
        self.fields['username'].widget.attrs['placeholder'] = 'Username'
        self.fields['username'].widget.attrs['autocomplete'] = 'username'
        self.fields['username'].widget.attrs['autofocus'] = True
        self.fields['password'].widget.attrs['placeholder'] = 'Password'
        self.fields['password'].widget.attrs['autocomplete'] = 'current-password'

    def clean(self):
        username = self.data.get(self.add_prefix('username'), '').strip()
        if '@' in username:
            matching_users = User.objects.filter(email__iexact=username)
            if matching_users.count() == 1:
                self.cleaned_data['username'] = matching_users.get().get_username()
        cleaned_data = super().clean()
        user = self.get_user()
        if user:
            profile, _ = UserProfile.objects.get_or_create(
                user=user,
                defaults={'full_name': user.get_full_name() or user.get_username()},
            )
            now = timezone.now()
            if profile.unlock_at and profile.unlock_at > now:
                remaining = profile.unlock_at - now
                hours, remainder = divmod(int(remaining.total_seconds()), 3600)
                minutes = max(1, (remainder + 59) // 60)
                raise ValidationError(
                    f'Your account is temporarily locked because the maximum number of interview attempts has been used. Please try again after {hours} hours and {minutes} minutes.'
                )
            if profile.unlock_at and profile.unlock_at <= now:
                profile.attempt_count = 0
                profile.attempt_cycle_id = uuid.uuid4()
                profile.locked_at = None
                profile.unlock_at = None
                profile.save(update_fields=(
                    'attempt_count', 'attempt_cycle_id', 'locked_at', 'unlock_at', 'updated_at'
                ))
        return cleaned_data


class ProfileForm(forms.Form):
    full_name = forms.CharField(max_length=150, strip=True)
    email = forms.EmailField()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        add_bootstrap_classes(self)

    def save(self, user, profile):
        user.email = self.cleaned_data['email']
        profile.full_name = self.cleaned_data['full_name']
        user.save(update_fields=['email'])
        profile.save(update_fields=['full_name', 'updated_at'])


class StyledPasswordChangeForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        add_bootstrap_classes(self)
        for field in self.fields.values():
            field.widget.attrs['autocomplete'] = 'current-password'
        self.fields['new_password1'].widget.attrs['autocomplete'] = 'new-password'
        self.fields['new_password2'].widget.attrs['autocomplete'] = 'new-password'