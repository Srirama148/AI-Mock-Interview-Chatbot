from django import forms

from interview.models import CodingAssessmentConfig, CodingQuestion, Question


class QuestionForm(forms.ModelForm):
	class Meta:
		model = Question
		fields = (
			'question_text',
			'category',
			'domain',
			'difficulty',
			'job_role',
			'is_active',
		)
		widgets = {
			'question_text': forms.Textarea(attrs={'class': 'form-control', 'rows': 4}),
			'category': forms.Select(attrs={'class': 'form-select'}),
			'domain': forms.Select(attrs={'class': 'form-select'}),
			'difficulty': forms.Select(attrs={'class': 'form-select'}),
			'job_role': forms.Select(attrs={'class': 'form-select'}),
			'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
		}


class CodingAssessmentConfigForm(forms.ModelForm):
	class Meta:
		model = CodingAssessmentConfig
		fields = ('coding_enabled', 'assessment_mode', 'duration_minutes')
		widgets = {
			'coding_enabled': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
			'assessment_mode': forms.Select(attrs={'class': 'form-select'}),
			'duration_minutes': forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'max': 180}),
		}

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.fields['assessment_mode'].required = False

	def clean_assessment_mode(self):
		return self.cleaned_data.get('assessment_mode') or (
			self.instance.assessment_mode
			if self.instance.pk else CodingAssessmentConfig.AssessmentMode.ASKED_ONLY
		)

	def clean_duration_minutes(self):
		minutes = self.cleaned_data['duration_minutes']
		if not 1 <= minutes <= 180:
			raise forms.ValidationError('Choose a duration between 1 and 180 minutes.')
		return minutes


class CodingQuestionForm(forms.ModelForm):
	allowed_languages = forms.MultipleChoiceField(
		choices=(('Python', 'Python'), ('Java', 'Java'), ('C', 'C'), ('C++', 'C++')),
		widget=forms.CheckboxSelectMultiple,
		required=False,
	)

	class Meta:
		model = CodingQuestion
		fields = (
			'title', 'job_role', 'domain', 'problem_statement', 'explanation', 'input_format', 'output_format',
			'constraints', 'sample_input', 'sample_output', 'difficulty',
			'allowed_languages', 'test_cases', 'is_active',
		)
		widgets = {
			'job_role': forms.Select(attrs={'class': 'form-select'}),
			'domain': forms.Select(attrs={'class': 'form-select'}),
			'problem_statement': forms.Textarea(attrs={'class': 'form-control', 'rows': 5}),
			'explanation': forms.Textarea(attrs={'class': 'form-control', 'rows': 4}),
			'input_format': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
			'output_format': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
			'constraints': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
			'sample_input': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
			'sample_output': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
			'test_cases': forms.Textarea(attrs={'class': 'form-control font-monospace', 'rows': 10}),
			'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
		}

	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		if self.instance and self.instance.pk:
			self.fields['allowed_languages'].initial = self.instance.allowed_languages

	def clean_test_cases(self):
		test_cases = self.cleaned_data['test_cases']
		if not isinstance(test_cases, list) or len(test_cases) < 4:
			raise forms.ValidationError('At least four test cases are required.')
		for case in test_cases:
			if not isinstance(case, dict) or not {'input', 'output', 'visible'} <= case.keys():
				raise forms.ValidationError('Each case needs input, output, and visible fields.')
			if not isinstance(case['visible'], bool):
				raise forms.ValidationError('The visible field must be true or false.')
		return test_cases