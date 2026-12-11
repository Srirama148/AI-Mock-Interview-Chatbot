
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q


class Question(models.Model):
    class Category(models.TextChoices):
        TECHNICAL = 'Technical', 'Technical'
        HR = 'HR', 'HR'
        BEHAVIORAL = 'Behavioral', 'Behavioral'
        SITUATIONAL = 'Situational', 'Situational'

    class Domain(models.TextChoices):
        PYTHON = 'Python', 'Python'
        JAVA = 'Java', 'Java'
        C = 'C', 'C'
        CPP = 'C++', 'C++'
        WEB_DEVELOPMENT = 'Web Development', 'Web Development'
        DATABASE = 'Database', 'Database'
        DATA_SCIENCE = 'Data Science', 'Data Science'
        MACHINE_LEARNING = 'Machine Learning', 'Machine Learning'
        ARTIFICIAL_INTELLIGENCE = 'Artificial Intelligence', 'Artificial Intelligence'
        SOFTWARE_ENGINEERING = 'Software Engineering', 'Software Engineering'
        GENERAL = 'General', 'General'

    class Difficulty(models.TextChoices):
        EASY = 'Easy', 'Easy'
        MEDIUM = 'Medium', 'Medium'
        HARD = 'Hard', 'Hard'

    class JobRole(models.TextChoices):
        PYTHON_DEVELOPER = 'Python Developer', 'Python Developer'
        JAVA_DEVELOPER = 'Java Developer', 'Java Developer'
        WEB_DEVELOPER = 'Web Developer', 'Web Developer'
        FULL_STACK_DEVELOPER = 'Full Stack Developer', 'Full Stack Developer'
        DATA_ANALYST = 'Data Analyst', 'Data Analyst'
        DATA_SCIENTIST = 'Data Scientist', 'Data Scientist'
        MACHINE_LEARNING_ENGINEER = 'Machine Learning Engineer', 'Machine Learning Engineer'
        SOFTWARE_ENGINEER = 'Software Engineer', 'Software Engineer'
        GENERAL = 'General', 'General'

    class Source(models.TextChoices):
        QUESTION_BANK = 'question_bank', 'Question Bank'
        AI_GENERATED = 'ai_generated', 'AI Generated'

    question_text = models.CharField(max_length=500, unique=True)
    category = models.CharField(max_length=16, choices=Category.choices, db_index=True)
    domain = models.CharField(max_length=32, choices=Domain.choices, db_index=True)
    difficulty = models.CharField(max_length=10, choices=Difficulty.choices, db_index=True)
    job_role = models.CharField(
        max_length=32,
        choices=JobRole.choices,
        default=JobRole.GENERAL,
        db_index=True,
    )
    source = models.CharField(
        max_length=20,
        choices=Source.choices,
        default=Source.QUESTION_BANK,
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['id']

    def __str__(self):
        return f'[{self.category}] {self.question_text}'


class Interview(models.Model):
    class JobRole(models.TextChoices):
        PYTHON_DEVELOPER = 'Python Developer', 'Python Developer'
        JAVA_DEVELOPER = 'Java Developer', 'Java Developer'
        WEB_DEVELOPER = 'Web Developer', 'Web Developer'
        FULL_STACK_DEVELOPER = 'Full Stack Developer', 'Full Stack Developer'
        DATA_ANALYST = 'Data Analyst', 'Data Analyst'
        DATA_SCIENTIST = 'Data Scientist', 'Data Scientist'
        MACHINE_LEARNING_ENGINEER = 'Machine Learning Engineer', 'Machine Learning Engineer'
        SOFTWARE_ENGINEER = 'Software Engineer', 'Software Engineer'
        OTHER = 'Other', 'Other'

    class Domain(models.TextChoices):
        PYTHON = 'Python', 'Python'
        JAVA = 'Java', 'Java'
        C = 'C', 'C'
        CPP = 'C++', 'C++'
        WEB_DEVELOPMENT = 'Web Development', 'Web Development'
        DATABASE = 'Database', 'Database'
        DATA_SCIENCE = 'Data Science', 'Data Science'
        MACHINE_LEARNING = 'Machine Learning', 'Machine Learning'
        ARTIFICIAL_INTELLIGENCE = 'Artificial Intelligence', 'Artificial Intelligence'
        SOFTWARE_ENGINEERING = 'Software Engineering', 'Software Engineering'
        GENERAL = 'General', 'General'

    class Difficulty(models.TextChoices):
        EASY = 'Easy', 'Easy'
        MEDIUM = 'Medium', 'Medium'
        HARD = 'Hard', 'Hard'

    class InterviewType(models.TextChoices):
        TECHNICAL = 'Technical', 'Technical'
        HR = 'HR', 'HR'
        BEHAVIORAL = 'Behavioral', 'Behavioral'
        SITUATIONAL = 'Situational', 'Situational'
        MIXED = 'Mixed', 'Mixed'

    class Status(models.TextChoices):
        NOT_STARTED = 'NOT_STARTED', 'Not Started'
        IN_PROGRESS = 'IN_PROGRESS', 'In Progress'
        COMPLETED = 'COMPLETED', 'Completed'

    class ResultStatus(models.TextChoices):
        PASSED = 'PASSED', 'Passed'
        FAILED = 'FAILED', 'Failed'

    class AssessmentMode(models.TextChoices):
        ASKED_ONLY = 'ASKED_ONLY', 'Asked Questions Only'
        ASSESSMENT_ONLY = 'ASSESSMENT_ONLY', 'Assessment Questions Only'
        BOTH = 'BOTH', 'Asked + Assessment Questions'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='interviews',
    )
    questions = models.ManyToManyField(
        Question,
        through='InterviewQuestion',
        related_name='interviews',
        blank=True,
    )
    coding_question = models.ForeignKey(
        'interview.CodingQuestion',
        on_delete=models.PROTECT,
        related_name='interviews',
        blank=True,
        null=True,
    )
    job_role = models.CharField(max_length=40, choices=JobRole.choices)
    domain = models.CharField(max_length=32, choices=Domain.choices)
    difficulty = models.CharField(max_length=10, choices=Difficulty.choices)
    interview_type = models.CharField(max_length=16, choices=InterviewType.choices)
    number_of_questions = models.PositiveSmallIntegerField(
        choices=((5, '5'), (10, '10'), (15, '15'))
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.NOT_STARTED)
    total_score = models.PositiveSmallIntegerField(default=0)
    started_at = models.DateTimeField(blank=True, null=True)
    ends_at = models.DateTimeField(blank=True, null=True)
    time_limit_minutes = models.PositiveSmallIntegerField(default=30)
    assessment_mode = models.CharField(
        max_length=16,
        choices=AssessmentMode.choices,
        default=AssessmentMode.ASKED_ONLY,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(blank=True, null=True)
    auto_submitted = models.BooleanField(default=False)
    attempt_number = models.PositiveSmallIntegerField(default=0)
    attempt_cycle_id = models.UUIDField(default=uuid.uuid4, editable=False)
    overall_score = models.DecimalField(max_digits=5, decimal_places=2, blank=True, null=True)
    result_status = models.CharField(max_length=8, choices=ResultStatus.choices, blank=True)
    coding_enabled = models.BooleanField(default=False)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.job_role} interview for {self.user.username}'


