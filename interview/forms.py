from django import forms

from interview.models import Interview


class InterviewSetupForm(forms.ModelForm):
	class Meta:
		model = Interview
		fields = (
			'job_role',
			'domain',
			'difficulty',
			'interview_type',
			'number_of_questions',
		)
		widgets = {
			'job_role': forms.Select(attrs={'class': 'form-select'}),
			'domain': forms.Select(attrs={'class': 'form-select'}),
			'difficulty': forms.Select(attrs={'class': 'form-select'}),
			'interview_type': forms.Select(attrs={'class': 'form-select'}),
			'number_of_questions': forms.Select(attrs={'class': 'form-select'}),
		}
		labels = {
			'job_role': 'Job Role',
			'domain': 'Domain',
			'difficulty': 'Difficulty',
			'interview_type': 'Interview Type',
			'number_of_questions': 'Number of Questions',
		}


class AnswerForm(forms.Form):
	answer = forms.CharField(
		strip=True,
		max_length=20000,
		widget=forms.Textarea(attrs={
			'class': 'form-control mb-3 interview-answer-input',
			'rows': 7,
			'required': True,
			'maxlength': 20000,
			'aria-describedby': 'answer-help answer-error',
			'placeholder': 'Type your answer here...',
		}),
		error_messages={'required': 'Enter an answer before submitting.'},
	)