class InterviewQuestion(models.Model):
    interview = models.ForeignKey(
        Interview,
        on_delete=models.CASCADE,
        related_name='assigned_questions',
    )
    question = models.ForeignKey(
        Question,
        on_delete=models.PROTECT,
        related_name='interview_assignments',
    )
    question_order = models.PositiveSmallIntegerField()
    asked_at = models.DateTimeField(auto_now_add=True)
    generation_attempted = models.BooleanField(default=False)

    class Meta:
        ordering = ['question_order']
        constraints = [
            models.UniqueConstraint(
                fields=['interview', 'question'],
                name='unique_question_per_interview',
            ),
            models.UniqueConstraint(
                fields=['interview', 'question_order'],
                name='unique_question_order_per_interview',
            ),
        ]

    def __str__(self):
        return f'Interview {self.interview_id}, question {self.question_order}'


class Answer(models.Model):
    interview_question = models.ForeignKey(
        InterviewQuestion,
        on_delete=models.CASCADE,
        related_name='answers',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='interview_answers',
    )
    answer_text = models.TextField()
    submitted_at = models.DateTimeField(auto_now_add=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['interview_question', 'user'],
                name='unique_answer_per_user_question',
            ),
        ]

    def __str__(self):
        return f'Answer by {self.user} for {self.interview_question}'


class Evaluation(models.Model):
    answer = models.OneToOneField(
        Answer,
        on_delete=models.CASCADE,
        related_name='evaluation',
    )
    relevance_score = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        validators=[MinValueValidator(0), MaxValueValidator(10)],
    )
    clarity_score = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        validators=[MinValueValidator(0), MaxValueValidator(10)],
    )
    completeness_score = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        validators=[MinValueValidator(0), MaxValueValidator(10)],
    )
    communication_score = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        validators=[MinValueValidator(0), MaxValueValidator(10)],
    )
    overall_score = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        validators=[MinValueValidator(0), MaxValueValidator(10)],
    )
    strengths = models.JSONField(default=list)
    weaknesses = models.JSONField(default=list)
    suggestions = models.JSONField(default=list)
    improved_answer = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(relevance_score__gte=0) & Q(relevance_score__lte=10)
                    & Q(clarity_score__gte=0) & Q(clarity_score__lte=10)
                    & Q(completeness_score__gte=0) & Q(completeness_score__lte=10)
                    & Q(communication_score__gte=0) & Q(communication_score__lte=10)
                    & Q(overall_score__gte=0) & Q(overall_score__lte=10)
                ),
                name='evaluation_scores_between_zero_and_ten',
            ),
        ]

    def __str__(self):
        return f'Evaluation for answer {self.answer_id}'


class CodingAssessmentConfig(models.Model):
    class AssessmentMode(models.TextChoices):
        ASKED_ONLY = 'ASKED_ONLY', 'Asked Questions Only'
        ASSESSMENT_ONLY = 'ASSESSMENT_ONLY', 'Assessment Questions Only'
        BOTH = 'BOTH', 'Asked + Assessment Questions'

    coding_enabled = models.BooleanField(default=False)
    assessment_mode = models.CharField(
        max_length=16,
        choices=AssessmentMode.choices,
        default=AssessmentMode.ASKED_ONLY,
    )
    duration_minutes = models.PositiveSmallIntegerField(default=30)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        config, _ = cls.objects.get_or_create(pk=1)
        return config


class CodingQuestion(models.Model):
    class Difficulty(models.TextChoices):
        EASY = 'Easy', 'Easy'
        MEDIUM = 'Medium', 'Medium'
        HARD = 'Hard', 'Hard'

    title = models.CharField(max_length=200)
    job_role = models.CharField(
        max_length=40,
        choices=Interview.JobRole.choices,
        blank=True,
        default='',
    )
    domain = models.CharField(
        max_length=32,
        choices=Interview.Domain.choices,
        blank=True,
        default='',
    )
    problem_statement = models.TextField()
    explanation = models.TextField()
    input_format = models.TextField()
    output_format = models.TextField()
    constraints = models.TextField(blank=True)
    sample_input = models.TextField()
    sample_output = models.TextField()
    difficulty = models.CharField(max_length=10, choices=Difficulty.choices)
    allowed_languages = models.JSONField(default=list)
    test_cases = models.JSONField(default=list)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        super().clean()
        if not isinstance(self.test_cases, list) or len(self.test_cases) < 4:
            raise ValidationError({'test_cases': 'At least four test cases are required.'})
        if len(self.test_cases) > 20:
            raise ValidationError({'test_cases': 'No more than twenty test cases are allowed.'})
        if any(language not in {'Python', 'Java', 'C', 'C++'} for language in self.allowed_languages):
            raise ValidationError({'allowed_languages': 'Choose only supported language labels.'})
        for case in self.test_cases:
            if (
                not isinstance(case, dict)
                or not {'input', 'output', 'visible'} <= case.keys()
                or not isinstance(case['visible'], bool)
            ):
                raise ValidationError({
                    'test_cases': 'Each case needs input, output, and a boolean visible field.'
                })

    def __str__(self):
        return self.title


class CodingSubmission(models.Model):
    class ExecutionStatus(models.TextChoices):
        UNAVAILABLE = 'UNAVAILABLE', 'Execution Unavailable'
        COMPLETED = 'COMPLETED', 'Completed'
        ERROR = 'ERROR', 'Execution Error'

    interview = models.ForeignKey(
        Interview,
        on_delete=models.CASCADE,
        related_name='coding_submissions',
    )
    coding_question = models.ForeignKey(
        CodingQuestion,
        on_delete=models.PROTECT,
        related_name='submissions',
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='coding_submissions',
    )
    programming_language = models.CharField(max_length=20)
    source_code = models.TextField()
    tests_total = models.PositiveSmallIntegerField(default=0)
    tests_passed = models.PositiveSmallIntegerField(default=0)
    tests_failed = models.PositiveSmallIntegerField(default=0)
    coding_score = models.DecimalField(max_digits=5, decimal_places=2, blank=True, null=True)
    execution_status = models.CharField(max_length=12, choices=ExecutionStatus.choices)
    submitted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-submitted_at']
